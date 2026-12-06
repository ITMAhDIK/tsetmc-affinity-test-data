from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from itertools import combinations

from openpyxl import load_workbook
from affinity_lab.ingest import normalize_header, parse_observed_date
from affinity_lab.analyze import load_classification, build_family_map

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
THRESHOLD = 1.0  # User-requested open-position threshold
LEADER_WINDOW_DAYS = 30


def num(value):
    if value is None:
        return None
    try:
        return float(str(value).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def read_history(paths):
    rows = []
    for path in paths:
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            if ws.title != "holdings_history":
                continue
            iterator = ws.iter_rows(values_only=True)
            header_row = next((r for r in iterator if any(v is not None for v in r)), None)
            if not header_row:
                continue
            headers = [normalize_header(v) for v in header_row]
            idx = {name: i for i, name in enumerate(headers) if name}
            required = {"symbol", "shareholder_id", "date_gregorian", "id_scheme", "data_availability_status"}
            if not required.issubset(idx):
                continue
            for raw in iterator:
                if len(raw) < len(headers):
                    raw = tuple(raw) + (None,) * (len(headers) - len(raw))
                scheme = str(raw[idx["id_scheme"]] or "").strip()
                investor = str(raw[idx["shareholder_id"]] or "").strip()
                if scheme != "share_id" or not investor:
                    continue
                identity_status = str(raw[idx.get("identity_status", -1)] or "").strip().lower() if "identity_status" in idx else ""
                if identity_status == "ambiguous_not_linked":
                    continue
                observed = parse_observed_date(raw[idx["date_gregorian"]])
                if observed is None:
                    continue
                status = str(raw[idx["data_availability_status"]] or "").strip().lower()
                if status not in {"observed", "not_disclosed_on_date"}:
                    continue
                symbol = str(raw[idx["symbol"]] or "").strip()
                if not symbol:
                    continue
                rows.append({
                    "investor_id": investor,
                    "symbol": symbol,
                    "date": observed.isoformat(),
                    "status": status,
                    "shares": num(raw[idx["shares"]]) if "shares" in idx else None,
                    "price": num(raw[idx["price"]]) if "price" in idx else None,
                    "market_value": num(raw[idx["market_value"]]) if "market_value" in idx else None,
                    "ownership_pct": num(raw[idx["ownership_percent_calculated"]]) if "ownership_percent_calculated" in idx else (
                        num(raw[idx["ownership_percent_reported"]]) if "ownership_percent_reported" in idx else None),
                    "shares_change": num(raw[idx["shares_change"]]) if "shares_change" in idx else None,
                    "change_type": str(raw[idx["change_type"]] or "").strip().lower() if "change_type" in idx else "",
                    "previous_date": parse_observed_date(raw[idx["previous_observation_date"]]).isoformat() if "previous_observation_date" in idx and parse_observed_date(raw[idx["previous_observation_date"]]) else None,
                    "identity_status": identity_status,
                })
        wb.close()
    return rows


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    candidates = sorted((p for p in ROOT.glob("*.xlsx") if not p.name.startswith("~$") and p.name != "instrument_classification.xlsx"),
                        key=lambda p: (p.stat().st_size, p.name))
    if len(candidates) < 47:
        raise SystemExit("Expected 47 instrument workbooks")
    selected = candidates[:47]
    raw_rows = read_history(selected)
    classification = load_classification(ROOT)

    sector_map = {}
    sector_file = ROOT / "instrument_sectors.json"
    if sector_file.exists():
        registry = json.loads(sector_file.read_text(encoding="utf-8"))
        for item in registry.get("instruments", {}).values():
            symbol = str(item.get("symbol") or "").strip()
            if symbol:
                sector_map[symbol] = {
                    "sector_code": str(item.get("cSecVal") or ""),
                    "sector": str(item.get("lSecVal") or "نامشخص"),
                    "subsector_code": str(item.get("cSoSecVal") or ""),
                    "subsector": str(item.get("lSoSecVal") or ""),
                }

    symbols = {r["symbol"] for r in raw_rows}
    family_map, family_members = build_family_map(symbols, classification)
    symbol_meta = {}
    for symbol in symbols:
        sector = sector_map.get(symbol, {})
        cls = classification.get(symbol, {})
        symbol_meta[symbol] = {
            "symbol": symbol,
            "family": family_map.get(symbol, symbol),
            "sector_code": sector.get("sector_code", ""),
            "sector": sector.get("sector", "نامشخص"),
            "subsector_code": sector.get("subsector_code", ""),
            "subsector": sector.get("subsector", ""),
            "market": cls.get("market", ""),
        }

    # Keep the latest row (including explicit non-disclosure) for each investor/symbol.
    by_position = defaultdict(list)
    by_symbol_dates = defaultdict(set)
    for row in raw_rows:
        by_position[(row["investor_id"], row["symbol"])].append(row)
        by_symbol_dates[row["symbol"]].add(row["date"])
    latest_date_by_symbol = {s: max(ds) for s, ds in by_symbol_dates.items() if ds}

    investors = {}
    sector_members = defaultdict(set)
    sector_positions = defaultdict(list)
    for (investor_id, symbol), history in by_position.items():
        history.sort(key=lambda x: x["date"])
        meta = symbol_meta[symbol]
        latest = history[-1]
        latest_date = latest_date_by_symbol.get(symbol)
        is_latest_disclosed = latest["date"] == latest_date and latest["status"] == "observed"
        pct = latest["ownership_pct"]
        shares = latest["shares"]
        is_open = bool(is_latest_disclosed and shares is not None and shares > 0 and pct is not None and pct >= THRESHOLD)
        if latest["status"] == "not_disclosed_on_date":
            state = "not_disclosed"
        elif not is_latest_disclosed:
            state = "stale_or_not_latest"
        elif shares is not None and shares <= 0:
            state = "zero"
        elif pct is not None and pct < THRESHOLD:
            state = "below_threshold"
        elif is_open:
            state = "open_over_1pct"
        else:
            state = "uncertain"

        series = [{
            "date": r["date"], "shares": r["shares"], "market_value": r["market_value"],
            "price": r["price"], "ownership_pct": r["ownership_pct"],
            "shares_change": r["shares_change"], "change_type": r["change_type"],
            "status": r["status"]
        } for r in history if r["status"] == "observed"]
        if investor_id not in investors:
            investors[investor_id] = {
                "id": investor_id, "positions": [], "open_positions": [],
                "previous_positions": [], "uncertain_positions": [],
                "sectors": {}, "leader_events": [], "network": []
            }
        position = {
            "symbol": symbol, "family": meta["family"], "sector": meta["sector"],
            "sector_code": meta["sector_code"], "subsector": meta["subsector"],
            "latest_date": latest["date"], "latest_shares": shares,
            "latest_market_value": latest["market_value"], "latest_price": latest["price"],
            "latest_ownership_pct": pct, "status": state, "series": series
        }
        investors[investor_id]["positions"].append(position)
        if is_open:
            investors[investor_id]["open_positions"].append(position)
            sector_members[meta["sector"]].add(investor_id)
            sector_positions[meta["sector"]].append({"investor_id": investor_id, **{k: position[k] for k in ("symbol","latest_market_value","latest_ownership_pct","latest_shares","latest_date")}})
        elif state in {"not_disclosed", "stale_or_not_latest", "uncertain"}:
            investors[investor_id]["uncertain_positions"].append(position)
        else:
            investors[investor_id]["previous_positions"].append(position)

        sector_key = meta["sector"] or "نامشخص"
        bucket = investors[investor_id]["sectors"].setdefault(sector_key, {"sector": sector_key, "positions": 0, "market_value": 0.0, "observed_days": 0})
        bucket["positions"] += 1
        bucket["market_value"] += float(latest["market_value"] or 0) if latest["status"] == "observed" else 0
        bucket["observed_days"] += len(series)

    for inv in investors.values():
        inv["positions"].sort(key=lambda p: (p["status"] != "open_over_1pct", -(p["latest_market_value"] or 0), p["symbol"]))
        inv["open_positions"].sort(key=lambda p: (-(p["latest_market_value"] or 0), p["symbol"]))
        inv["previous_positions"].sort(key=lambda p: p["symbol"])
        inv["uncertain_positions"].sort(key=lambda p: p["symbol"])
        inv["sectors"] = sorted(inv["sectors"].values(), key=lambda s: (-s["market_value"], -s["positions"], s["sector"]))

    # Co-holding graph: all eligible IDs and all observed pairs, not a top-N truncation.
    by_instrument_date = defaultdict(set)
    for row in raw_rows:
        if row["status"] == "observed" and row["shares"] is not None and row["shares"] > 0:
            fam = symbol_meta[row["symbol"]]["family"]
            by_instrument_date[(fam, row["date"])].add(row["investor_id"])
    edge_evidence = {}
    for (family, day), ids in by_instrument_date.items():
        for left, right in combinations(sorted(ids), 2):
            entry = edge_evidence.setdefault((left, right), {"families": set(), "dates": set()})
            entry["families"].add(family)
            entry["dates"].add(day)
    edges = []
    degree = defaultdict(int)
    for (left, right), evidence in edge_evidence.items():
        degree[left] += 1
        degree[right] += 1
        edges.append({
            "from": left, "to": right, "type": "coholding",
            "shared_instruments": len(evidence["families"]),
            "shared_dates": len(evidence["dates"]),
            "instrument_examples": sorted(evidence["families"])[:10],
            "first_date": min(evidence["dates"]), "last_date": max(evidence["dates"]),
        })
    edges.sort(key=lambda e: (e["shared_instruments"], e["shared_dates"], e["from"], e["to"]), reverse=True)
    adjacency = defaultdict(list)
    for e in edges:
        adjacency[e["from"]].append(e["to"])
        adjacency[e["to"]].append(e["from"])
    for investor_id, inv in investors.items():
        inv["network"] = sorted(adjacency[investor_id], key=lambda x: (-degree[x], x))

    # Conservative leader evidence: one investor's observed increase interval must end
    # before another investor's increase interval starts. Overlapping intervals are not ordered.
    increase_events = defaultdict(list)
    for row in raw_rows:
        if row["status"] != "observed" or row["shares_change"] is None or row["shares_change"] <= 0 or not row["previous_date"]:
            continue
        meta = symbol_meta[row["symbol"]]
        start = date.fromisoformat(row["previous_date"])
        end = date.fromisoformat(row["date"])
        if start >= end:
            continue
        increase_events[meta["family"]].append({
            "investor_id": row["investor_id"], "symbol": row["symbol"],
            "start": start, "end": end, "shares_change": row["shares_change"],
            "date": row["date"], "sector": meta["sector"]
        })
    leader_relations = []
    leader_instruments = defaultdict(set)
    for family, events in increase_events.items():
        events.sort(key=lambda e: (e["end"], e["start"], e["investor_id"]))
        for leader in events:
            for follower in events:
                if leader["investor_id"] == follower["investor_id"]:
                    continue
                gap = (follower["start"] - leader["end"]).days
                if 0 <= gap <= LEADER_WINDOW_DAYS:
                    leader_relations.append({
                        "leader_id": leader["investor_id"], "follower_id": follower["investor_id"],
                        "symbol": leader["symbol"], "family": family, "leader_interval_end": leader["date"],
                        "follower_interval_start": follower["start"].isoformat(), "gap_days": gap,
                        "evidence": "non_overlapping_observed_increase_intervals"
                    })
                    leader_instruments[leader["investor_id"]].add(family)
    for investor_id, families in leader_instruments.items():
        investors[investor_id]["leader_events"] = sorted(families)

    sectors = []
    for sector, ids in sorted(sector_members.items()):
        sectors.append({
            "id": sector, "label": sector, "investor_ids": sorted(ids),
            "investor_count": len(ids),
            "open_position_count": sum(1 for p in sector_positions[sector]),
            "positions": sorted(sector_positions[sector], key=lambda p: (-(p["latest_market_value"] or 0), p["symbol"]))
        })

    data = {
        "schema_version": 1,
        "source": "selected_47_instrument_history_workbooks",
        "selection_rule": "47 smallest .xlsx files by byte size, excluding instrument_classification.xlsx",
        "selected_workbooks": [p.name for p in selected],
        "threshold_percent": THRESHOLD,
        "leader_window_days": LEADER_WINDOW_DAYS,
        "counts": {
            "investors": len(investors), "instruments": len(symbols),
            "instrument_families": len(family_members), "observations": len(raw_rows),
            "coholding_edges": len(edges), "leader_relations": len(leader_relations),
            "sectors": len(sectors), "sector_classification_coverage": sum(1 for s in symbols if symbol_meta[s]["sector"] != "نامشخص"),
        },
        "methodology": [
            "Investor identity links use only share_id; ondate_share_id and name-only matches are excluded.",
            "Co-holding edges mean positive disclosed ownership of the same instrument family on the same reported date; they do not prove trades or coordination.",
            "Open positions are the latest disclosed positive holdings at or above 1% on the latest observed date for that instrument.",
            "Historical positions below 1% or with zero shares are separated from positions whose latest status is not disclosed or stale; missing disclosure is not treated as a sale.",
            "Leader evidence is conservative: an observed increase interval must end before another investor's increase interval starts, within 30 days. It is not an exact transaction timestamp and is not proof of actual trade execution.",
            "Group interests are based on the official cSecVal sector registry where the selected symbols can be matched; unclassified symbols remain unknown."
        ],
        "investors": investors,
        "edges": edges,
        "leader_relations": leader_relations,
        "sectors": sectors,
        "symbols": symbol_meta,
    }
    target = OUT / "investor_network_47_data.json"
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    print(json.dumps({"output": str(target), "counts": data["counts"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

from openpyxl import load_workbook

from .core import build_network, score_0_100
from .ingest import load_observations, normalize_header


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _symbol_root(symbol: str) -> str:
    return re.sub(r"\d+$", "", symbol.strip())


def load_classification(root: Path) -> dict[str, dict]:
    path = root / "instrument_classification.xlsx"
    if not path.exists():
        return {}
    wb = load_workbook(path, read_only=True, data_only=True)
    result = {}
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        header = next(rows, None)
        if not header:
            continue
        indexes = {normalize_header(v): i for i, v in enumerate(header) if v is not None}
        symbol_index = indexes.get("symbol")
        if symbol_index is None:
            continue
        fields = {
            "isin": indexes.get("isin"),
            "title": indexes.get("full instrument title"),
            "market": indexes.get("market"),
            "flow_title": indexes.get("flowtitle"),
            "instrument_category": indexes.get("instrument category"),
            "eligibility_decision": indexes.get("eligibility decision"),
            "classification_reason": indexes.get("classification reason"),
        }
        for row in rows:
            if symbol_index >= len(row) or row[symbol_index] is None:
                continue
            symbol = str(row[symbol_index]).strip()
            if not symbol:
                continue
            item = {"classification_sheet": ws.title}
            for field, idx in fields.items():
                item[field] = str(row[idx]).strip() if idx is not None and idx < len(row) and row[idx] is not None else ""
            result[symbol] = item
    wb.close()
    return result


def _edge_record(edge, scale: float, classification: dict[str, dict]) -> dict:
    a = classification.get(edge.instrument_a, {})
    b = classification.get(edge.instrument_b, {})
    same_symbol_root = _symbol_root(edge.instrument_a) == _symbol_root(edge.instrument_b)
    same_isin = bool(a.get("isin") and a.get("isin") == b.get("isin"))
    same_title = bool(a.get("title") and a.get("title") == b.get("title"))
    possible_same_family = same_symbol_root or same_isin or same_title
    return {
        "instrument_a": edge.instrument_a,
        "instrument_b": edge.instrument_b,
        "independent_holder_count": len(edge.witnesses),
        "raw_score": edge.raw_score,
        "score_0_100": round(score_0_100(edge.raw_score, scale), 4),
        "temporal_overlap_days": sum(w.overlap_count for w in edge.witnesses),
        "first_evidence_date": min((w.first_date for w in edge.witnesses), default=None).isoformat() if edge.witnesses else None,
        "last_evidence_date": max((w.last_date for w in edge.witnesses), default=None).isoformat() if edge.witnesses else None,
        "high_confidence_holders": sum(w.confidence == "high" for w in edge.witnesses),
        "medium_confidence_holders": sum(w.confidence == "medium" for w in edge.witnesses),
        "possible_same_instrument_family": possible_same_family,
        "same_symbol_root": same_symbol_root,
        "same_isin": same_isin,
        "same_instrument_title": same_title,
        "classification_a": a,
        "classification_b": b,
    }


def analyze(root: Path, windows: list[int], top_n: int = 100) -> dict:
    paths = sorted(p for p in root.glob("*.xlsx")
                   if not p.name.startswith("~$") and p.name != "instrument_classification.xlsx")
    observations = load_observations(paths)
    distinct_identities = {(o.id_scheme, o.investor_id) for o in observations}
    instruments = {o.instrument_id for o in observations}
    classification = load_classification(root)

    networks = {}
    all_raw_scores = []
    for window in windows:
        edges = build_network(observations, window_days=window)
        networks[window] = edges
        all_raw_scores.extend(edge.raw_score for edge in edges)

    p90 = percentile(all_raw_scores, 0.90)
    scale = max(3.0, p90 / math.log(10)) if p90 else 3.0

    window_results = []
    for window, edges in networks.items():
        raw = [edge.raw_score for edge in edges]
        records = [_edge_record(edge, scale, classification) for edge in edges]
        records.sort(key=lambda x: (x["raw_score"], x["temporal_overlap_days"], x["instrument_a"], x["instrument_b"]), reverse=True)
        same_family = [x for x in records if x["possible_same_instrument_family"]]
        cross_family = [x for x in records if not x["possible_same_instrument_family"]]
        window_results.append({
            "window_days": window,
            "candidate_pair_count": len(edges),
            "possible_same_family_pair_count": len(same_family),
            "cross_family_pair_count": len(cross_family),
            "unclassified_pair_count": sum(not x["classification_a"] or not x["classification_b"] for x in records),
            "raw_score_distribution": {
                "min": min(raw) if raw else 0,
                "p50": percentile(raw, 0.50),
                "p75": percentile(raw, 0.75),
                "p90": percentile(raw, 0.90),
                "p95": percentile(raw, 0.95),
                "p99": percentile(raw, 0.99),
                "max": max(raw) if raw else 0,
            },
            "top_pairs": records[:top_n],
            "top_cross_family_pairs": cross_family[:top_n],
            "top_possible_same_family_pairs": same_family[:top_n],
        })

    return {
        "source_workbook_count": len(paths),
        "eligible_observation_count": len(observations),
        "distinct_composite_identities": len(distinct_identities),
        "distinct_instrument_count": len(instruments),
        "classified_instrument_count": len(classification),
        "allowed_id_schemes": ["share_id"],
        "score_calibration": {
            "method": "100 * (1 - exp(-raw_score / scale))",
            "scale": scale,
            "pooled_raw_score_p90": p90,
            "floor_scale": 3.0,
            "interpretation": "Display normalization only; not a probability or causal measure.",
        },
        "methodology": [
            "Only holdings_history rows with data_availability_status=observed and shares>0 are eligible.",
            "Only share_id is used for cross-instrument matching; unlinked ondate_share_id records are excluded.",
            "Identity key is (id_scheme, shareholder_id).",
            "Each independent identity contributes at most one vote per instrument pair.",
            "Repeated overlapping observations are reported as persistence, not additional independent holders.",
            "Possible same-family pairs are flagged using symbol roots, ISIN, and exact instrument titles; this is a screening heuristic, not a legal issuer mapping.",
            "Only TSETMC-published major holders are covered; this is not the complete shareholder register.",
        ],
        "windows": window_results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run real-data TSETMC investor co-holding network analysis.")
    parser.add_argument("directory", nargs="?", default=".")
    parser.add_argument("--output", default="output/network_analysis.json")
    parser.add_argument("--windows", nargs="+", type=int, default=[0, 1, 3, 5])
    parser.add_argument("--top", type=int, default=100)
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be positive")
    if any(w < 0 for w in args.windows):
        parser.error("windows must be non-negative")
    report = analyze(Path(args.directory), sorted(set(args.windows)), args.top)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "source_workbook_count": report["source_workbook_count"],
        "eligible_observation_count": report["eligible_observation_count"],
        "distinct_composite_identities": report["distinct_composite_identities"],
        "distinct_instrument_count": report["distinct_instrument_count"],
        "classified_instrument_count": report["classified_instrument_count"],
        "score_calibration": report["score_calibration"],
        "windows": [{"window_days": x["window_days"], "candidate_pair_count": x["candidate_pair_count"],
                     "possible_same_family_pair_count": x["possible_same_family_pair_count"],
                     "cross_family_pair_count": x["cross_family_pair_count"],
                     "raw_score_distribution": x["raw_score_distribution"]} for x in report["windows"]],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

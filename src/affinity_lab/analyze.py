from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from dataclasses import replace
from collections import defaultdict

from openpyxl import load_workbook

from .core import build_network, score_0_100
from .ingest import load_observations, load_legal_name_observations, normalize_header
from .validation import annotate_legal_name_candidates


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




def build_family_map(symbols: set[str], classification: dict[str, dict]) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Collapse instrument variants using symbol root, ISIN, or exact full title."""
    parent = {symbol: symbol for symbol in symbols}

    def find(symbol):
        while parent[symbol] != symbol:
            parent[symbol] = parent[parent[symbol]]
            symbol = parent[symbol]
        return symbol

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    def join_buckets(buckets):
        for members in buckets.values():
            if len(members) > 1:
                first = members[0]
                for other in members[1:]:
                    union(first, other)

    roots = defaultdict(list)
    isins = defaultdict(list)
    titles = defaultdict(list)
    for symbol in sorted(symbols):
        root = _symbol_root(symbol)
        if root:
            roots[root].append(symbol)
        meta = classification.get(symbol, {})
        if meta.get("isin"):
            isins[meta["isin"]].append(symbol)
        if meta.get("title"):
            titles[meta["title"]].append(symbol)
    join_buckets(roots)
    join_buckets(isins)
    join_buckets(titles)

    groups = defaultdict(list)
    for symbol in symbols:
        groups[find(symbol)].append(symbol)
    family_map, family_members = {}, {}
    for members in groups.values():
        members = sorted(members)
        root_names = sorted({_symbol_root(s) for s in members if _symbol_root(s)})
        family_id = root_names[0] if root_names else members[0]
        family_members[family_id] = members
        for symbol in members:
            family_map[symbol] = family_id
    return family_map, family_members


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


def _edge_record(edge, scale: float, classification: dict[str, dict], family_members: dict[str, list[str]]) -> dict:
    members_a = family_members.get(edge.instrument_a, [edge.instrument_a])
    members_b = family_members.get(edge.instrument_b, [edge.instrument_b])
    classes_a = [classification[s] for s in members_a if s in classification]
    classes_b = [classification[s] for s in members_b if s in classification]
    a = classes_a[0] if classes_a else {}
    b = classes_b[0] if classes_b else {}
    is_legal_name_candidate = bool(edge.witnesses) and all(w.id_scheme == "legal_name_exact" for w in edge.witnesses)
    return {
        "evidence_type": "exact_legal_name_candidate" if is_legal_name_candidate else "verified_share_id",
        "instrument_a": edge.instrument_a,
        "instrument_b": edge.instrument_b,
        "instrument_a_members": members_a,
        "instrument_b_members": members_b,
        "witness_count": len(edge.witnesses),
        "independent_holder_count": None if is_legal_name_candidate else len(edge.witnesses),
        "distinct_exact_legal_name_count": len(edge.witnesses) if is_legal_name_candidate else None,
        "persistent_exact_legal_name_count": sum(w.overlap_count >= 3 for w in edge.witnesses) if is_legal_name_candidate else None,
        "high_persistence_exact_legal_name_count": sum(w.overlap_count >= 30 for w in edge.witnesses) if is_legal_name_candidate else None,
        "legal_name_evidence": [
            {"normalized_name": w.investor_id, "overlap_days": w.overlap_count,
             "first_date": w.first_date.isoformat(), "last_date": w.last_date.isoformat()}
            for w in edge.witnesses
        ] if is_legal_name_candidate else [],
        "raw_score": edge.raw_score,
        "score_0_100": round(score_0_100(edge.raw_score, scale), 4),
        "temporal_overlap_days": sum(w.overlap_count for w in edge.witnesses),
        "first_evidence_date": min((w.first_date for w in edge.witnesses), default=None).isoformat() if edge.witnesses else None,
        "last_evidence_date": max((w.last_date for w in edge.witnesses), default=None).isoformat() if edge.witnesses else None,
        "high_confidence_holders": sum(w.confidence == "high" for w in edge.witnesses),
        "medium_confidence_holders": sum(w.confidence == "medium" for w in edge.witnesses),
        "possible_same_instrument_family": False,
        "same_symbol_root": False,
        "same_isin": False,
        "same_instrument_title": False,
        "classification_a": a,
        "classification_b": b,
        "classifications_a": classes_a,
        "classifications_b": classes_b,
    }


def _summarize_edges(edges, scale, classification, family_members, top_n):
    records = [_edge_record(edge, scale, classification, family_members) for edge in edges]
    records.sort(key=lambda x: (x["raw_score"], x["temporal_overlap_days"], x["instrument_a"], x["instrument_b"]), reverse=True)
    same_family = [x for x in records if x["possible_same_instrument_family"]]
    cross_family = records
    persistent = sorted(records, key=lambda x: (
        x.get("high_persistence_exact_legal_name_count") or 0,
        x.get("persistent_exact_legal_name_count") or 0,
        x.get("distinct_exact_legal_name_count") or 0,
        x["raw_score"], x["temporal_overlap_days"],
    ), reverse=True)
    return {
        "candidate_pair_count": len(records),
        "pair_count_by_min_witness_count": {
            str(minimum): sum(len(edge.witnesses) >= minimum for edge in edges)
            for minimum in (1, 2, 3, 4, 5)
        },
        "pair_count_by_persistent_legal_name_count": {
            str(minimum): sum((x.get("persistent_exact_legal_name_count") or 0) >= minimum for x in records)
            for minimum in (1, 2, 3)
        },
        "pair_count_by_high_persistence_legal_name_count": {
            str(minimum): sum((x.get("high_persistence_exact_legal_name_count") or 0) >= minimum for x in records)
            for minimum in (1, 2, 3)
        },
        "top_persistent_pairs": persistent[:top_n],
        "top_pairs_with_2plus_persistent_names": [x for x in persistent if (x.get("persistent_exact_legal_name_count") or 0) >= 2][:top_n],
        "possible_same_family_pair_count": len(same_family),
        "cross_family_pair_count": len(cross_family),
        "unclassified_pair_count": sum(not x["classification_a"] or not x["classification_b"] for x in records),
        "top_pairs": records[:top_n],
        "top_cross_family_pairs": cross_family[:top_n],
        "top_possible_same_family_pairs": same_family[:top_n],
    }


def analyze(root: Path, windows: list[int], top_n: int = 100) -> dict:
    paths = sorted(p for p in root.glob("*.xlsx")
                   if not p.name.startswith("~$") and p.name != "instrument_classification.xlsx")
    observations = load_observations(paths)
    legal_observations = load_legal_name_observations(paths)
    distinct_identities = {(o.id_scheme, o.investor_id) for o in observations}
    distinct_legal_names = {o.investor_id for o in legal_observations}
    instruments = {o.instrument_id for o in observations} | {o.instrument_id for o in legal_observations}
    classification = load_classification(root)
    family_map, family_members = build_family_map(instruments, classification)
    observations = [replace(o, instrument_id=family_map.get(o.instrument_id, o.instrument_id)) for o in observations]
    legal_observations = [replace(o, instrument_id=family_map.get(o.instrument_id, o.instrument_id)) for o in legal_observations]

    stable_networks = {}
    stable_scores = []
    for window in windows:
        stable_edges = build_network(observations, window_days=window)
        stable_networks[window] = stable_edges
        stable_scores.extend(edge.raw_score for edge in stable_edges)

    # Exact legal-name matching is deliberately same-day only. Name evidence
    # is weaker than a verified ID, so wider temporal joins would add noise and
    # unnecessary combinatorial work.
    legal_edges = build_network(legal_observations, window_days=0)
    legal_scores = [edge.raw_score for edge in legal_edges]
    stable_p90 = percentile(stable_scores, 0.90)
    stable_scale = max(3.0, stable_p90 / math.log(10)) if stable_p90 else 3.0
    legal_p90 = percentile(legal_scores, 0.90)
    legal_scale = max(3.0, legal_p90 / math.log(10)) if legal_p90 else 3.0
    legal_summary = _summarize_edges(legal_edges, legal_scale, classification, family_members, top_n)
    legal_records = [_edge_record(edge, legal_scale, classification, family_members) for edge in legal_edges]
    validation_report = annotate_legal_name_candidates(legal_records, legal_observations)

    window_results = []
    for window in windows:
        stable_edges = stable_networks[window]
        stable_raw = [edge.raw_score for edge in stable_edges]
        stable_summary = _summarize_edges(stable_edges, stable_scale, classification, family_members, top_n)
        window_results.append({
            "window_days": window,
            "verified_share_id_network": {
                **stable_summary,
                "raw_score_distribution": {
                    "min": min(stable_raw) if stable_raw else 0,
                    "p50": percentile(stable_raw, 0.50),
                    "p75": percentile(stable_raw, 0.75),
                    "p90": percentile(stable_raw, 0.90),
                    "p95": percentile(stable_raw, 0.95),
                    "p99": percentile(stable_raw, 0.99),
                    "max": max(stable_raw) if stable_raw else 0,
                },
            },
        })

    return {
        "source_workbook_count": len(paths),
        "eligible_observation_count": len(observations),
        "distinct_composite_identities": len(distinct_identities),
        "eligible_legal_name_observation_count": len(legal_observations),
        "distinct_exact_legal_names": len(distinct_legal_names),
        "distinct_instrument_count": len(instruments),
        "distinct_instrument_family_count": len(family_members),
        "instrument_families": family_members,
        "classified_instrument_count": len(classification),
        "allowed_id_schemes": ["share_id"],
        "legal_name_candidate_validation": validation_report,
        "exact_legal_name_same_day_candidates": {
            **legal_summary,
            "window_days": 0,
            "raw_score_distribution": {
                "min": min(legal_scores) if legal_scores else 0,
                "p50": percentile(legal_scores, 0.50),
                "p75": percentile(legal_scores, 0.75),
                "p90": percentile(legal_scores, 0.90),
                "p95": percentile(legal_scores, 0.95),
                "p99": percentile(legal_scores, 0.99),
                "max": max(legal_scores) if legal_scores else 0,
            },
        },
        "score_calibration": {
            "verified_share_id": {
                "method": "100 * (1 - exp(-raw_score / scale))",
                "scale": stable_scale,
                "pooled_raw_score_p90": stable_p90,
                "floor_scale": 3.0,
                "interpretation": "Display normalization only; not a probability or causal measure.",
            },
            "exact_legal_name_same_day_candidates": {
                "method": "100 * (1 - exp(-raw_score / scale))",
                "scale": legal_scale,
                "pooled_raw_score_p90": legal_p90,
                "floor_scale": 3.0,
                "interpretation": "Unverified same-day candidate evidence; not a confirmed identity or probability.",
            },
        },
        "methodology": [
            "Only holdings_history rows with data_availability_status=observed and shares>0 are eligible.",
            "Only share_id is used for verified cross-instrument ID matching; unlinked ondate_share_id records are excluded.",
            "Identity key is (id_scheme, shareholder_id).",
            "Each independent identity contributes at most one vote per instrument pair.",
            "Repeated overlapping observations are reported as persistence, not additional independent holders.",
            "Exact legal-name matches are a separate medium-confidence, same-day candidate layer and are never merged into verified IDs.",
            "Instrument variants are collapsed into families using symbol roots, ISIN, or exact full instrument titles before candidate generation; this is a screening heuristic, not a legal issuer mapping.",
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
        "eligible_legal_name_observation_count": report["eligible_legal_name_observation_count"],
        "distinct_exact_legal_names": report["distinct_exact_legal_names"],
        "distinct_instrument_count": report["distinct_instrument_count"],
        "distinct_instrument_family_count": report["distinct_instrument_family_count"],
        "classified_instrument_count": report["classified_instrument_count"],
        "windows": [{
            "window_days": x["window_days"],
            "verified_share_id_pairs": x["verified_share_id_network"]["candidate_pair_count"],
            "verified_cross_family_pairs": x["verified_share_id_network"]["cross_family_pair_count"],
            "exact_legal_name_pairs_same_day": report["exact_legal_name_same_day_candidates"]["candidate_pair_count"] if x["window_days"] == 0 else None,
            "legal_name_cross_family_pairs_same_day": report["exact_legal_name_same_day_candidates"]["cross_family_pair_count"] if x["window_days"] == 0 else None,
        } for x in report["windows"]],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

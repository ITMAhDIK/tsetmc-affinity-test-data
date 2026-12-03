from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from math import exp
from typing import Iterable


@dataclass(frozen=True, slots=True)
class Observation:
    investor_id: str
    instrument_id: str
    observed_on: date
    confidence: str = "high"
    source: str = ""
    id_scheme: str = "unknown"


@dataclass(frozen=True, slots=True)
class Witness:
    investor_id: str
    first_date: date
    second_date: date
    confidence: str
    id_scheme: str = "unknown"


@dataclass(frozen=True, slots=True)
class Edge:
    instrument_a: str
    instrument_b: str
    witnesses: tuple[Witness, ...]
    raw_score: float
    display_score: float


def score_0_100(raw_score: float, scale: float = 3.0) -> float:
    """Monotonic saturating display transform; raw score remains unmodified."""
    if raw_score < 0:
        raise ValueError("raw_score must be non-negative")
    if scale <= 0:
        raise ValueError("scale must be positive")
    return 100.0 * (1.0 - exp(-raw_score / scale))


def _canonical_pair(a: str, b: str) -> tuple[str, str]:
    if a == b:
        raise ValueError("self-edges are not allowed")
    return tuple(sorted((a, b)))


def build_network(
    observations: Iterable[Observation],
    window_days: int = 0,
    *,
    medium_weight: float = 0.5,
    scale: float = 3.0,
) -> list[Edge]:
    """Build co-holding edges from dated ownership observations.

    Investor identity is the composite (id_scheme, investor_id), never the raw
    shareholder ID alone. This prevents unrelated ID namespaces from merging.
    This measures co-holding evidence only; it does NOT infer trades,
    coordination, beneficial ownership, or causal relationships.
    """
    if window_days < 0:
        raise ValueError("window_days must be non-negative")
    if not 0 <= medium_weight <= 1:
        raise ValueError("medium_weight must be between 0 and 1")

    by_investor: dict[tuple[str, str], list[Observation]] = defaultdict(list)
    for row in observations:
        if not row.investor_id.strip() or not row.instrument_id.strip():
            continue
        scheme = row.id_scheme.strip() or "unknown"
        by_investor[(scheme, row.investor_id)].append(row)

    evidence: dict[tuple[str, str], dict[tuple[str, str, date, date], Witness]] = defaultdict(dict)
    for (scheme, investor_id), rows in by_investor.items():
        # Keep the strongest row when repeated imports disagree on confidence.
        unique: dict[tuple[str, date], Observation] = {}
        for row in rows:
            key = (row.instrument_id, row.observed_on)
            previous = unique.get(key)
            if previous is None or (row.confidence == "high" and previous.confidence != "high"):
                unique[key] = row
        rows = sorted(unique.values(), key=lambda r: (r.observed_on, r.instrument_id))
        for left, right in combinations(rows, 2):
            if left.instrument_id == right.instrument_id:
                continue
            delta = abs((right.observed_on - left.observed_on).days)
            if delta > window_days:
                continue
            a, b = _canonical_pair(left.instrument_id, right.instrument_id)
            d1, d2 = sorted((left.observed_on, right.observed_on))
            confidence = "medium" if "medium" in (left.confidence, right.confidence) else "high"
            key = (scheme, investor_id, d1, d2)
            evidence[(a, b)].setdefault(key, Witness(investor_id, d1, d2, confidence, scheme))

    edges: list[Edge] = []
    for (a, b), witness_map in sorted(evidence.items()):
        witnesses = tuple(sorted(witness_map.values(), key=lambda w: (w.id_scheme, w.investor_id, w.first_date, w.second_date)))
        raw = sum(1.0 if w.confidence == "high" else medium_weight for w in witnesses)
        edges.append(Edge(a, b, witnesses, raw, score_0_100(raw, scale)))
    return edges


def robustness_summary(edge: Edge, medium_weight: float = 0.5, scale: float = 3.0) -> dict[str, float | int]:
    """Leave-one-largest-witness-out and medium-confidence sensitivity."""
    weights = [1.0 if w.confidence == "high" else medium_weight for w in edge.witnesses]
    raw_without_largest = max(0.0, sum(weights) - (max(weights) if weights else 0.0))
    high_only = float(sum(1 for w in edge.witnesses if w.confidence == "high"))
    return {
        "witness_count": len(edge.witnesses),
        "raw_score": edge.raw_score,
        "score_0_100": edge.display_score,
        "raw_without_largest_witness": raw_without_largest,
        "score_without_largest_witness": score_0_100(raw_without_largest, scale),
        "high_confidence_only_raw": high_only,
        "high_confidence_only_score": score_0_100(high_only, scale),
    }


def deduplicate_mirrored_evidence(rows: Iterable[tuple[str, str, str, date, date]]) -> set[tuple[str, str, str, date, date]]:
    """Deduplicate A-B/B-A mirrors while retaining investor and date evidence."""
    result = set()
    for investor, a, b, d1, d2 in rows:
        left, right = _canonical_pair(a, b)
        first, second = sorted((d1, d2))
        result.add((investor, left, right, first, second))
    return result

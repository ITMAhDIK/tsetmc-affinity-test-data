from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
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
    identity_status: str = "unknown"


@dataclass(frozen=True, slots=True)
class Witness:
    investor_id: str
    first_date: date
    last_date: date
    confidence: str
    id_scheme: str = "unknown"
    overlap_count: int = 1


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


def build_network(observations: Iterable[Observation], window_days: int = 0, *,
                  medium_weight: float = 0.5, scale: float = 3.0) -> list[Edge]:
    """Build co-holding edges; each composite investor identity votes once per pair.

    Repeated overlapping snapshots increase temporal persistence metadata, not
    the independent-holder score. This is co-holding evidence, not proof of
    trading coordination, common beneficial ownership, or causality.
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

    evidence: dict[tuple[str, str], dict[tuple[str, str], dict]] = defaultdict(dict)
    for (scheme, investor_id), rows in by_investor.items():
        unique: dict[tuple[str, date], Observation] = {}
        for row in rows:
            key = (row.instrument_id, row.observed_on)
            previous = unique.get(key)
            if previous is None or (row.confidence == "high" and previous.confidence != "high"):
                unique[key] = row
        rows = sorted(unique.values(), key=lambda r: (r.observed_on, r.instrument_id))

        # Sliding window avoids scanning every historical pair for long series.
        for i, left in enumerate(rows):
            j = i + 1
            while j < len(rows) and (rows[j].observed_on - left.observed_on).days <= window_days:
                right = rows[j]
                j += 1
                if left.instrument_id == right.instrument_id:
                    continue
                a, b = _canonical_pair(left.instrument_id, right.instrument_id)
                first, second = sorted((left.observed_on, right.observed_on))
                confidence = "medium" if "medium" in (left.confidence, right.confidence) else "high"
                identity = (scheme, investor_id)
                acc = evidence[(a, b)].setdefault(identity, {"dates": set(), "confidence": "high"})
                # Anchor each qualifying pair to its later observation day so
                # cross-combinations inside a multi-day window do not inflate persistence.
                acc["dates"].add(second)
                if confidence == "medium":
                    acc["confidence"] = "medium"

    edges = []
    for (a, b), identity_map in sorted(evidence.items()):
        witnesses = []
        for (scheme, investor_id), acc in identity_map.items():
            overlap_dates = acc["dates"]
            witnesses.append(Witness(investor_id, min(overlap_dates), max(overlap_dates),
                                     acc["confidence"], scheme, len(overlap_dates)))
        witnesses = tuple(sorted(witnesses, key=lambda w: (w.id_scheme, w.investor_id)))
        raw = sum(1.0 if w.confidence == "high" else medium_weight for w in witnesses)
        edges.append(Edge(a, b, witnesses, raw, score_0_100(raw, scale)))
    return edges


def robustness_summary(edge: Edge, medium_weight: float = 0.5, scale: float = 3.0) -> dict[str, float | int]:
    """Leave-one-independent-investor-out and medium-confidence sensitivity."""
    weights = [1.0 if w.confidence == "high" else medium_weight for w in edge.witnesses]
    raw_without_largest = max(0.0, sum(weights) - (max(weights) if weights else 0.0))
    high_only = float(sum(1 for w in edge.witnesses if w.confidence == "high"))
    return {
        "witness_count": len(edge.witnesses),
        "raw_score": edge.raw_score,
        "score_0_100": edge.display_score,
        "total_overlap_observations": sum(w.overlap_count for w in edge.witnesses),
        "raw_without_largest_witness": raw_without_largest,
        "score_without_largest_witness": score_0_100(raw_without_largest, scale),
        "high_confidence_only_raw": high_only,
        "high_confidence_only_score": score_0_100(high_only, scale),
    }


def deduplicate_mirrored_evidence(rows: Iterable[tuple]) -> set[tuple]:
    """Deduplicate A-B/B-A mirrors; accept legacy 5-tuples or scheme-aware 6-tuples."""
    result = set()
    for row in rows:
        if len(row) == 5:
            investor, a, b, d1, d2 = row
            scheme = "unknown"
        elif len(row) == 6:
            scheme, investor, a, b, d1, d2 = row
        else:
            raise ValueError("evidence rows must contain 5 or 6 fields")
        left, right = _canonical_pair(a, b)
        first, second = sorted((d1, d2))
        result.add((scheme, investor, left, right, first, second))
    return result

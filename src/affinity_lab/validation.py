from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Iterable

# Generic legal-form and fund-description words carry little identity information.
_STOPWORDS = {
    "شرکت", "سهامی", "خاص", "عام", "صندوق", "سرمایه", "گذاری", "موسسه",
    "مؤسسه", "سازمان", "بانک", "بیمه", "مالی", "توسعه", "مشترک", "اختصاصی",
    "بازارگردانی", "بازار", "گردانی", "اوراق", "بهادار", "محدود", "مسئولیت",
    "با", "و", "از", "در", "به", "برای", "استان", "مدیریت", "مدیر",
    "دارایی", "سبد", "گردان", "تامین", "تأمین", "اعتبار", "تعاونی",
}
_TOKEN_RE = re.compile(r"[آ-یa-z0-9]{3,}", re.IGNORECASE)


def distinctive_tokens(name: str) -> set[str]:
    tokens = {t for t in _TOKEN_RE.findall(name or "") if t not in _STOPWORDS}
    # Common Persian nisba/adjectival suffixes can be attached to a proper name.
    # Retain this high-signal suffix as a dependency hint (not an identity claim).
    if any(token.endswith("رضوی") for token in tokens):
        tokens.add("رضوی")
    return tokens


def _witness_components(evidence: list[dict]) -> list[list[dict]]:
    """Group legal names likely belonging to one organization/family.

    A shared distinctive token is treated as a dependency warning, not proof
    that the names are the same legal entity.
    """
    parent = list(range(len(evidence)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    tokens = [distinctive_tokens(x.get("normalized_name", "")) for x in evidence]
    for i in range(len(evidence)):
        for j in range(i + 1, len(evidence)):
            if tokens[i] & tokens[j]:
                union(i, j)
    groups: dict[int, list[dict]] = defaultdict(list)
    for i, item in enumerate(evidence):
        groups[find(i)].append(item)
    return list(groups.values())


def annotate_legal_name_candidates(records: list[dict], observations: Iterable, *,
                                    persistent_days: int = 30,
                                    hub_fraction: float = 0.10) -> dict:
    """Add rarity-, persistence-, and witness-dependence diagnostics.

    This is a conservative screening layer. It does not turn name matches into
    verified identities and does not claim statistical significance.
    """
    if persistent_days < 1:
        raise ValueError("persistent_days must be positive")
    observations = list(observations)
    instrument_universe = {o.instrument_id for o in observations}
    name_instruments: dict[str, set[str]] = defaultdict(set)
    for row in observations:
        name_instruments[row.investor_id].add(row.instrument_id)
    universe_size = max(1, len(instrument_universe))
    degree = {name: len(items) for name, items in name_instruments.items()}
    hub_cutoff = max(5, math.ceil(universe_size * hub_fraction))

    tiers = Counter()
    enriched = []
    for source in records:
        row = dict(source)
        evidence = list(row.get("legal_name_evidence") or [])
        components = _witness_components(evidence)
        weighted = 0.0
        persistent_groups = 0
        hub_names = 0
        name_details = []
        for item in evidence:
            name = item.get("normalized_name", "")
            d = degree.get(name, 0)
            idf = 1.0 + math.log((universe_size + 1) / (d + 1))
            days = int(item.get("overlap_days") or 0)
            persistence = 0.5 + 0.5 * min(days / persistent_days, 1.0)
            weighted += idf * persistence
            is_hub = d >= hub_cutoff
            hub_names += int(is_hub)
            name_details.append({
                "normalized_name": name,
                "instrument_family_degree": d,
                "inverse_frequency_weight": round(idf, 4),
                "overlap_days": days,
                "persistent": days >= persistent_days,
                "hub_name": is_hub,
            })
        for group in components:
            if any(int(x.get("overlap_days") or 0) >= persistent_days for x in group):
                persistent_groups += 1

        independent_groups = len(components)
        persistent_names = sum(int(x.get("overlap_days") or 0) >= persistent_days for x in evidence)
        if independent_groups >= 2 and persistent_groups >= 2:
            tier = "strong_screening_candidate"
        elif independent_groups >= 2 and persistent_groups >= 1:
            tier = "review_candidate"
        else:
            tier = "weak_or_dependent_evidence"
        tiers[tier] += 1
        row.update({
            "independent_witness_group_count": independent_groups,
            "persistent_independent_witness_group_count": persistent_groups,
            "persistent_name_count_30d": persistent_names,
            "hub_name_count": hub_names,
            "rarity_persistence_score": round(weighted, 4),
            "validation_tier": tier,
            "validation_name_details": name_details,
            "validation_notes": [
                "Names sharing distinctive tokens are grouped to avoid counting likely related entities as independent witnesses.",
                "High-frequency names are down-weighted by instrument-family degree.",
                "Persistence is measured as matched observation days, not continuous elapsed time.",
                "This tier is a review priority, not a probability, confirmed identity, or proof of coordination.",
            ],
        })
        enriched.append(row)

    enriched.sort(key=lambda x: (
        x["validation_tier"] == "strong_screening_candidate",
        x["persistent_independent_witness_group_count"],
        x["independent_witness_group_count"],
        x["rarity_persistence_score"],
    ), reverse=True)
    return {
        "candidate_pair_count": len(enriched),
        "persistent_days_threshold": persistent_days,
        "instrument_family_universe": universe_size,
        "hub_degree_cutoff": hub_cutoff,
        "distinct_legal_names": len(degree),
        "validation_tier_counts": dict(tiers),
        "top_validated_pairs": enriched[:100],
        "all_validated_pairs": enriched,
        "methodology": [
            "Legal names are not verified shareholder IDs and remain a separate candidate layer.",
            "Name frequency is measured by the number of instrument families in which the exact normalized name appears.",
            "Inverse-frequency weighting reduces the influence of names appearing across many instrument families.",
            "Names sharing distinctive non-generic tokens are grouped as potentially dependent witnesses; this is a conservative heuristic.",
            f"Persistence requires at least {persistent_days} matched observation days for the witness group.",
            "No statistical p-value is reported: the current workbook set lacks a validated independent ground-truth label set, and this layer is a screening/ranking method only.",
        ],
    }

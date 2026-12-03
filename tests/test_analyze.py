from datetime import date

from affinity_lab.analyze import build_family_map, percentile, _symbol_root, _edge_record
from affinity_lab.core import Edge, Witness


def test_percentile_interpolates_and_handles_empty():
    assert percentile([], 0.9) == 0
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([1, 2, 3, 4, 5], 0.9) == 4.6


def test_symbol_root_flags_numeric_suffix_variants():
    assert _symbol_root("وسرمايه3") == _symbol_root("وسرمايه")
    assert _symbol_root("شيفته2") == _symbol_root("شيفته3")
    assert _symbol_root("ABC") == "ABC"


def test_family_map_collapses_suffix_variants_and_same_isin():
    symbols = {"AAA", "AAA3", "BBB", "CCC"}
    classification = {
        "BBB": {"isin": "ISIN-1", "title": "Company B"},
        "CCC": {"isin": "ISIN-1", "title": "Company B"},
    }
    family_map, members = build_family_map(symbols, classification)
    assert family_map["AAA"] == family_map["AAA3"]
    assert family_map["BBB"] == family_map["CCC"]
    assert len(members) == 2


def test_legal_name_evidence_is_not_mislabeled_as_verified_holders():
    d = date(2026, 1, 1)
    witnesses = (
        Witness("company A", d, d, "medium", "legal_name_exact", 100),
        Witness("company B", d, d, "medium", "legal_name_exact", 4),
        Witness("company C", d, d, "medium", "legal_name_exact", 1),
    )
    edge = Edge("AAA", "BBB", witnesses, 1.5, 39.0)
    record = _edge_record(edge, 3.0, {}, {"AAA": ["AAA"], "BBB": ["BBB"]})
    assert record["evidence_type"] == "exact_legal_name_candidate"
    assert record["independent_holder_count"] is None
    assert record["distinct_exact_legal_name_count"] == 3
    assert record["persistent_exact_legal_name_count"] == 2
    assert record["high_persistence_exact_legal_name_count"] == 1
    assert record["legal_name_evidence"][0]["normalized_name"] == "company A"

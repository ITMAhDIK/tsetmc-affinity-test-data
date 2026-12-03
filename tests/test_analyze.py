from datetime import date

from affinity_lab.analyze import build_family_map, percentile, _symbol_root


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

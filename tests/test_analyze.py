from affinity_lab.analyze import percentile, _symbol_root


def test_percentile_interpolates_and_handles_empty():
    assert percentile([], 0.9) == 0
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([1, 2, 3, 4, 5], 0.9) == 4.6


def test_symbol_root_flags_numeric_suffix_variants():
    assert _symbol_root("وسرمايه3") == _symbol_root("وسرمايه")
    assert _symbol_root("شيفته2") == _symbol_root("شيفته3")
    assert _symbol_root("ABC") == "ABC"

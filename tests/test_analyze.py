from affinity_lab.analyze import percentile


def test_percentile_interpolates_and_handles_empty():
    assert percentile([], 0.9) == 0
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([1, 2, 3, 4, 5], 0.9) == 4.6

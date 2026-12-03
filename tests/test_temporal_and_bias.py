from datetime import date, timedelta

from affinity_lab.core import Observation, build_network


def test_time_window_changes_candidate_set_as_expected():
    base = date(2026, 1, 1)
    rows = [Observation("H1", "A", base), Observation("H1", "B", base + timedelta(days=1)),
            Observation("H2", "A", base), Observation("H2", "C", base + timedelta(days=4))]
    assert {(e.instrument_a, e.instrument_b) for e in build_network(rows, 0)} == set()
    assert {(e.instrument_a, e.instrument_b) for e in build_network(rows, 1)} == {("A", "B")}
    assert {(e.instrument_a, e.instrument_b) for e in build_network(rows, 3)} == {("A", "B")}
    assert {(e.instrument_a, e.instrument_b) for e in build_network(rows, 5)} == {("A", "B"), ("A", "C")}


def test_instrument_pair_order_does_not_change_edge_identity():
    rows1 = [Observation("H1", "A", date(2026, 1, 1)), Observation("H1", "B", date(2026, 1, 1))]
    rows2 = list(reversed(rows1))
    e1, e2 = build_network(rows1)[0], build_network(rows2)[0]
    assert (e1.instrument_a, e1.instrument_b, e1.raw_score) == (e2.instrument_a, e2.instrument_b, e2.raw_score)


def test_same_investor_repeated_snapshots_count_once_but_track_persistence():
    rows = [Observation("H1", "A", date(2026, 1, 1)), Observation("H1", "B", date(2026, 1, 1)),
            Observation("H1", "A", date(2026, 1, 2)), Observation("H1", "B", date(2026, 1, 2))]
    edge = build_network(rows, 0)[0]
    assert len(edge.witnesses) == 1
    assert edge.witnesses[0].overlap_count == 2
    assert edge.raw_score == 1

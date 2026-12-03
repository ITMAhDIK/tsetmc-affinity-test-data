from datetime import date, timedelta

import pytest

from affinity_lab.core import Observation, build_network, deduplicate_mirrored_evidence, robustness_summary, score_0_100


def obs(holder, instrument, day, confidence="high"):
    return Observation(holder, instrument, date(2026, 1, 1) + timedelta(days=day), confidence)


def test_same_day_shared_holder_creates_one_undirected_edge():
    edges = build_network([obs("H1", "A", 0), obs("H1", "B", 0)])
    assert len(edges) == 1
    assert (edges[0].instrument_a, edges[0].instrument_b) == ("A", "B")
    assert edges[0].raw_score == 1


def test_window_boundaries_are_inclusive_and_separate():
    rows = [obs("H1", "A", 0), obs("H1", "B", 3)]
    assert len(build_network(rows, window_days=2)) == 0
    assert len(build_network(rows, window_days=3)) == 1
    assert len(build_network(rows, window_days=5)) == 1


def test_mirrored_and_duplicate_source_rows_do_not_inflate_witness():
    rows = [obs("H1", "A", 0), obs("H1", "B", 0), obs("H1", "A", 0), obs("H1", "B", 0)]
    edge = build_network(rows)[0]
    assert len(edge.witnesses) == 1
    mirrored = deduplicate_mirrored_evidence([
        ("H1", "A", "B", date(2026, 1, 1), date(2026, 1, 2)),
        ("H1", "B", "A", date(2026, 1, 2), date(2026, 1, 1)),
    ])
    assert len(mirrored) == 1


def test_independent_holders_add_independent_witnesses():
    edge = build_network([obs("H1", "A", 0), obs("H1", "B", 0),
                          obs("H2", "A", 0), obs("H2", "B", 0)])[0]
    assert len(edge.witnesses) == 2
    assert edge.raw_score == 2


def test_medium_confidence_is_downweighted_and_can_be_removed():
    edge = build_network([obs("H1", "A", 0), obs("H1", "B", 0, "medium"),
                          obs("H2", "A", 0), obs("H2", "B", 0)])[0]
    assert edge.raw_score == pytest.approx(1.5)
    result = robustness_summary(edge)
    assert result["high_confidence_only_raw"] == 1


def test_score_transform_is_monotonic_bounded_and_preserves_raw():
    values = [score_0_100(x) for x in (0, 1, 3, 10, 100)]
    assert values == sorted(values)
    assert values[0] == 0
    assert all(0 <= x < 100 for x in values)
    assert score_0_100(3) == pytest.approx(63.2120559)


def test_invalid_parameters_and_same_instrument_pairs_are_rejected_or_ignored():
    with pytest.raises(ValueError):
        score_0_100(-1)
    with pytest.raises(ValueError):
        score_0_100(1, 0)
    with pytest.raises(ValueError):
        build_network([], window_days=-1)
    # A holder's repeated snapshots of the same instrument cannot create a self-edge.
    assert build_network([obs("H1", "A", 0), obs("H1", "A", 0)]) == []


def test_raw_shareholder_ids_from_different_schemes_are_distinct_people():
    rows = [
        Observation("42", "A", date(2026, 1, 1), id_scheme="holder_id"),
        Observation("42", "B", date(2026, 1, 1), id_scheme="holder_id"),
        Observation("42", "A", date(2026, 1, 1), id_scheme="share_id"),
        Observation("42", "B", date(2026, 1, 1), id_scheme="share_id"),
    ]
    edge = build_network(rows)[0]
    assert len(edge.witnesses) == 2
    assert {w.id_scheme for w in edge.witnesses} == {"holder_id", "share_id"}
    assert edge.raw_score == 2


def test_duplicate_observation_keeps_highest_confidence():
    rows = [
        obs("H1", "A", 0, "medium"),
        obs("H1", "A", 0, "high"),
        obs("H1", "B", 0, "high"),
    ]
    edge = build_network(rows)[0]
    assert edge.raw_score == 1
    assert edge.witnesses[0].confidence == "high"


def test_leave_one_largest_witness_out_is_not_stronger():
    edge = build_network([obs("H1", "A", 0), obs("H1", "B", 0),
                          obs("H2", "A", 0), obs("H2", "B", 0),
                          obs("H3", "A", 0), obs("H3", "B", 0)])[0]
    summary = robustness_summary(edge)
    assert summary["raw_without_largest_witness"] == 2
    assert summary["score_without_largest_witness"] < summary["score_0_100"]

from datetime import date
from types import SimpleNamespace

from affinity_lab.validation import annotate_legal_name_candidates


def _obs(name, instrument):
    return SimpleNamespace(investor_id=name, instrument_id=instrument)


def test_shared_distinctive_token_groups_dependent_legal_names():
    observations = [
        _obs("شرکت سرمایه گذاری پیشگامان سریررضوی", "A"),
        _obs("صندوق سرمایه گذاری فخررضوی", "A"),
        _obs("سازمان استان قدس رضوی", "A"),
        _obs("شرکت سرمایه گذاری پیشگامان سریررضوی", "B"),
        _obs("صندوق سرمایه گذاری فخررضوی", "B"),
        _obs("سازمان استان قدس رضوی", "B"),
    ]
    record = {
        "instrument_a": "A", "instrument_b": "B",
        "legal_name_evidence": [
            {"normalized_name": "شرکت سرمایه گذاری پیشگامان سریررضوی", "overlap_days": 90},
            {"normalized_name": "صندوق سرمایه گذاری فخررضوی", "overlap_days": 60},
            {"normalized_name": "سازمان استان قدس رضوی", "overlap_days": 45},
        ],
    }
    result = annotate_legal_name_candidates([record], observations)
    pair = result["all_validated_pairs"][0]
    assert pair["independent_witness_group_count"] == 1
    assert pair["persistent_independent_witness_group_count"] == 1
    assert pair["validation_tier"] == "weak_or_dependent_evidence"


def test_independent_persistent_names_receive_review_tier():
    observations = [
        _obs("صندوق سرمایه گذاری اهرمی سپهر", "A"),
        _obs("شرکت بیمه البرز", "A"),
        _obs("صندوق سرمایه گذاری اهرمی سپهر", "B"),
        _obs("شرکت بیمه البرز", "B"),
    ]
    record = {
        "instrument_a": "A", "instrument_b": "B",
        "legal_name_evidence": [
            {"normalized_name": "صندوق سرمایه گذاری اهرمی سپهر", "overlap_days": 40},
            {"normalized_name": "شرکت بیمه البرز", "overlap_days": 35},
        ],
    }
    result = annotate_legal_name_candidates([record], observations)
    pair = result["all_validated_pairs"][0]
    assert pair["independent_witness_group_count"] == 2
    assert pair["persistent_independent_witness_group_count"] == 2
    assert pair["validation_tier"] == "strong_screening_candidate"


def test_high_frequency_names_are_flagged_and_downweighted():
    observations = []
    for instrument in ("A", "B", "C", "D", "E", "F", "G", "H"):
        observations.append(_obs("صندوق سرمایه گذاری مشترک فراگیر", instrument))
    observations.extend([_obs("شرکت بیمه البرز", "A"), _obs("شرکت بیمه البرز", "B")])
    record = {
        "instrument_a": "A", "instrument_b": "B",
        "legal_name_evidence": [
            {"normalized_name": "صندوق سرمایه گذاری مشترک فراگیر", "overlap_days": 90},
            {"normalized_name": "شرکت بیمه البرز", "overlap_days": 90},
        ],
    }
    result = annotate_legal_name_candidates([record], observations)
    pair = result["all_validated_pairs"][0]
    details = {x["normalized_name"]: x for x in pair["validation_name_details"]}
    assert details["صندوق سرمایه گذاری مشترک فراگیر"]["hub_name"] is True
    assert details["صندوق سرمایه گذاری مشترک فراگیر"]["inverse_frequency_weight"] < details["شرکت بیمه البرز"]["inverse_frequency_weight"]

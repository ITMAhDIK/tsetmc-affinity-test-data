from datetime import date
from pathlib import Path

from openpyxl import Workbook

from affinity_lab.analyze import percentile, _symbol_root
from affinity_lab.ingest import iter_legal_name_observations, normalize_legal_name


def test_percentile_interpolates_and_handles_empty():
    assert percentile([], 0.9) == 0
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([1, 2, 3, 4, 5], 0.9) == 4.6


def test_symbol_root_flags_numeric_suffix_variants():
    assert _symbol_root("وسرمايه3") == _symbol_root("وسرمايه")
    assert _symbol_root("شيفته2") == _symbol_root("شيفته3")
    assert _symbol_root("ABC") == "ABC"


def test_legal_name_normalization_is_persian_aware_and_conservative():
    assert normalize_legal_name(" شركتِ سرمايه‌گذاری كيان، ") == "شرکت سرمایه گذاری کیان"
    assert normalize_legal_name("شخص حقیقی") == ""


def test_exact_legal_name_candidates_exclude_individuals_and_absence_rows(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    ws.append(["symbol", "date_gregorian", "shareholder_name", "shareholder_type", "shares", "data_availability_status"])
    ws.append(["AAA", "2026-01-01", "شرکت سرمایه گذاری کیان", "legal", 100, "observed"])
    ws.append(["BBB", "2026-01-01", "شرکت سرمایه گذاری کیان", "legal", 200, "observed"])
    ws.append(["CCC", "2026-01-01", "شخص حقیقی", "individual", 300, "observed"])
    ws.append(["DDD", "2026-01-01", "شرکت سرمایه گذاری کیان", "legal", None, "not_disclosed_on_date"])
    path = tmp_path / "sample.xlsx"
    wb.save(path)
    rows = list(iter_legal_name_observations([path]))
    assert len(rows) == 2
    assert {row["instrument_id"] for row in rows} == {"AAA", "BBB"}
    assert all(row["confidence"] == "medium" for row in rows)
    assert rows[0]["id_scheme"] == "legal_name_exact"

from datetime import date
from pathlib import Path

from openpyxl import Workbook

from affinity_lab.ingest import detect_columns, iter_observations, parse_observed_date


def test_gregorian_companion_column_is_preferred_over_jalali_date():
    headers = ["symbol", "date", "shareholder_id", "id_scheme", "date_gregorian"]
    detected = detect_columns(headers)
    assert detected["observed_on"] == "date_gregorian"


def test_parse_only_unambiguous_gregorian_dates():
    assert parse_observed_date("2026-12-03") == date(2026, 12, 3)
    assert parse_observed_date("2026/12/03") == date(2026, 12, 3)
    assert parse_observed_date("1405/09/12") is None
    assert parse_observed_date("not-a-date") is None


def test_iter_observations_uses_gregorian_companion_and_composite_id_scheme(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    ws.append(["symbol", "date", "shareholder_id", "id_scheme", "date_gregorian"])
    ws.append(["ABC", "1405/09/12", "42", "share_id", "2026-12-03"])
    path = tmp_path / "ABC.xlsx"
    wb.save(path)
    rows = list(iter_observations([path]))
    assert len(rows) == 1
    assert rows[0]["observed_on"] == date(2026, 12, 3)
    assert rows[0]["id_scheme"] == "share_id"

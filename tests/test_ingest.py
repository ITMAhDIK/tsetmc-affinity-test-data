from datetime import date
from pathlib import Path

from openpyxl import Workbook

from affinity_lab.ingest import detect_columns, iter_observations, parse_observed_date


def test_gregorian_companion_column_is_preferred_over_jalali_date():
    headers = ["symbol", "date", "shareholder_id", "id_scheme", "date_gregorian"]
    assert detect_columns(headers)["observed_on"] == "date_gregorian"


def test_parse_only_unambiguous_gregorian_dates():
    assert parse_observed_date("2026-12-03") == date(2026, 12, 3)
    assert parse_observed_date("2026/12/03") == date(2026, 12, 3)
    assert parse_observed_date("1405/09/12") is None
    assert parse_observed_date("not-a-date") is None


def test_iter_observations_uses_gregorian_companion_and_composite_id_scheme(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    ws.append(["symbol", "date", "shareholder_id", "id_scheme", "date_gregorian", "shares", "data_availability_status", "identity_status"])
    ws.append(["ABC", "1405/09/12", "42", "share_id", "2026-12-03", 100, "observed", "inferred_exact_match"])
    path = tmp_path / "ABC.xlsx"
    wb.save(path)
    rows = list(iter_observations([path]))
    assert len(rows) == 1
    assert rows[0]["observed_on"] == date(2026, 12, 3)
    assert rows[0]["id_scheme"] == "share_id"
    assert rows[0]["confidence"] == "high"


def test_ingestion_ignores_absence_records_and_non_holdings_sheets(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    headers = ["symbol", "date", "date_gregorian", "shareholder_id", "id_scheme", "shares", "data_availability_status", "identity_status"]
    ws.append(headers)
    ws.append(["ABC", "1405/09/12", "2026-12-03", "1", "share_id", 100, "observed", "inferred_exact_match"])
    ws.append(["ABC", "1405/09/12", "2026-12-03", "2", "share_id", None, "not_disclosed_on_date", "unlinked_record_id"])
    ws.append(["ABC", "1405/09/12", "2026-12-03", "3", "share_id", 100, "observed", "ambiguous_not_linked"])
    ws2 = wb.create_sheet("reconciliation")
    ws2.append(headers)
    ws2.append(["ABC", "1405/09/12", "2026-12-03", "4", "share_id", 100, "observed", "inferred_exact_match"])
    path = tmp_path / "ABC.xlsx"
    wb.save(path)
    rows = list(iter_observations([path]))
    assert len(rows) == 1
    assert rows[0]["investor_id"] == "1"


def test_ondate_share_id_is_excluded_by_default(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    ws.append(["symbol", "date", "date_gregorian", "shareholder_id", "id_scheme", "shares", "data_availability_status", "identity_status"])
    ws.append(["ABC", "1405/09/12", "2026-12-03", "1", "share_id", 100, "observed", "inferred_exact_match"])
    ws.append(["ABC", "1405/09/12", "2026-12-03", "1", "ondate_share_id", 100, "observed", "unlinked_record_id"])
    path = tmp_path / "ABC.xlsx"
    wb.save(path)
    rows = list(iter_observations([path]))
    assert len(rows) == 1
    assert rows[0]["id_scheme"] == "share_id"
    all_schemes = list(iter_observations([path], allowed_id_schemes={"share_id", "ondate_share_id"}))
    assert len(all_schemes) == 2


def test_unlinked_source_records_receive_medium_confidence(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    ws.append(["symbol", "date", "date_gregorian", "shareholder_id", "id_scheme", "shares", "data_availability_status", "identity_status"])
    ws.append(["ABC", "1405/09/12", "2026-12-03", "1", "share_id", 100, "observed", "unlinked_record_id"])
    path = tmp_path / "ABC.xlsx"
    wb.save(path)
    rows = list(iter_observations([path]))
    assert rows[0]["confidence"] == "medium"

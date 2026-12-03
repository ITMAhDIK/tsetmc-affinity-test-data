from pathlib import Path
from openpyxl import Workbook

from affinity_lab.audit import audit
from affinity_lab.ingest import inspect_workbook


def test_audit_counts_workbooks_and_reports_headers(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    ws.append(["symbol", "date", "shareholder_id", "id_scheme", "shares"])
    ws.append(["ABC", "2026-01-01", "123", "holder_id", 100])
    wb.save(tmp_path / "sample.xlsx")

    report = audit(tmp_path)
    assert report["xlsx_count"] == 1
    assert report["worksheet_count"] == 1
    assert report["worksheets"][0]["headers"] == ["symbol", "date", "shareholder_id", "id_scheme", "shares"]
    profile = report["holdings_history_profile"]
    assert profile["rows"] == 1
    assert profile["distinct_investor_keys"] == 1
    assert profile["id_scheme_counts"] == {"holder_id": 1}
    assert profile["distinct_instruments"] == 1


def test_corrupt_workbook_is_reported_not_silently_ignored(tmp_path: Path):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not an xlsx")
    result = inspect_workbook(path)
    assert len(result) == 1
    assert result[0].error is not None


def test_audit_counts_empty_data_rows_and_reports_missing_critical_fields(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "holdings_history"
    ws.append(["symbol", "date", "shareholder_id", "id_scheme", "shares"])
    ws.append(["ABC", "2026-01-01", None, None, None])
    wb.save(tmp_path / "sample.xlsx")
    profile = audit(tmp_path)["holdings_history_profile"]
    assert profile["rows"] == 1
    assert profile["rows_missing_investor_id"] == 1
    assert profile["rows_missing_id_scheme"] == 1
    assert profile["rows_missing_shares"] == 1

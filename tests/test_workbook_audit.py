from pathlib import Path
from openpyxl import Workbook

from affinity_lab.audit import audit
from affinity_lab.ingest import inspect_workbook


def test_audit_counts_workbooks_and_reports_headers(tmp_path: Path):
    wb = Workbook()
    ws = wb.active
    ws.append(["شناسه سهامدار", "تاریخ", "کد نماد"])
    ws.append(["123", "2026-01-01", "ABC"])
    wb.save(tmp_path / "sample.xlsx")

    report = audit(tmp_path)
    assert report["xlsx_count"] == 1
    assert report["worksheet_count"] == 1
    assert report["worksheets"][0]["headers"] == ["شناسه سهامدار", "تاریخ", "کد نماد"]


def test_corrupt_workbook_is_reported_not_silently_ignored(tmp_path: Path):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not an xlsx")
    result = inspect_workbook(path)
    assert len(result) == 1
    assert result[0].error is not None

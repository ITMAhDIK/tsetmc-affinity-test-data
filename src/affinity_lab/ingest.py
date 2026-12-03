from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from openpyxl import load_workbook

ALIASES = {
    "investor_id": {"investor_id", "shareholder_id", "holder_id", "شناسه سهامدار", "کد سهامدار", "کد ملی", "شناسه"},
    "instrument_id": {"instrument_id", "ins_code", "instrument", "کد نماد", "شناسه نماد", "کد"},
    "observed_on": {"date", "trade_date", "snapshot_date", "تاریخ", "تاريخ", "تاریخ گزارش"},
    "confidence": {"confidence", "اطمینان"},
}


@dataclass(frozen=True)
class WorkbookAudit:
    path: str
    sheet: str
    header_row: int
    headers: tuple[str, ...]
    detected: dict[str, str]
    data_rows: int
    error: str | None = None


def _norm(value: object) -> str:
    return " ".join(str(value or "").strip().lower().replace("\u200c", " ").split())


def inspect_workbook(path: Path) -> list[WorkbookAudit]:
    audits: list[WorkbookAudit] = []
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            header_row = 0
            headers: tuple[str, ...] = ()
            for idx, row in enumerate(ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 30), values_only=True), 1):
                values = tuple(str(v).strip() if v is not None else "" for v in row)
                if sum(bool(v) for v in values) >= 2:
                    header_row, headers = idx, values
                    break
            normalized = {_norm(h): h for h in headers if h}
            detected = {}
            for field, aliases in ALIASES.items():
                for alias in aliases:
                    if _norm(alias) in normalized:
                        detected[field] = normalized[_norm(alias)]
                        break
            audits.append(WorkbookAudit(str(path), ws.title, header_row, headers, detected,
                                        max(0, (ws.max_row or 0) - header_row)))
        wb.close()
    except Exception as exc:
        audits.append(WorkbookAudit(str(path), "", 0, (), {}, 0, f"{type(exc).__name__}: {exc}"))
    return audits


def iter_observations(paths: list[Path], *, column_map: dict[str, str] | None = None) -> Iterator[dict]:
    """Read normalized observations; explicit column_map overrides alias detection."""
    mapping = column_map or {}
    for path in paths:
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            header = None
            for row in rows:
                if any(v is not None for v in row):
                    header = [str(v).strip() if v is not None else "" for v in row]
                    break
            if not header:
                continue
            normalized = {_norm(h): i for i, h in enumerate(header) if h}
            indexes = {}
            for field, aliases in ALIASES.items():
                requested = mapping.get(field)
                if requested and _norm(requested) in normalized:
                    indexes[field] = normalized[_norm(requested)]
                    continue
                for alias in aliases:
                    if _norm(alias) in normalized:
                        indexes[field] = normalized[_norm(alias)]
                        break
            required = {"investor_id", "observed_on"}
            if not required.issubset(indexes):
                continue
            for row in rows:
                if len(row) <= max(indexes.values()):
                    continue
                investor = str(row[indexes["investor_id"]] or "").strip()
                raw_date = row[indexes["observed_on"]]
                if not investor or raw_date is None:
                    continue
                if isinstance(raw_date, datetime):
                    observed = raw_date.date()
                elif isinstance(raw_date, date):
                    observed = raw_date
                else:
                    # Do not silently guess Jalali/Gregorian formats.
                    continue
                instrument = str(row[indexes["instrument_id"]]).strip() if "instrument_id" in indexes else path.stem
                confidence = str(row[indexes["confidence"]]).strip().lower() if "confidence" in indexes else "high"
                yield {"investor_id": investor, "instrument_id": instrument, "observed_on": observed,
                       "confidence": confidence if confidence in {"high", "medium"} else "medium",
                       "source": path.name}
        wb.close()

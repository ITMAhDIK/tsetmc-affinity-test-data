from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterator
import unicodedata

from openpyxl import load_workbook

ALIASES = {
    "investor_id": {"investor_id", "shareholder_id", "holder_id", "شناسه سهامدار", "کد سهامدار", "کد ملی", "شناسه"},
    "instrument_id": {"instrument_id", "ins_code", "instrument", "symbol", "کد نماد", "شناسه نماد", "کد"},
    "observed_on": {"date_gregorian", "gregorian_date", "date", "trade_date", "snapshot_date", "تاریخ", "تاريخ", "تاریخ گزارش"},
    "confidence": {"confidence", "اطمینان"},
    "id_scheme": {"id_scheme", "identity_scheme", "نوع شناسه"},
    "shares": {"shares", "share_count", "تعداد سهام"},
    "market_value": {"market_value", "ارزش بازار"},
}


def normalize_header(value: object) -> str:
    return " ".join(str(value or "").strip().lower().replace("\u200c", " ").split())


@dataclass(frozen=True)
class WorkbookAudit:
    path: str
    sheet: str
    header_row: int
    headers: tuple[str, ...]
    detected: dict[str, str]
    data_rows: int
    error: str | None = None


def detect_columns(headers: tuple[str, ...] | list[str]) -> dict[str, str]:
    normalized = {normalize_header(h): h for h in headers if h}
    detected = {}
    preferred = {
        "observed_on": ("date_gregorian", "gregorian_date", "date", "trade_date", "snapshot_date", "تاریخ", "تاريخ", "تاریخ گزارش"),
        "instrument_id": ("ins_code", "symbol", "instrument_id", "instrument", "کد نماد", "شناسه نماد", "کد"),
        "investor_id": ("shareholder_id", "investor_id", "holder_id", "شناسه سهامدار", "کد سهامدار", "کد ملی", "شناسه"),
        "id_scheme": ("id_scheme", "identity_scheme", "نوع شناسه"),
    }
    for field, aliases in ALIASES.items():
        ordered = preferred.get(field, tuple(sorted(aliases)))
        for alias in ordered:
            if normalize_header(alias) in normalized:
                detected[field] = normalized[normalize_header(alias)]
                break
    return detected


def inspect_workbook(path: Path) -> list[WorkbookAudit]:
    audits: list[WorkbookAudit] = []
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            header_row = 0
            headers: tuple[str, ...] = ()
            best_score = 0
            for idx, row in enumerate(ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 30), values_only=True), 1):
                values = tuple(str(v).strip() if v is not None else "" for v in row)
                score = len(detect_columns(values))
                if score > best_score:
                    header_row, headers, best_score = idx, values, score
                if score >= 2:
                    break
            if not header_row:
                for idx, row in enumerate(ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 30), values_only=True), 1):
                    values = tuple(str(v).strip() if v is not None else "" for v in row)
                    if sum(bool(v) for v in values) >= 2:
                        header_row, headers = idx, values
                        break
            detected = detect_columns(headers)
            audits.append(WorkbookAudit(str(path), ws.title, header_row, headers, detected,
                                        max(0, (ws.max_row or 0) - header_row)))
        wb.close()
    except Exception as exc:
        audits.append(WorkbookAudit(str(path), "", 0, (), {}, 0, f"{type(exc).__name__}: {exc}"))
    return audits


def parse_observed_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        # The source contains Jalali dates as well as Gregorian companions.
        # Only parse unambiguous Gregorian ISO-like dates; never reinterpret 13xx/14xx.
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.year >= 1600:
                return parsed.date()
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(raw, fmt)
                if parsed.year >= 1600:
                    return parsed.date()
            except ValueError:
                continue
    return None


def iter_observations(
    paths: list[Path],
    *,
    column_map: dict[str, str] | None = None,
    allowed_id_schemes: set[str] | None = None,
) -> Iterator[dict]:
    """Read verified positive holdings; default to the cross-instrument share_id namespace.

    ondate_share_id is deliberately excluded by default: workbook metadata
    marks it unlinked_record_id, so equality across instruments is not evidence
    of a common investor. Pass an explicit allow-list only after independent
    validation of another ID namespace.
    """
    mapping = column_map or {}
    allowed = {"share_id"} if allowed_id_schemes is None else {x.strip() for x in allowed_id_schemes}
    for path in paths:
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            header = None
            for row in rows:
                if any(v is not None for v in row):
                    header = [str(v).strip() if v is not None else "" for v in row]
                    break
            if not header or ws.title != "holdings_history":
                continue
            detected = detect_columns(header)
            indexes = {field: header.index(column) for field, column in detected.items()}
            for field, requested in mapping.items():
                if requested in header:
                    indexes[field] = header.index(requested)
            required = {"investor_id", "observed_on"}
            if not required.issubset(indexes):
                continue
            status_index = next((i for i, h in enumerate(header) if normalize_header(h) == "data_availability_status"), None)
            shares_index = next((i for i, h in enumerate(header) if normalize_header(h) == "shares"), None)
            identity_index = next((i for i, h in enumerate(header) if normalize_header(h) == "identity_status"), None)
            for row in rows:
                if len(row) <= max(indexes.values()):
                    continue
                investor = str(row[indexes["investor_id"]] or "").strip()
                raw_date = row[indexes["observed_on"]]
                if not investor or raw_date is None:
                    continue
                observed = parse_observed_date(raw_date)
                if observed is None:
                    continue
                instrument = str(row[indexes["instrument_id"]]).strip() if "instrument_id" in indexes else path.stem
                confidence = str(row[indexes["confidence"]]).strip().lower() if "confidence" in indexes else "high"
                scheme = str(row[indexes["id_scheme"]]).strip() if "id_scheme" in indexes else "unknown"
                if allowed and scheme not in allowed:
                    continue
                # Rows marked not disclosed are absence records, not positive holdings.
                if status_index is not None:
                    availability = str(row[status_index] or "").strip().lower()
                    if availability != "observed":
                        continue
                if shares_index is not None:
                    raw_shares = row[shares_index] if shares_index < len(row) else None
                    try:
                        if raw_shares is None or float(str(raw_shares).replace(",", "").strip()) <= 0:
                            continue
                    except ValueError:
                        continue
                identity_status = str(row[identity_index] or "").strip().lower() if identity_index is not None and identity_index < len(row) else ""
                if identity_status == "ambiguous_not_linked":
                    continue
                if "confidence" not in indexes and identity_status == "unlinked_record_id":
                    confidence = "medium"
                yield {"investor_id": investor, "instrument_id": instrument, "observed_on": observed,
                       "confidence": confidence if confidence in {"high", "medium"} else "medium",
                       "id_scheme": scheme or "unknown", "identity_status": identity_status, "source": path.name}
        wb.close()



def load_observations(paths: list[Path], *, allowed_id_schemes: set[str] | None = None):
    """Materialize normalized workbook rows as core Observation instances."""
    from .core import Observation

    return [Observation(**row) for row in iter_observations(paths, allowed_id_schemes=allowed_id_schemes)]



def normalize_legal_name(value: object) -> str:
    """Conservative Persian/Arabic normalization for exact legal-name candidates."""
    raw = unicodedata.normalize("NFKC", str(value or "")).replace("\u200c", " ").replace("\u200f", " ").strip()
    raw = raw.translate(str.maketrans({
        "ك": "ک", "ي": "ی", "ى": "ی", "أ": "ا", "إ": "ا", "آ": "ا",
        "ة": "ه", "ؤ": "و", "ئ": "ی", "ـ": "",
    }))
    chars = []
    for char in raw:
        if unicodedata.category(char).startswith("M"):
            continue
        category = unicodedata.category(char)
        chars.append(" " if category.startswith(("P", "S", "Z")) else char)
    normalized = " ".join("".join(chars).casefold().split())
    placeholders = {"شخص حقیقی", "شخص حقوقی", "نامشخص", "ناشناس", "unknown", "null", "-"}
    return "" if normalized in placeholders else normalized


def iter_legal_name_observations(paths: list[Path]) -> Iterator[dict]:
    """Generate unverified exact legal-name co-holding candidates, separate from ID links."""
    from .core import Observation

    for path in paths:
        wb = load_workbook(path, read_only=True, data_only=True)
        for ws in wb.worksheets:
            if ws.title != "holdings_history":
                continue
            rows = ws.iter_rows(values_only=True)
            header = None
            for row in rows:
                if any(v is not None for v in row):
                    header = [str(v).strip() if v is not None else "" for v in row]
                    break
            if not header:
                continue
            indexes = {normalize_header(h): i for i, h in enumerate(header) if h}
            required = {"symbol", "shareholder_name", "shareholder_type"}
            if not required.issubset(indexes):
                continue
            date_index = indexes.get("date_gregorian", indexes.get("date"))
            if date_index is None:
                continue
            shares_index = indexes.get("shares")
            availability_index = indexes.get("data_availability_status")
            for row in rows:
                if len(row) <= max(indexes.values()):
                    continue
                if availability_index is not None:
                    availability = str(row[availability_index] or "").strip().lower()
                    if availability != "observed":
                        continue
                if shares_index is not None:
                    raw_shares = row[shares_index] if shares_index < len(row) else None
                    try:
                        if raw_shares is None or float(str(raw_shares).replace(",", "").strip()) <= 0:
                            continue
                    except ValueError:
                        continue
                holder_type = str(row[indexes["shareholder_type"]] or "").strip().lower()
                if holder_type != "legal":
                    continue
                name = normalize_legal_name(row[indexes["shareholder_name"]])
                if len(name) < 5:
                    continue
                observed = parse_observed_date(row[date_index] if date_index < len(row) else None)
                if observed is None:
                    continue
                symbol = str(row[indexes["symbol"]] or "").strip()
                if not symbol:
                    continue
                yield {
                    "investor_id": name,
                    "instrument_id": symbol,
                    "observed_on": observed,
                    "confidence": "medium",
                    "source": path.name,
                    "id_scheme": "legal_name_exact",
                    "identity_status": "exact_name_candidate",
                }
        wb.close()


def load_legal_name_observations(paths: list[Path]):
    """Materialize exact legal-name candidates as typed observations."""
    from .core import Observation

    return [Observation(**row) for row in iter_legal_name_observations(paths)]

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

from .ingest import detect_columns, normalize_header


def _header_for_sheet(ws):
    best = None
    best_score = -1
    for idx, row in enumerate(ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 30), values_only=True), 1):
        values = tuple(str(v).strip() if v is not None else "" for v in row)
        score = len(detect_columns(values))
        if score > best_score and any(values):
            best, best_score = (idx, values), score
        if score >= 2:
            return idx, values
    return best if best else (0, ())


def audit(root: Path) -> dict:
    files = sorted(p for p in root.glob("*.xlsx") if not p.name.startswith("~$"))
    worksheet_profiles = []
    sheet_counts = Counter()
    sheet_rows = Counter()
    holdings = {
        "rows": 0, "rows_missing_investor_id": 0, "rows_missing_date": 0,
        "rows_missing_id_scheme": 0, "rows_missing_shares": 0,
        "rows_missing_market_value": 0, "rows_missing_ownership_percent_reported": 0,
        "rows_missing_ownership_percent_calculated": 0, "rows_missing_date_gregorian": 0,
        "rows_nonpositive_shares": 0, "rows_unparseable_shares": 0,
        "distinct_investor_keys": 0, "distinct_instruments": 0,
        "duplicate_natural_key_rows": 0,
        "id_scheme_counts": {}, "identity_status_counts": {},
        "entry_status_counts": {}, "data_availability_status_counts": {},
        "valuation_status_counts": {}, "shareholder_type_counts": {},
        "change_type_counts": {}, "identity_status_by_id_scheme": {},
        "raw_id_scheme_counts": {}, "identity_verification_status_counts": {},
        "reconciliation_category_counts": {}, "reconciliation_severity_counts": {},
        "metadata_sample": [], "date_examples": [], "date_gregorian_examples": [],
    }
    investor_keys = set()
    instruments = set()
    natural_keys = set()
    id_schemes = Counter()
    identity_statuses = Counter()
    entry_statuses = Counter()
    availability_statuses = Counter()
    valuation_statuses = Counter()
    shareholder_types = Counter()
    change_types = Counter()
    identity_by_scheme = Counter()
    raw_id_schemes = Counter()
    identity_verification = Counter()
    reconciliation_categories = Counter()
    reconciliation_severities = Counter()
    metadata_sample = []
    errors = []

    for path in files:
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
            for ws in wb.worksheets:
                header_row, headers = _header_for_sheet(ws)
                detected = detect_columns(headers)
                indexes = {field: next(i for i, h in enumerate(headers) if normalize_header(h) == normalize_header(col))
                           for field, col in detected.items()}
                profile = {
                    "file": path.name, "sheet": ws.title, "header_row": header_row,
                    "headers": list(headers), "detected": detected,
                    "data_rows": 0, "nonempty_rows": 0,
                }
                sheet_counts[ws.title] += 1
                if header_row:
                    for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
                        if not any(v is not None and str(v).strip() != "" for v in row):
                            continue
                        profile["nonempty_rows"] += 1
                        if ws.title == "metadata" and path.name != "instrument_classification.xlsx" and len(metadata_sample) < 150:
                            if len(row) >= 2 and row[0] is not None:
                                metadata_sample.append({"file": path.name, "key": str(row[0]), "value": str(row[1]) if row[1] is not None else ""})
                        if ws.title == "shareholders":
                            i_status = next((i for i, h in enumerate(headers) if normalize_header(h) == "identity_verification_status"), None)
                            if i_status is not None and i_status < len(row):
                                value = row[i_status]
                                identity_verification[str(value).strip() if value is not None and str(value).strip() else "MISSING"] += 1
                        if ws.title == "reconciliation":
                            for field, counter in (("category", reconciliation_categories), ("severity", reconciliation_severities)):
                                i_field = next((i for i, h in enumerate(headers) if normalize_header(h) == field), None)
                                if i_field is not None and i_field < len(row):
                                    value = row[i_field]
                                    counter[str(value).strip() if value is not None and str(value).strip() else "MISSING"] += 1
                        if ws.title == "holdings_history":
                            holdings["rows"] += 1
                            def val(field):
                                i = indexes.get(field)
                                return row[i] if i is not None and i < len(row) else None
                            investor = str(val("investor_id") or "").strip()
                            observed = val("observed_on")
                            scheme = str(val("id_scheme") or "").strip()
                            symbol = str(val("instrument_id") or "").strip() or path.stem
                            shares = val("shares")
                            def direct(field):
                                i = next((i for i, h in enumerate(headers) if normalize_header(h) == field), None)
                                return row[i] if i is not None and i < len(row) else None
                            if not investor:
                                holdings["rows_missing_investor_id"] += 1
                            else:
                                investor_keys.add((scheme or "MISSING", investor))
                            if observed is None or str(observed).strip() == "":
                                holdings["rows_missing_date"] += 1
                            elif len(holdings["date_examples"]) < 20:
                                holdings["date_examples"].append(str(observed))
                            gregorian_date = direct("date_gregorian")
                            if gregorian_date is None or str(gregorian_date).strip() == "":
                                holdings["rows_missing_date_gregorian"] += 1
                            elif len(holdings["date_gregorian_examples"]) < 20:
                                holdings["date_gregorian_examples"].append(str(gregorian_date))
                            if not scheme:
                                holdings["rows_missing_id_scheme"] += 1
                            else:
                                id_schemes[scheme] += 1
                            identity_status = str(direct("identity_status") or "MISSING").strip()
                            identity_by_scheme[(scheme or "MISSING", identity_status)] += 1
                            raw_scheme = str(direct("raw_id_scheme") or "MISSING").strip()
                            raw_id_schemes[raw_scheme] += 1
                            if shares is None or str(shares).strip() == "":
                                holdings["rows_missing_shares"] += 1
                            else:
                                try:
                                    numeric_shares = float(str(shares).replace(",", "").strip())
                                    if numeric_shares <= 0:
                                        holdings["rows_nonpositive_shares"] += 1
                                except ValueError:
                                    holdings["rows_unparseable_shares"] += 1
                            if direct("market_value") is None or str(direct("market_value")).strip() == "":
                                holdings["rows_missing_market_value"] += 1
                            if direct("ownership_percent_reported") is None or str(direct("ownership_percent_reported")).strip() == "":
                                holdings["rows_missing_ownership_percent_reported"] += 1
                            if direct("ownership_percent_calculated") is None or str(direct("ownership_percent_calculated")).strip() == "":
                                holdings["rows_missing_ownership_percent_calculated"] += 1
                            for field, counter in (
                                ("identity_status", identity_statuses),
                                ("entry_status", entry_statuses),
                                ("data_availability_status", availability_statuses),
                                ("valuation_status", valuation_statuses),
                                ("shareholder_type", shareholder_types),
                                ("change_type", change_types),
                            ):
                                value = direct(field)
                                counter[str(value).strip() if value is not None and str(value).strip() else "MISSING"] += 1
                            if symbol:
                                instruments.add(symbol)
                            if investor and observed is not None:
                                key = (symbol, str(observed), scheme, investor)
                                if key in natural_keys:
                                    holdings["duplicate_natural_key_rows"] += 1
                                else:
                                    natural_keys.add(key)
                        profile["data_rows"] += 1
                worksheet_profiles.append(profile)
                sheet_rows[ws.title] += profile["nonempty_rows"]
            wb.close()
        except Exception as exc:
            errors.append({"file": path.name, "error": f"{type(exc).__name__}: {exc}"})

    holdings["distinct_investor_keys"] = len(investor_keys)
    holdings["distinct_instruments"] = len(instruments)
    holdings["id_scheme_counts"] = dict(id_schemes)
    holdings["identity_status_counts"] = dict(identity_statuses)
    holdings["entry_status_counts"] = dict(entry_statuses)
    holdings["data_availability_status_counts"] = dict(availability_statuses)
    holdings["valuation_status_counts"] = dict(valuation_statuses)
    holdings["shareholder_type_counts"] = dict(shareholder_types)
    holdings["change_type_counts"] = dict(change_types)
    holdings["identity_status_by_id_scheme"] = {f"{scheme}|{status}": count for (scheme, status), count in identity_by_scheme.items()}
    holdings["raw_id_scheme_counts"] = dict(raw_id_schemes)
    holdings["identity_verification_status_counts"] = dict(identity_verification)
    holdings["reconciliation_category_counts"] = dict(reconciliation_categories)
    holdings["reconciliation_severity_counts"] = dict(reconciliation_severities)
    holdings["metadata_sample"] = metadata_sample
    return {
        "root": str(root),
        "xlsx_count": len(files),
        "instrument_workbook_count": sum(1 for p in files if p.name != "instrument_classification.xlsx"),
        "worksheet_count": len(worksheet_profiles),
        "total_bytes": sum(p.stat().st_size for p in files),
        "workbooks_with_errors": errors,
        "sheet_summary": [
            {"sheet": name, "workbook_count": sheet_counts[name], "nonempty_data_rows": sheet_rows[name]}
            for name in sorted(sheet_counts)
        ],
        "holdings_history_profile": holdings,
        "worksheets": worksheet_profiles,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit TSETMC affinity workbooks without modifying source files.")
    parser.add_argument("directory", nargs="?", default=".")
    parser.add_argument("--output", default="output/dataset_audit.json")
    args = parser.parse_args()
    report = audit(Path(args.directory))
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("xlsx_count", "instrument_workbook_count", "worksheet_count", "total_bytes", "sheet_summary", "holdings_history_profile", "workbooks_with_errors")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import json
from collections import Counter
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
        "distinct_investor_keys": 0, "distinct_investors_by_id_scheme": {}, "distinct_instruments": 0,
        "duplicate_natural_key_rows": 0, "id_scheme_counts": {},
        "identity_status_counts": {}, "identity_status_by_id_scheme": {},
        "raw_id_scheme_counts": {}, "entry_status_counts": {},
        "data_availability_status_counts": {}, "valuation_status_counts": {},
        "shareholder_type_counts": {}, "change_type_counts": {},
        "date_examples": [], "date_gregorian_examples": [],
        "identity_verification_status_counts": {},
        "reconciliation_category_counts": {}, "reconciliation_severity_counts": {},
        "metadata_sample": [],
    }
    investor_keys, instruments, natural_keys = set(), set(), set()
    counters = {
        "id_scheme": Counter(), "identity_status": Counter(),
        "identity_status_by_scheme": Counter(), "raw_id_scheme": Counter(),
        "entry_status": Counter(), "availability": Counter(), "valuation": Counter(),
        "shareholder_type": Counter(), "change_type": Counter(),
        "identity_verification": Counter(), "reconciliation_category": Counter(),
        "reconciliation_severity": Counter(),
    }
    errors = []

    for path in files:
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
            for ws in wb.worksheets:
                header_row, headers = _header_for_sheet(ws)
                detected = detect_columns(headers)
                header_indexes = {normalize_header(h): i for i, h in enumerate(headers) if h}
                indexes = {field: header_indexes.get(normalize_header(column)) for field, column in detected.items()}

                def val(row, field):
                    i = header_indexes.get(field)
                    return row[i] if i is not None and i < len(row) else None

                profile = {
                    "file": path.name, "sheet": ws.title, "header_row": header_row,
                    "headers": list(headers), "detected": detected,
                    "data_rows": 0, "nonempty_rows": 0,
                }
                sheet_counts[ws.title] += 1
                if header_row:
                    for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
                        if not any(v is not None and v != "" for v in row):
                            continue
                        profile["nonempty_rows"] += 1
                        if ws.title == "holdings_history":
                            holdings["rows"] += 1
                            investor = str(val(row, "shareholder_id") or "").strip()
                            observed = val(row, "date_gregorian") or val(row, "date")
                            scheme = str(val(row, "id_scheme") or "").strip()
                            symbol = str(val(row, "symbol") or "").strip() or path.stem
                            shares = val(row, "shares")
                            if not investor:
                                holdings["rows_missing_investor_id"] += 1
                            else:
                                investor_keys.add((scheme or "MISSING", investor))
                            if observed is None or str(observed).strip() == "":
                                holdings["rows_missing_date"] += 1
                            elif len(holdings["date_examples"]) < 20:
                                holdings["date_examples"].append(str(val(row, "date")))
                            gregorian_date = val(row, "date_gregorian")
                            if gregorian_date is None or str(gregorian_date).strip() == "":
                                holdings["rows_missing_date_gregorian"] += 1
                            elif len(holdings["date_gregorian_examples"]) < 20:
                                holdings["date_gregorian_examples"].append(str(gregorian_date))
                            if not scheme:
                                holdings["rows_missing_id_scheme"] += 1
                            else:
                                counters["id_scheme"][scheme] += 1
                            identity_status = str(val(row, "identity_status") or "MISSING").strip()
                            counters["identity_status"][identity_status] += 1
                            counters["identity_status_by_scheme"][(scheme or "MISSING", identity_status)] += 1
                            counters["raw_id_scheme"][str(val(row, "raw_id_scheme") or "MISSING").strip()] += 1
                            counters["entry_status"][str(val(row, "entry_status") or "MISSING").strip()] += 1
                            counters["availability"][str(val(row, "data_availability_status") or "MISSING").strip()] += 1
                            counters["valuation"][str(val(row, "valuation_status") or "MISSING").strip()] += 1
                            counters["shareholder_type"][str(val(row, "shareholder_type") or "MISSING").strip()] += 1
                            counters["change_type"][str(val(row, "change_type") or "MISSING").strip()] += 1
                            if shares is None or str(shares).strip() == "":
                                holdings["rows_missing_shares"] += 1
                            else:
                                try:
                                    numeric_shares = float(str(shares).replace(",", "").strip())
                                    if numeric_shares <= 0:
                                        holdings["rows_nonpositive_shares"] += 1
                                except ValueError:
                                    holdings["rows_unparseable_shares"] += 1
                            for field in ("market_value", "ownership_percent_reported", "ownership_percent_calculated"):
                                if val(row, field) is None or str(val(row, field)).strip() == "":
                                    holdings[f"rows_missing_{field}"] += 1
                            if symbol:
                                instruments.add(symbol)
                            if investor and observed is not None:
                                key = (symbol, str(observed), scheme, investor)
                                if key in natural_keys:
                                    holdings["duplicate_natural_key_rows"] += 1
                                else:
                                    natural_keys.add(key)
                        elif ws.title == "shareholders":
                            value = val(row, "identity_verification_status")
                            counters["identity_verification"][str(value).strip() if value is not None else "MISSING"] += 1
                        elif ws.title == "reconciliation":
                            for field, counter_name in (("category", "reconciliation_category"), ("severity", "reconciliation_severity")):
                                value = val(row, field)
                                counters[counter_name][str(value).strip() if value is not None else "MISSING"] += 1
                        elif ws.title == "metadata" and path.name != "instrument_classification.xlsx" and len(holdings["metadata_sample"]) < 150:
                            if len(row) >= 2 and row[0] is not None:
                                holdings["metadata_sample"].append({
                                    "file": path.name, "key": str(row[0]),
                                    "value": str(row[1]) if row[1] is not None else "",
                                })
                        profile["data_rows"] += 1
                worksheet_profiles.append(profile)
                sheet_rows[ws.title] += profile["nonempty_rows"]
            wb.close()
        except Exception as exc:
            errors.append({"file": path.name, "error": f"{type(exc).__name__}: {exc}"})

    holdings["distinct_investor_keys"] = len(investor_keys)
    distinct_by_scheme = Counter(scheme for scheme, investor in investor_keys)
    holdings["distinct_investors_by_id_scheme"] = dict(distinct_by_scheme)
    holdings["distinct_instruments"] = len(instruments)
    for field, counter in counters.items():
        if field == "identity_status_by_scheme":
            holdings[field] = {f"{scheme}|{status}": count for (scheme, status), count in counter.items()}
        else:
            output_field = {
                "availability": "data_availability_status_counts",
                "valuation": "valuation_status_counts",
                "shareholder_type": "shareholder_type_counts",
                "change_type": "change_type_counts",
                "identity_verification": "identity_verification_status_counts",
                "reconciliation_category": "reconciliation_category_counts",
                "reconciliation_severity": "reconciliation_severity_counts",
            }.get(field, f"{field}_counts")
            holdings[output_field] = dict(counter)

    return {
        "root": str(root), "xlsx_count": len(files),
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

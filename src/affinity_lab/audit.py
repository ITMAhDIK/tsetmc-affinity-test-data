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
        "distinct_investor_keys": 0, "distinct_instruments": 0,
        "duplicate_natural_key_rows": 0,
        "id_scheme_counts": {}, "date_examples": [],
    }
    investor_keys = set()
    instruments = set()
    natural_keys = set()
    id_schemes = Counter()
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
                            if not investor:
                                holdings["rows_missing_investor_id"] += 1
                            else:
                                investor_keys.add((scheme or "MISSING", investor))
                            if observed is None or str(observed).strip() == "":
                                holdings["rows_missing_date"] += 1
                            elif len(holdings["date_examples"]) < 20:
                                holdings["date_examples"].append(str(observed))
                            if not scheme:
                                holdings["rows_missing_id_scheme"] += 1
                            else:
                                id_schemes[scheme] += 1
                            if shares is None or str(shares).strip() == "":
                                holdings["rows_missing_shares"] += 1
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

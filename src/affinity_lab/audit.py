from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .ingest import inspect_workbook


def audit(root: Path) -> dict:
    files = sorted(p for p in root.glob("*.xlsx") if not p.name.startswith("~$"))
    results = [item for path in files for item in inspect_workbook(path)]
    signatures = Counter(tuple(sorted(x.detected)) for x in results)
    return {
        "root": str(root),
        "xlsx_count": len(files),
        "worksheet_count": len(results),
        "total_bytes": sum(p.stat().st_size for p in files),
        "workbooks_with_errors": [x.path for x in results if x.error],
        "header_signatures": [{"detected_fields": list(k), "worksheet_count": v} for k, v in signatures.items()],
        "worksheets": [
            {"file": x.path, "sheet": x.sheet, "header_row": x.header_row, "headers": list(x.headers),
             "detected": x.detected, "data_rows": x.data_rows, "error": x.error}
            for x in results
        ],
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
    print(json.dumps({k: report[k] for k in ("xlsx_count", "worksheet_count", "total_bytes", "header_signatures", "workbooks_with_errors")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

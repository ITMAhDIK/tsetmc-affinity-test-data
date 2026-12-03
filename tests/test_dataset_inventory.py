from pathlib import Path


def test_public_repository_contains_the_investor_history_workbook_collection():
    root = Path(__file__).resolve().parents[1]
    workbooks = [p for p in root.glob("*.xlsx") if not p.name.startswith("~$")]
    assert len(workbooks) >= 140, f"Expected the 147-file research collection; found {len(workbooks)} xlsx files"
    assert (root / "instrument_classification.xlsx").is_file()
    assert all(p.stat().st_size > 10_000 for p in workbooks)

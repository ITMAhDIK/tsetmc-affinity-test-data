# TSETMC Investor Affinity Test Lab

A reproducible validation harness for the 147 instrument-history workbooks in this repository. It keeps source workbooks immutable and separates **co-holding evidence** from claims about trading coordination.

## Important interpretation boundary

A shared investor appearing in two instrument workbooks is evidence of overlapping ownership/co-holding, not proof of coordinated trading, common beneficial ownership, or causality. Do not label an investor pair as coordinated without transaction-level evidence and independent validation.

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
python -m pip install -e ".[test]"
pytest -q
```

## Audit the real workbook collection

```bash
affinity-audit . --output output/dataset_audit.json
```

The audit records workbook count, worksheet count, detected header signatures, row counts, corrupt files, and exact header names. It does not modify any source workbook. The GitHub Actions workflow runs this audit and publishes the JSON report as an artifact.

## Current research baseline

- Canonical undirected instrument pairs.
- Deduplication of mirrored A-B / B-A evidence.
- Inclusive temporal windows (0, 1, 3, 5 days).
- Unique investor witnesses; duplicate source rows do not inflate evidence.
- High/medium confidence sensitivity.
- Leave-one-largest-witness-out robustness.
- Raw score retained separately from the bounded 0–100 display transform.

The current implementation deliberately does not infer buy/sell direction from ownership snapshots. A direction-aware model requires validated transaction/event fields in the source data. The dataset audit is the first gate for deciding whether those fields exist and how they are encoded.

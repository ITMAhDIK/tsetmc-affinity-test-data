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

The current implementation deliberately does not infer buy/sell direction from ownership snapshots. A direction-aware model requires validated transaction/event fields in the source data.

### Identity and observation safeguards

- Only `holdings_history` is ingested; `reconciliation`, `shareholders`, and other worksheets are not treated as holdings.
- Only rows with `data_availability_status=observed` and positive `shares` are eligible. A missing/not-disclosed row is absence of evidence, never a zero holding or a sale.
- Gregorian `date_gregorian` is preferred. Ambiguous Jalali strings are never parsed as Gregorian.
- The default network uses only `share_id`. The workbook metadata explicitly describes `ondate_share_id` as `unlinked_record_id` evidence; it is excluded from cross-instrument identity matching unless separately validated.
- Identity is keyed by `(id_scheme, shareholder_id)`; ambiguous identities are excluded, and unlinked identities are down-weighted.
- Each independent identity contributes at most one raw-score vote per instrument pair. Repeated overlapping snapshots are retained as a separate persistence measure, not counted as additional investors.
- Dataset scope is only the major holders published by TSETMC, not the complete shareholder register. The disclosure threshold is not confirmed, so absence from a published list is not proof of zero ownership.

A direction-aware model requires validated transaction/event fields in the source data. The dataset audit is the first gate for deciding whether those fields exist and how they are encoded.


## Run the real-data network analysis

```bash
affinity-analyze . --output output/network_analysis.json --windows 0 1 3 5 --top 100
```

The analysis compares exact-date and 1/3/5-day observation windows. It uses only verified cross-instrument `share_id` identities and reports one independent-holder vote per instrument pair, with repeated overlap days shown separately as persistence. Before candidate generation, instrument variants are collapsed into issuer-like families using symbol roots, matching ISINs, or exact full instrument titles. This prevents a base symbol and its numbered variants from appearing as a cross-company relationship. Exact legal-name candidates are restricted to same-day matches because names are weaker evidence than verified shareholder IDs. The 0–100 score is an empirical display normalization, not a probability or proof of coordination.

### Legal-name candidate validation

The analysis now adds a conservative validation layer for exact legal-name candidates. It measures each name's frequency across issuer-like instrument families and down-weights names that occur broadly; groups candidate names that share distinctive non-generic tokens so likely related entities are not counted as independent witnesses; and separately counts persistence at a 30-observation-day threshold. Candidate tiers are review priorities (`strong_screening_candidate`, `review_candidate`, `weak_or_dependent_evidence`), not probabilities or verified relationships. The output includes `legal_name_candidate_validation`, with per-name frequency weights, witness-group counts, persistent independent groups, hub flags, and the full candidate list. The grouping is deliberately conservative and heuristic: a shared token can indicate a common organizational family but does not establish legal identity. No p-values are claimed because there is no independently labeled ground-truth set for calibrating a statistical null model.

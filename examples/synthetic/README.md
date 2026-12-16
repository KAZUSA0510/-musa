# Synthetic minimal example

This is a **synthetic interface example**, not an official test case, formal
result, or scientific dataset. The declared `-999` meaning is specific to this
example's synthetic dictionary.

Run from the Skill root:

```bash
python3 scripts/clean_table.py \
  --input examples/synthetic/input.csv \
  --rules examples/synthetic/rules.json \
  --output-dir /tmp/scientific-cleaning-example \
  --case-id synthetic-example \
  --source-id synthetic-interface-example
```

Illustrative output fragment (synthetic example):

```json
{
  "case_id": "synthetic-example",
  "status": "success_with_flags",
  "statistical_imputation_performed": false,
  "selected_counts": {
    "input_rows": 4,
    "cleaned_rows": 4,
    "missing_cells": 1,
    "duplicate_groups": 1,
    "duplicate_excluded_rows": 0
  }
}
```

The actual command emits full counts, two tables, cell-level audit events, the
resolved rules, raw snapshot, hashes, and reconciliation checks. The true zero
for `A02` remains numeric zero; `A03` becomes null with `not_detected`; the two
`A01` rows are flagged as a duplicate group but are not removed.

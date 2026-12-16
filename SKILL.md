---
name: scientific-data-cleaning
description: >-
  Rule-driven, auditable cleaning of scientific aggregate tables with injected
  storage or encoding faults. Use for data dictionaries, explicit cleaning
  workorders, missing or censored values, unit/QC rules, duplicates, reversible
  format conversion, data-quality reports, and reproducible case outputs. It
  preserves published aggregate semantics and never imputes missing source values.
---

# Scientific data cleaning with cell-level evidence

Apply this workflow to the actual case files. The data dictionary, per-metric
unit/QC rules, explicit workorder, and original source are evidence; filenames,
topic labels, and expected scientific patterns are not substitutes for reading
them. The helper is `/skills/weekly-skill/scripts/clean_table.py`; its complete
configuration reference is `/skills/weekly-skill/README.md`. Do not assume that
a `quality-gold.md` or other answer key exists, and do not use hidden fault
provenance as a substitute for the supplied evidence.

## 1. Establish the contract and preserve inputs

1. Work only under `/app/work`; write final results and editable artifacts under
   `/app/output`. Never modify `/input` or the installed Skill.
2. Read `/input/case.json` and `/input/task.md` before processing data. Extract
   the exact `case_id`, every field in the original `output_contract`, requested
   analyses, allowed statuses, and artifact conventions. Do not replace the
   contract with a generic schema.
3. Locate and read `environment/resources.yaml` (check `/app`, `/input`, and
   `/environment`) to learn which parsers, renderers, and scientific tools are
   actually available. Do not claim a tool or software state that was not
   observed.
4. List the real input files recursively. Inspect file signatures, sizes,
   encodings, schemas, and relevant PDF pages rather than inferring content from
   labels. Record failures separately from genuine source omissions.
5. Copy each source table used for cleaning into an output evidence area without
   altering its bytes. Record relative source path, byte size, and SHA-256 in an
   input manifest. The helper creates a raw snapshot and manifest for its primary
   input; add equivalent records for dictionaries, workorders, PDFs, and other
   tables used as evidence.
6. After understanding the contract, save an honest partial `/app/output/result.json`
   early. Include `case_id` and every contract field, using the contract's
   permitted partial representation and an explicit status/limits statement.
   Improve it incrementally; never fill unfinished scientific fields with invented
   values.

## 2. Build a source-to-rule map before changing values

Read the data dictionary, unit/QC rules, and workorder together. Create a rule
table in `/app/work` with one row per source field or explicit cell exception:

- raw column and target column;
- aggregate meaning (for example mean, SD, SE, CI bound, count, percentage), not
  a fabricated observation-level meaning;
- data type and storage representation;
- raw unit, target unit, exact conversion factor/offset, and conversion evidence;
- each missing or qualitative token and its meaning;
- valid range in the **target unit**, inclusivity, and authorized action;
- duplicate key, conflict rule, retention rule, and evidence;
- workorder action, reason, and source locator (file/table/sheet/row/column or
  paper page/table).

Every modified or flagged cell must be traceable to this map. If dictionary,
workorder, and source disagree, do not silently select a convenient reading.
Apply an explicit precedence stated by the case; otherwise preserve the affected
raw value, stop only the affected transformation where practical, and record the
conflict, its scope, and the needed human decision.

### Missing, invalid, and censored values

- Use only declared per-field tokens. Blank, whitespace, `-999`, `NA`, `ND`, and
  similar strings have no universal meaning.
- Keep true numeric `0` distinct from not measured, not detected, below the limit
  of detection, and transcription omission. Never infer missingness from a zero.
- Do **not** use mean/median/mode interpolation, regression imputation, LOD/2,
  zero filling, forward filling, or any other numerical substitute for missing or
  invalid published source values.
- Preserve a censored qualifier and threshold in the audit. A cleaned numeric
  field may be null with a QC code, but the original `<`/`>` qualifier and its
  threshold must remain available.
- If the task requires a downstream statistic that cannot be computed without
  imputation, report the affected statistic as unavailable and identify the exact
  source cells. Do not manufacture a complete statistic.

### Anomalies and duplicates

- Apply physical/QC bounds per metric and unit. A distribution-based extreme is a
  diagnostic flag, not proof of a storage fault; do not delete or cap it without
  an explicit case rule.
- Deduplicate only on declared real keys after the authorized normalization.
  Identical values can be legitimate published groups, and similar identifiers
  can denote different cohorts, endpoints, or batches.
- Distinguish exact storage duplication, conflicting duplicate keys, and legitimate
  repeated source rows. Default to flagging. Retain or exclude a member only when
  the workorder specifies the rule; write every excluded row separately.
- A fuzzy match is a review candidate, not an automatic merge.

### Encoding, format, and units

- Decode strictly. Do not use `errors=ignore` or `errors=replace`. Select an
  encoding/delimiter by validating the expected dictionary headers and record the
  selected candidate.
- Repair mojibake only with a reversible, explicitly recorded mapping validated
  against known headers, units, or source text. Do not recursively apply generic
  “fix encoding” functions to scientific values.
- Preserve raw values and use decimal arithmetic for unit conversion. Do not use
  binary floats or round significant digits unless the case explicitly requires
  rounding. `µ`, `μ`, and `u` aliases require explicit mappings.
- Parse scientific notation, decimal/thousands separators, dates, and time zones
  only under declared rules. Keep dates/times semantically typed in structured
  outputs and retain their raw representation in the audit.

## 3. Execute reproducibly

For a delimited table supported by the helper, translate the resolved case rules
into `/app/work/rules.json`, following `examples/synthetic/rules.json`, then run:

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/clean_table.py \
  --input /app/work/path/to/actual-table.csv \
  --rules /app/work/rules.json \
  --output-dir /app/output \
  --case-id 'EXACT_CASE_ID' \
  --source-id 'ACTUAL_SOURCE_IDENTIFIER'
```

The input pathname above is illustrative: use the actual file, not a guessed
name. For multiple tables, use separate output subdirectories and reconcile all
of them in the final result. The helper never performs statistical imputation
and requires explicit missing-token and duplicate policies.

The helper intentionally does not infer semantics. For JSON, workbooks, SQLite,
PDF-only tables, cell-specific operations outside its configuration, or a case
output schema that it cannot represent, write a small case-specific program in
`/app/work` using the available documented tools. Use `Decimal` for exact numeric
conversion and emit the same audit concepts: raw value, cleaned value, action,
QC code, reason, rule/source locator, and source row. Save the executed code and
dependency/version information under `/app/output`.

The helper produces:

- `cleaned.csv` and `excluded_rows.csv`;
- `cell_audit.jsonl` with raw/cleaned values, actions, reasons, and evidence;
- `rules.resolved.json`, `raw_snapshot.*`, and `run_metadata.json`;
- the exact `executed_clean_table.py` and timestamped `run_log.jsonl`;
- `quality_report.json`, `quality_report.md`, and `reconciliation.json`;
- `cleaning_result.json` and `artifact_manifest.json`.

`cleaning_result.json` is a fragment, not the final case response. Map its
contents into the original `output_contract` instead of renaming contract fields.

## 4. Complete only the requested downstream work

Cleaning does not authorize statistical modeling. When the case requests
statistics, chart selection, code execution, or database queries:

- Use the cleaned aggregate at its stated level. Do not treat means, SDs, SEs,
  percentages, or CI bounds as independent raw observations, and do not convert
  between them without the required sample sizes and definitions.
- State the statistical assumptions actually used. If sample size, denominator,
  pairing, distribution, or variance definition is absent, mark the dependent
  result unavailable rather than inventing an assumption.
- Preserve numerator/denominator, units, aggregate type, inclusion status, and
  source rows with every computed result. Save the executed code or SQL and its
  actual output.
- Choose charts from the aggregate semantics and task: show categories/groups and
  units clearly; show CI/error bars only when their meaning is supplied. Do not
  fabricate uncertainty bands or use a chart to imply raw replication.
- Query SQLite/read-only databases with explicit schema inspection and bounded
  SELECT statements. Save the SQL, returned rows, and any failed query/error;
  never silently substitute an empty result for a failed query.
- If editable Office, slide, or diagram outputs are requested, also render real
  PDF/PNG previews with the provided tools and inspect them. Keep editable and
  rendered versions in `/app/output`.

## 5. Reconcile and deliver

Before finalizing, verify all of the following against the actual artifacts:

1. Input hashes still match and original inputs were not changed.
2. Every workorder item is completed, explicitly rejected with a reason, or listed
   as unresolved; no rule was silently left unconsumed.
3. Every changed value has an audit event with raw value, cleaned value, rule,
   reason, and source locator. Every reported unit conversion uses the declared
   target unit and exact factor/offset.
4. `input_rows = cleaned_rows + excluded_rows`; excluded rows remain available.
   Duplicate-group counts, missing counts, parse failures, range flags, and field
   rates are recomputed from the delivered tables/audit, not copied from prose.
5. No missing/invalid source value was imputed; true zero remains zero; censored
   thresholds remain recoverable; no aggregate was interpreted as raw data.
6. Requested statistics, charts, code, and query results use the delivered cleaned
   data and retain their own execution evidence.
7. `result.json` contains the exact `case_id`, all original `output_contract`
   fields, an honest status, source locators, uncertainties/limits, and change
   records. JSON contains no NaN or Infinity; all referenced files exist.

Run the structural checker after writing the final result:

```bash
python3 /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json \
  --result /app/output/result.json \
  --output-root /app/output \
  --report /app/output/contract_validation.json
```

A non-zero exit must be resolved, or the final status must identify the exact
unresolved structural failure. The checker covers contract presence, JSON types,
references, hashes, and available reconciliation; it does not prove scientific
correctness. If the contract uses an unstructured textual form that the checker
cannot parse, perform and document the equivalent field-by-field manual check.

For empty tables, wholly missing columns, garbled encodings, unknown units,
conflicting keys, corrupt files, permission failures, or unavailable software,
retain all usable partial artifacts and state exactly which records/fields were
not processed and why. Do not convert failure into a superficially complete
`success` result.

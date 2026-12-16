# Scientific Data Cleaning Skill

Version 1.0.0. A deterministic Skill and standard-library pipeline for cleaning
published scientific aggregate tables with explicit storage/encoding faults.
The unit of evidence is the source cell: every modification or QC flag retains
its raw value, cleaned value, rule, reason, and source location.

## Intended use and boundaries

Use this work when a case supplies a data dictionary, per-metric unit/QC rules,
and a cleaning workorder. It is designed for aggregate transcriptions, not raw
experiments. It does not infer population distributions, impute missing/invalid
source values, perform hypothesis tests, or decide that a scientifically extreme
value is erroneous merely because it is extreme.

The helper processes one delimited text table with one header row. Other formats
and cell-specific workflows should use the same audit model in case-specific
code, as directed by `SKILL.md`. The helper does not perform automatic PDF/OCR
extraction, semantic inference, fuzzy deduplication, database writes, or chart
beautification.

## Requirements and installation

- Python 3.10 or newer; Python standard library only for both scripts.
- No network access, package installation, credentials, personal files, or manual
  spreadsheet edits are required.
- Keep `SKILL.md`, `scripts/`, `examples/`, and this file together. In the official
  runtime the Skill root is `/skills/weekly-skill`.

For another local installation, replace that root with the actual directory.
Both scripts can be inspected and run directly with `python3`; executable bits
are not required.

## Quick start

The files under `examples/synthetic/` are a **synthetic minimal interface example,
not an official case and not a prepared formal answer**. From the Skill root:

```bash
python3 scripts/clean_table.py \
  --input examples/synthetic/input.csv \
  --rules examples/synthetic/rules.json \
  --output-dir /tmp/scientific-cleaning-example \
  --case-id synthetic-example \
  --source-id synthetic-interface-example
```

The example demonstrates a declared `-999` missing code, preservation of a true
zero, exact decimal parsing, an explicitly declared unit identity conversion,
and duplicate flagging. Its `-999` meaning applies only to this synthetic
dictionary; never transfer that meaning to another dataset without evidence.

The helper prints a compact JSON status. A processing error returns exit code 2
and writes `failure.json`; a reconciliation failure returns exit code 3. QC flags
alone do not pretend to be errors: the status is `success_with_flags` and every
flag remains visible.

## Rule configuration

Rules are UTF-8 JSON with `schema_version: "1.0"`. A complete working
configuration is in `examples/synthetic/rules.json`; an annotated blank template
is in `templates/data_dictionary.md`.

### Input and columns

```json
{
  "schema_version": "1.0",
  "decimal_precision": 50,
  "input": {
    "encoding": "utf-8-sig",
    "delimiter": ",",
    "header_row": 1,
    "on_row_length_mismatch": "error"
  },
  "unmapped_columns": "keep",
  "columns": [
    {
      "source": "raw header",
      "target": "clean_header",
      "type": "decimal",
      "rule_id": "workorder-item-1",
      "evidence": ["dictionary.csv:row 2", "workorder.md:item 1"],
      "normalize": {"trim": true, "collapse_whitespace": true}
    }
  ]
}
```

`encoding: "auto"` tries every entry in `encoding_candidates` with strict decoding
and validates the expected mapped headers. Candidates yielding the same decoded
table are recorded as equivalent; candidates yielding different valid tables
cause an ambiguity error requiring an explicit encoding. The default candidates
cover UTF-8, UTF-32, UTF-16, GB18030, and CP1252. Explicit encoding is preferable
when documented. `delimiter: "auto"` restricts sniffing to comma, semicolon, tab,
and pipe. Row-length mismatches fail by default; `pad_short` only pads absent
trailing fields and writes a warning. Overwide rows always fail instead of losing
values.

Supported column types are `string`, `decimal`, `integer`, `boolean`, `date`, and
`datetime`. `unmapped_columns` is `keep`, `drop`, or `error`; `keep` preserves
unmapped fields without trimming them. Source/target names and rule evidence
should be copied from the actual case, not invented.

### Text and missing tokens

`text_map` maps exact raw strings to replacements. A replacement can instead be
an object with `value`, `reason`, and `evidence`. Normalization supports explicit
Unicode normalization (`NFC`, `NFKC`, `NFD`, or `NFKD`), trimming, whitespace
collapsing, case folding, and lowercasing. Case normalization affects matching
and keys, so enable it only when authorized.

`missing_tokens` is a list or an object mapping exact tokens to semantic QC codes:

```json
{
  "source": "mean_raw",
  "target": "mean_value",
  "type": "decimal",
  "missing_tokens": {
    "": "transcription_missing",
    "-999": "not_detected",
    "<LOD": "below_detection_limit"
  }
}
```

The meanings above are illustrative only. Matching is case-sensitive unless
`missing_token_casefold` is true. Missing entries become empty CSV cells with QC
codes and audit events; no numeric substitute is generated. For numeric columns,
a zero-valued missing token is rejected unless `allow_zero_as_missing` is
explicitly true.

For numeric columns, `allow_censored: true` recognizes `<`, `<=`, `>`, or `>=`
followed by a declared numeric threshold. The default `on_censored: "null"`
keeps the cleaned numeric cell empty while retaining `qualifier`, `threshold_raw`,
and `threshold_cleaned` in `cell_audit.jsonl`. `on_censored: "keep"` retains the
full token only when the downstream schema deliberately permits mixed content.

### Numeric format and unit conversion

```json
{
  "source": "mean_with_unit",
  "target": "mean_mg_L",
  "type": "decimal",
  "numeric": {
    "decimal_separator": ".",
    "thousands_separator": ",",
    "parentheses_negative": false
  },
  "unit": {
    "source": "ug/mL",
    "target": "mg/L",
    "factor": "1",
    "offset": "0"
  }
}
```

The conversion is `target = source * factor + offset`, evaluated with exact
`Decimal` coefficient arithmetic rather than binary floats or context-limited
multiplication/addition. Factors and offsets must be strings or exact JSON
numbers; strings are recommended. No rounding occurs unless `rounding`
explicitly gives non-negative `places` and a valid Decimal rounding `mode`.
`decimal_precision` (16–1000) controls the context for such explicit rounding;
it does not truncate an unrounded unit conversion.

When `thousands_separator` is declared, standard groups of three are validated
and separators are rejected outside the integer part. Malformed grouping such as
`12,34` is not silently rewritten as `1234`. Nonstandard grouping requires
`numeric.allow_nonstandard_grouping: true` and remains traceable through the raw
value and parse rule.

For row-specific units, replace `source`/`factor`/`offset` with:

```json
"unit": {
  "source_from_column": "reported_unit",
  "target": "mg/L",
  "factors": {
    "mg/L": "1",
    "ug/mL": {"factor": "1", "offset": "0"},
    "g/L": {"factor": "1000", "offset": "0"}
  },
  "on_unknown_unit": "null"
}
```

List every accepted alias explicitly, including distinct `µ`, `μ`, and `u` forms
when justified. Unknown units never receive a guessed conversion.
`on_unknown_unit` can be `null`, `flag`/`keep`, `exclude_row`, or `error`.
Valid-range limits apply after conversion and therefore use target units.

### Validation and problem actions

- `valid_range`: optional `min`, `max`, `min_inclusive`, `max_inclusive`, and
  `action`. The default action is `flag`; `cap` is available only by explicit
  configuration and records the bound and reason.
- `allowed_values`: explicit cleaned-string values.
- `pattern`: a Python regular expression matched against the whole cleaned value.
- `on_parse_error`, `on_invalid`, and `on_out_of_range`: `null`, `flag`/`keep`,
  `exclude_row`, or `error` as applicable.
- `required: true`: adds `required_missing` if the cleaned value is empty.
- `boolean_map`: exact raw/normalized strings mapped to JSON booleans.
- Temporal columns require `formats` (Python `strptime` syntax). Optional
  `source_timezone` and `target_timezone` use IANA names; timezone conversion is
  forbidden for plain `date` fields.

A flag retains the value and its QC code. Nulling and exclusion are performed
only when the resolved case rules request them. Excluded rows are written to
`excluded_rows.csv`, never discarded.

### Duplicate policy

```json
"duplicate_policy": {
  "keys": ["study_id", "group_id", "metric_id"],
  "action": "flag"
}
```

Actions are `flag`, `keep_first`, `keep_last`, `keep_most_complete`, and `error`.
Keys refer to cleaned target fields. Rows with incomplete keys are flagged and
not grouped. Conflicting payloads are distinguished from exact duplicates.
`keep_most_complete` deterministically retains the earliest row in a tie and
records an uncertainty. No fuzzy matching is performed.

### Output controls and declared uncertainties

`output.include_source_row`, `output.include_qc_columns`, and
`output.include_row_status` default to true. Keep them enabled unless the case
specifies another auditable schema. `uncertainties` is an optional list of
case-specific limitations copied into the quality artifacts; it is not a place
for generic unsupported disclaimers.

## Output artifacts

| Artifact | Purpose |
|---|---|
| `raw_snapshot.*` | Byte-for-byte copy of the primary input |
| `rules.resolved.json` | Executed rules plus validated encoding/delimiter and case ID |
| `cleaned.csv` | Cleaned values with source-row and QC fields by default |
| `excluded_rows.csv` | All explicitly excluded records, with the same schema |
| `cell_audit.jsonl` | Cell/row events: raw, normalized, cleaned, action, category, QC, reason, evidence |
| `quality_report.json` | Overall and field-level counts/rates computed from rows and events |
| `quality_report.md` | Human-readable rendering of the same counts |
| `reconciliation.json` | Input/snapshot identity, row conservation, serialized cell/QC values, field counts, and duplicate-group checks |
| `run_metadata.json` | Input/rules/script hashes, selected/equivalent encodings, Python version, timestamps, and status |
| `run_log.jsonl` | Timestamped startup, input validation, rule application, reconciliation, and completion events |
| `executed_clean_table.py` | Exact executed pipeline source for independent rerun |
| `artifact_manifest.json` | Sizes and SHA-256 hashes of generated artifacts |
| `cleaning_result.json` | Case-linked result fragment for mapping into the real output contract |
| `failure.json` | Honest failure record when processing cannot complete |

CSV empty strings represent null cleaned values, not zero. Semantic meaning is
in the corresponding `__qc` column and audit event. The quality report's
`statistical_imputation_performed` is always false.

## Final case-result validation

After mapping cleaning and requested downstream results into the original case
contract:

```bash
python3 scripts/check_result.py \
  --case /input/case.json \
  --result /app/output/result.json \
  --output-root /app/output \
  --report /app/output/contract_validation.json
```

The checker supports JSON-Schema-like `properties`, `fields`, `required_fields`,
lists of field names/specifications, and direct field maps. It verifies every
extracted contract field, available JSON types, exact `case_id`, path references,
optional artifact SHA-256/byte sizes, and any `reconciliation.json`. It rejects
NaN/Infinity. It does not assess scientific correctness and does not fill absent
fields.

## Self-check and maintenance

Run the synthetic regression suite from the Skill root:

```bash
python3 -m unittest discover -s tests -v
```

The 12 tests create temporary inputs and outputs, verify zero/missing
distinctions, censored values, exact conversion beyond ordinary context
precision, valid/invalid thousands grouping, duplicate conflict/exclusion
handling, unknown-unit behavior, strict/ambiguous/UTF-16 decoding, input and
snapshot identity, reconciliation, deterministic reruns, and contract failures.
They use no official cases. When changing rules or code, rerun all tests, inspect
a full cell-audit diff, and update the version and method documentation together.

Reuse is limited to rules and evidence available for the target table. A new
metric, unit, sentinel, aggregate definition, or primary key requires a reviewed
rule change; copying a previous configuration without that review is outside the
intended use.

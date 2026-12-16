#!/usr/bin/env python3
"""Deterministic, rule-driven cleaning for delimited aggregate tables.

Standard library only. The program never infers missing-value semantics, performs
statistical imputation, or removes duplicates unless the supplied rules explicitly
request that action. See README.md and examples/synthetic/rules.json.
"""

import argparse
import copy
import csv
import hashlib
import io
import json
import math
import platform
import re
import shutil
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

VERSION = "1.0.0"
NUMERIC_TYPES = {"decimal", "integer"}
MISSING_ZERO_ERROR = (
    "Numeric zero cannot be a missing token unless allow_zero_as_missing is true; "
    "true zero and missingness must remain distinct."
)


class CleaningError(Exception):
    """An input or rule error that must not be silently repaired."""


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_path(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, value):
    with Path(path).open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def write_jsonl(path, records):
    with Path(path).open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")


def unique_append(items, value):
    if value not in items:
        items.append(value)


def as_evidence_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    raise CleaningError("evidence must be a string or a list of strings")


def normalize_column_specs(rules, headers):
    raw_specs = rules.get("columns")
    if isinstance(raw_specs, dict):
        raw_specs = [dict(spec, source=source) for source, spec in raw_specs.items()]
    if not isinstance(raw_specs, list) or not raw_specs:
        raise CleaningError("rules.columns must be a non-empty list or object")

    specs = []
    seen_sources = set()
    for position, raw_spec in enumerate(raw_specs, start=1):
        if not isinstance(raw_spec, dict):
            raise CleaningError(f"Column rule {position} is not an object")
        spec = copy.deepcopy(raw_spec)
        source = spec.get("source", spec.get("name"))
        if not isinstance(source, str) or not source:
            raise CleaningError(f"Column rule {position} lacks a source name")
        if source in seen_sources:
            raise CleaningError(f"Duplicate rule for source column: {source}")
        seen_sources.add(source)
        spec["source"] = source
        spec["target"] = spec.get("target", source)
        spec["type"] = spec.get("type", "string")
        spec["rule_id"] = spec.get("rule_id", f"column:{source}")
        spec["evidence"] = as_evidence_list(spec.get("evidence"))
        if spec["type"] not in NUMERIC_TYPES | {"string", "boolean", "date", "datetime"}:
            raise CleaningError(f"Unsupported type for {source}: {spec['type']}")
        specs.append(spec)

    mapped = {spec["source"] for spec in specs}
    missing = [source for source in mapped if source not in headers]
    if missing:
        raise CleaningError("Mapped source columns absent from header: " + ", ".join(sorted(missing)))

    unmapped_policy = rules.get("unmapped_columns", "keep")
    if unmapped_policy not in {"keep", "drop", "error"}:
        raise CleaningError("unmapped_columns must be keep, drop, or error")
    unmapped = [header for header in headers if header not in mapped]
    if unmapped and unmapped_policy == "error":
        raise CleaningError("Unmapped columns present: " + ", ".join(unmapped))
    if unmapped_policy == "keep":
        for header in unmapped:
            specs.append({
                "source": header,
                "target": header,
                "type": "string",
                "rule_id": f"passthrough:{header}",
                "evidence": [],
                "normalize": {"trim": False},
                "passthrough": True,
            })

    by_source = {spec["source"]: spec for spec in specs}
    ordered_specs = [by_source[header] for header in headers if header in by_source]
    if unmapped_policy == "drop":
        ordered_specs = [spec for spec in ordered_specs if not spec.get("passthrough")]

    targets = [spec["target"] for spec in ordered_specs]
    duplicate_targets = sorted(target for target, count in Counter(targets).items() if count > 1)
    if duplicate_targets:
        raise CleaningError("Duplicate target columns: " + ", ".join(duplicate_targets))
    return ordered_specs, unmapped


def sniff_delimiter(text):
    try:
        return csv.Sniffer().sniff(text[:65536], delimiters=",;\t|").delimiter
    except csv.Error as exc:
        raise CleaningError(f"Cannot determine delimiter; declare input.delimiter: {exc}") from exc


def decode_and_parse(path, input_cfg, expected_columns):
    raw_bytes = Path(path).read_bytes()
    encoding_setting = input_cfg.get("encoding", "utf-8-sig")
    if b"\x00" in raw_bytes and encoding_setting != "auto" and encoding_setting.lower() not in {
        "utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be"
    }:
        raise CleaningError("NUL byte detected; declare and verify the actual encoding before cleaning")

    if encoding_setting == "auto":
        candidates = input_cfg.get(
            "encoding_candidates",
            ["utf-8-sig", "utf-8", "utf-32", "utf-16", "gb18030", "cp1252"],
        )
    else:
        candidates = [encoding_setting]
    if not candidates:
        raise CleaningError("No encoding candidates supplied")

    failures = []
    successes = []
    for encoding in candidates:
        try:
            text = raw_bytes.decode(encoding, errors="strict")
            delimiter = input_cfg.get("delimiter", ",")
            if delimiter == "auto":
                delimiter = sniff_delimiter(text)
            if not isinstance(delimiter, str) or len(delimiter) != 1:
                raise CleaningError("input.delimiter must be one character or auto")
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
            rows = list(reader)
            header_row = input_cfg.get("header_row", 1)
            if not isinstance(header_row, int) or header_row < 1 or header_row > len(rows):
                raise CleaningError("input.header_row does not identify an available header")
            headers = rows[header_row - 1]
            if any(not isinstance(header, str) or header == "" for header in headers):
                raise CleaningError("Empty header name detected")
            duplicate_headers = sorted(h for h, count in Counter(headers).items() if count > 1)
            if duplicate_headers:
                raise CleaningError("Duplicate raw headers: " + ", ".join(duplicate_headers))
            if encoding_setting == "auto" and not set(expected_columns).issubset(headers):
                failures.append(f"{encoding}: expected mapped headers not found")
                continue
            result = {
                "text": text,
                "rows": rows,
                "headers": headers,
                "header_row": header_row,
                "encoding": encoding,
                "delimiter": delimiter,
                "byte_count": len(raw_bytes),
                "decode_failures": failures,
                "equivalent_encodings": [encoding],
            }
            if encoding_setting != "auto":
                return result
            successes.append(result)
        except (UnicodeDecodeError, csv.Error, CleaningError) as exc:
            failures.append(f"{encoding}: {exc}")
            if encoding_setting != "auto":
                break

    if successes:
        distinct_decodings = {}
        for result in successes:
            key = (result["text"], result["delimiter"], tuple(result["headers"]))
            distinct_decodings.setdefault(key, []).append(result)
        if len(distinct_decodings) > 1:
            choices = [
                "+".join(item["encoding"] for item in group)
                for group in distinct_decodings.values()
            ]
            raise CleaningError(
                "Ambiguous automatic decoding produced different valid tables; declare input.encoding explicitly: "
                + " | ".join(choices)
            )
        equivalent = [item["encoding"] for item in successes]
        result = successes[0]
        result["equivalent_encodings"] = equivalent
        result["decode_failures"] = failures
        return result
    raise CleaningError("No strict encoding/delimiter candidate passed validation: " + " | ".join(failures))


def make_records(parsed, input_cfg):
    headers = parsed["headers"]
    width = len(headers)
    mismatch_policy = input_cfg.get("on_row_length_mismatch", "error")
    if mismatch_policy not in {"error", "pad_short"}:
        raise CleaningError("on_row_length_mismatch must be error or pad_short")
    records = []
    warnings = []
    blank_rows = 0
    for csv_row_number in range(parsed["header_row"] + 1, len(parsed["rows"]) + 1):
        values = parsed["rows"][csv_row_number - 1]
        if not values or all(value == "" for value in values):
            blank_rows += 1
            continue
        if len(values) != width:
            if len(values) < width and mismatch_policy == "pad_short":
                warnings.append(f"CSV record {csv_row_number}: padded {width - len(values)} absent trailing fields")
                values = values + [""] * (width - len(values))
            else:
                raise CleaningError(
                    f"CSV record {csv_row_number}: {len(values)} fields, expected {width}; "
                    "inspect quoting/delimiters rather than discarding values"
                )
        records.append({
            "source_row": csv_row_number,
            "raw": dict(zip(headers, values)),
        })
    return records, warnings, blank_rows


def missing_token_map(spec):
    raw = spec.get("missing_tokens", {})
    if isinstance(raw, list):
        mapping = {str(token): "missing" for token in raw}
    elif isinstance(raw, dict):
        mapping = {str(token): str(code) for token, code in raw.items()}
    else:
        raise CleaningError(f"missing_tokens for {spec['source']} must be a list or object")
    if spec["type"] in NUMERIC_TYPES and not spec.get("allow_zero_as_missing", False):
        for token in mapping:
            try:
                if Decimal(token) == 0:
                    raise CleaningError(f"{spec['source']}: {MISSING_ZERO_ERROR}")
            except InvalidOperation:
                pass
    return mapping


def normalize_text(raw_value, spec, actions, categories, reasons, evidence):
    value = raw_value
    text_map = spec.get("text_map", {})
    if not isinstance(text_map, dict):
        raise CleaningError(f"text_map for {spec['source']} must be an object")
    if value in text_map:
        mapped = text_map[value]
        if isinstance(mapped, dict):
            replacement = str(mapped.get("value", ""))
            if mapped.get("reason"):
                unique_append(reasons, str(mapped["reason"]))
            for item in as_evidence_list(mapped.get("evidence")):
                unique_append(evidence, item)
        else:
            replacement = str(mapped)
        value = replacement
        unique_append(actions, "exact_text_map")
        unique_append(categories, "text_normalization")

    cfg = spec.get("normalize", {})
    if cfg.get("unicode"):
        value = unicodedata.normalize(str(cfg["unicode"]), value)
        unique_append(actions, "unicode_normalize")
        unique_append(categories, "text_normalization")
    if cfg.get("trim", not spec.get("passthrough", False)):
        stripped = value.strip()
        if stripped != value:
            unique_append(actions, "trim")
            unique_append(categories, "text_normalization")
        value = stripped
    if cfg.get("collapse_whitespace"):
        collapsed = " ".join(value.split())
        if collapsed != value:
            unique_append(actions, "collapse_whitespace")
            unique_append(categories, "text_normalization")
        value = collapsed
    if cfg.get("casefold"):
        value = value.casefold()
        unique_append(actions, "casefold")
        unique_append(categories, "text_normalization")
    elif cfg.get("lower"):
        value = value.lower()
        unique_append(actions, "lower")
        unique_append(categories, "text_normalization")
    return value


def parse_decimal_token(value, spec):
    numeric_cfg = spec.get("numeric", {})
    decimal_separator = numeric_cfg.get("decimal_separator", ".")
    thousands_separator = numeric_cfg.get("thousands_separator")
    if not isinstance(decimal_separator, str) or len(decimal_separator) != 1:
        raise CleaningError(f"{spec['source']}: decimal_separator must be one character")
    if thousands_separator is not None and (not isinstance(thousands_separator, str) or len(thousands_separator) != 1):
        raise CleaningError(f"{spec['source']}: thousands_separator must be one character or null")
    if decimal_separator == thousands_separator and thousands_separator is not None:
        raise CleaningError(f"{spec['source']}: decimal and thousands separators are identical")
    token = value
    if numeric_cfg.get("parentheses_negative") and token.startswith("(") and token.endswith(")"):
        token = "-" + token[1:-1]
    if thousands_separator:
        unsigned = token[1:] if token.startswith(("+", "-")) else token
        exponent_parts = re.split(r"[eE]", unsigned, maxsplit=1)
        mantissa = exponent_parts[0]
        decimal_parts = mantissa.split(decimal_separator)
        integer_part = decimal_parts[0]
        outside_integer = mantissa[len(integer_part):] + (
            exponent_parts[1] if len(exponent_parts) == 2 else ""
        )
        if thousands_separator in outside_integer:
            raise ValueError("thousands separator outside the integer part")
        if thousands_separator in integer_part and not numeric_cfg.get("allow_nonstandard_grouping", False):
            grouping_pattern = r"\d{1,3}(?:" + re.escape(thousands_separator) + r"\d{3})+"
            if not re.fullmatch(grouping_pattern, integer_part):
                raise ValueError("invalid thousands grouping; explicit review is required")
        token = token.replace(thousands_separator, "")
    if decimal_separator != ".":
        token = token.replace(decimal_separator, ".")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", token):
        raise ValueError("not a finite decimal literal")
    try:
        parsed = Decimal(token)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal") from exc
    if not parsed.is_finite():
        raise ValueError("non-finite values are not accepted")
    return parsed


def decimal_text(value):
    return format(value, "f")


def exact_multiply_add(value, factor, offset):
    """Return value * factor + offset without context-precision rounding."""
    if factor == 1 and offset == 0:
        return value

    def coefficient_and_exponent(number):
        parts = number.as_tuple()
        coefficient = int("".join(str(digit) for digit in parts.digits))
        return (-coefficient if parts.sign else coefficient), parts.exponent

    value_coefficient, value_exponent = coefficient_and_exponent(value)
    factor_coefficient, factor_exponent = coefficient_and_exponent(factor)
    offset_coefficient, offset_exponent = coefficient_and_exponent(offset)
    product_coefficient = value_coefficient * factor_coefficient
    product_exponent = value_exponent + factor_exponent
    target_exponent = min(product_exponent, offset_exponent)
    result_coefficient = (
        product_coefficient * 10 ** (product_exponent - target_exponent)
        + offset_coefficient * 10 ** (offset_exponent - target_exponent)
    )
    sign = 1 if result_coefficient < 0 else 0
    digits = tuple(int(character) for character in str(abs(result_coefficient)))
    return Decimal((sign, digits, target_exponent))


def unit_conversion(value, spec, raw_row):
    cfg = spec.get("unit")
    if not cfg:
        return value, None
    if not isinstance(cfg, dict):
        raise CleaningError(f"unit for {spec['source']} must be an object")

    source_unit = cfg.get("source")
    target_unit = cfg.get("target", source_unit)
    conversion = {"factor": cfg.get("factor", "1"), "offset": cfg.get("offset", "0")}
    source_from_column = cfg.get("source_from_column")
    if source_from_column:
        if source_from_column not in raw_row:
            raise CleaningError(f"Unit column absent for {spec['source']}: {source_from_column}")
        source_unit = raw_row[source_from_column].strip()
        factors = cfg.get("factors", {})
        if source_unit not in factors:
            raise KeyError(source_unit)
        configured = factors[source_unit]
        if isinstance(configured, dict):
            conversion = {"factor": configured.get("factor", "1"), "offset": configured.get("offset", "0")}
        else:
            conversion = {"factor": configured, "offset": "0"}

    try:
        factor = Decimal(str(conversion["factor"]))
        offset = Decimal(str(conversion["offset"]))
    except InvalidOperation as exc:
        raise CleaningError(f"Invalid unit factor/offset for {spec['source']}") from exc
    if not factor.is_finite() or not offset.is_finite():
        raise CleaningError(f"Non-finite unit factor/offset for {spec['source']}")
    converted = exact_multiply_add(value, factor, offset)
    return converted, {
        "source_unit": source_unit,
        "target_unit": target_unit,
        "factor": str(factor),
        "offset": str(offset),
    }


def apply_rounding(value, spec):
    cfg = spec.get("rounding")
    if not cfg:
        return value
    places = cfg.get("places")
    if not isinstance(places, int) or places < 0:
        raise CleaningError(f"rounding.places for {spec['source']} must be a non-negative integer")
    mode = cfg.get("mode", "ROUND_HALF_EVEN")
    quantum = Decimal(1).scaleb(-places)
    try:
        return value.quantize(quantum, rounding=mode)
    except InvalidOperation as exc:
        raise CleaningError(f"Cannot round {spec['source']} without increasing Decimal precision") from exc


def parse_temporal(value, spec):
    formats = spec.get("formats")
    if not isinstance(formats, list) or not formats:
        raise CleaningError(f"{spec['source']}: temporal formats must be explicitly listed")
    parsed = None
    for format_string in formats:
        try:
            parsed = datetime.strptime(value, format_string)
            break
        except ValueError:
            continue
    if parsed is None:
        raise ValueError("date/datetime does not match declared formats")

    source_timezone = spec.get("source_timezone")
    target_timezone = spec.get("target_timezone")
    if source_timezone:
        from zoneinfo import ZoneInfo
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZoneInfo(source_timezone))
    if target_timezone:
        from zoneinfo import ZoneInfo
        if parsed.tzinfo is None:
            raise CleaningError(f"{spec['source']}: target timezone requires aware input or source_timezone")
        parsed = parsed.astimezone(ZoneInfo(target_timezone))
    if spec["type"] == "date":
        if target_timezone or source_timezone:
            raise CleaningError(f"{spec['source']}: date type does not permit timezone conversion")
        result = parsed.date()
        return result.strftime(spec.get("output_format", "%Y-%m-%d"))
    return parsed.isoformat() if spec.get("output_format", "iso") == "iso" else parsed.strftime(spec["output_format"])


def new_cell_state(record, spec):
    return {
        "event": {
            "case_id": None,
            "source_row": record["source_row"],
            "source_column": spec["source"],
            "target_column": spec["target"],
            "raw_value": record["raw"][spec["source"]],
            "normalized_value": None,
            "cleaned_value": None,
            "rule_id": spec["rule_id"],
            "evidence": list(spec["evidence"]),
            "actions": [],
            "categories": [],
            "qc_codes": [],
            "reasons": [],
            "changed": False,
        },
        "exclude_row": False,
    }


def handle_problem(action, current, qc_code, state, problem_reason):
    event = state["event"]
    unique_append(event["qc_codes"], qc_code)
    unique_append(event["reasons"], problem_reason)
    if action == "error":
        raise CleaningError(
            f"Row {event['source_row']}, column {event['source_column']}: {problem_reason}"
        )
    if action == "null":
        unique_append(event["actions"], "set_null")
        return "", False
    if action == "exclude_row":
        unique_append(event["actions"], "exclude_row")
        state["exclude_row"] = True
        return current, True
    if action in {"flag", "keep"}:
        unique_append(event["actions"], "flag_only")
        return current, False
    raise CleaningError(f"Unsupported problem action: {action}")


def process_cell(record, spec, decimal_precision):
    state = new_cell_state(record, spec)
    event = state["event"]
    actions = event["actions"]
    categories = event["categories"]
    reasons = event["reasons"]
    evidence = event["evidence"]
    qc_codes = event["qc_codes"]
    raw_value = event["raw_value"]
    value = normalize_text(raw_value, spec, actions, categories, reasons, evidence)
    event["normalized_value"] = value
    if spec.get("reason") and (actions or qc_codes):
        unique_append(reasons, str(spec["reason"]))

    missing_tokens = missing_token_map(spec)
    missing_casefold = spec.get("missing_token_casefold", False)
    lookup = {token.casefold(): code for token, code in missing_tokens.items()} if missing_casefold else missing_tokens
    lookup_value = value.casefold() if missing_casefold else value
    if lookup_value in lookup:
        code = lookup[lookup_value]
        unique_append(qc_codes, code)
        unique_append(categories, "missing")
        unique_append(actions, "set_null")
        unique_append(reasons, f"Declared missing/qualitative token mapped to {code}; no value imputed")
        value = ""
    else:
        censored_match = None
        if spec["type"] in NUMERIC_TYPES and spec.get("allow_censored", False):
            censored_match = re.fullmatch(r"(<=|>=|<|>)\s*(.+)", value)
        if censored_match:
            operator, threshold_token = censored_match.groups()
            try:
                with localcontext() as context:
                    context.prec = decimal_precision
                    threshold = parse_decimal_token(threshold_token, spec)
                    threshold, conversion = unit_conversion(threshold, spec, record["raw"])
                    threshold = apply_rounding(threshold, spec)
                unique_append(qc_codes, "censored")
                unique_append(categories, "censored")
                unique_append(actions, "retain_qualifier_without_numeric_substitution")
                unique_append(reasons, "Censored value kept as qualifier and threshold in audit; no numeric substitute")
                event["qualifier"] = operator
                event["threshold_raw"] = threshold_token
                event["threshold_cleaned"] = decimal_text(threshold)
                if conversion:
                    event["unit_conversion"] = conversion
                    unique_append(categories, "unit_conversion")
                    unique_append(
                        reasons,
                        f"Explicit threshold unit conversion {conversion['source_unit']} -> {conversion['target_unit']}: "
                        f"target = source * {conversion['factor']} + {conversion['offset']}"
                    )
                value = "" if spec.get("on_censored", "null") == "null" else value
                if spec.get("on_censored", "null") not in {"null", "keep"}:
                    raise CleaningError(f"on_censored for {spec['source']} must be null or keep")
            except KeyError:
                action = spec.get("unit", {}).get("on_unknown_unit", "null")
                value, _ = handle_problem(action, value, "unknown_unit", state, "Unit is absent from explicit conversion map")
                unique_append(categories, "invalid_value")
            except ValueError as exc:
                action = spec.get("on_parse_error", "null")
                value, _ = handle_problem(action, value, "parse_error", state, f"Censored threshold parse failed: {exc}")
                unique_append(categories, "parse_error")
        elif spec["type"] in NUMERIC_TYPES:
            try:
                with localcontext() as context:
                    context.prec = decimal_precision
                    number = parse_decimal_token(value, spec)
                    if spec["type"] == "integer" and number != number.to_integral_value():
                        raise ValueError("non-integral value in integer column")
                    number, conversion = unit_conversion(number, spec, record["raw"])
                    number = apply_rounding(number, spec)
                value = decimal_text(number)
                unique_append(actions, "parse_decimal")
                unique_append(categories, "format_conversion")
                unique_append(reasons, "Declared numeric storage format parsed with Decimal; raw representation retained")
                if conversion:
                    event["unit_conversion"] = conversion
                    unique_append(categories, "unit_conversion")
                    unique_append(actions, "unit_convert")
                    unique_append(
                        reasons,
                        f"Explicit unit conversion {conversion['source_unit']} -> {conversion['target_unit']}: "
                        f"target = source * {conversion['factor']} + {conversion['offset']}"
                    )
            except KeyError:
                action = spec.get("unit", {}).get("on_unknown_unit", "null")
                value, _ = handle_problem(action, value, "unknown_unit", state, "Unit is absent from explicit conversion map")
                unique_append(categories, "invalid_value")
            except ValueError as exc:
                action = spec.get("on_parse_error", "null")
                value, _ = handle_problem(action, value, "parse_error", state, f"Numeric parse failed: {exc}")
                unique_append(categories, "parse_error")
        elif spec["type"] in {"date", "datetime"}:
            try:
                value = parse_temporal(value, spec)
                unique_append(actions, "parse_temporal")
                unique_append(categories, "format_conversion")
                unique_append(reasons, "Declared temporal format and timezone rules applied; raw representation retained")
            except ValueError as exc:
                action = spec.get("on_parse_error", "null")
                value, _ = handle_problem(action, value, "parse_error", state, f"Temporal parse failed: {exc}")
                unique_append(categories, "parse_error")
        elif spec["type"] == "boolean":
            boolean_map = spec.get("boolean_map")
            if not isinstance(boolean_map, dict) or value not in boolean_map or not isinstance(boolean_map[value], bool):
                action = spec.get("on_parse_error", "null")
                value, _ = handle_problem(action, value, "parse_error", state, "Value absent from explicit boolean_map")
                unique_append(categories, "parse_error")
            else:
                value = "true" if boolean_map[value] else "false"
                unique_append(actions, "normalize_boolean")
                unique_append(categories, "format_conversion")

        range_cfg = spec.get("valid_range")
        if range_cfg and value != "" and not qc_codes:
            if spec["type"] not in NUMERIC_TYPES:
                raise CleaningError(f"valid_range currently requires decimal/integer type: {spec['source']}")
            try:
                number = Decimal(value)
                minimum = Decimal(str(range_cfg["min"])) if "min" in range_cfg else None
                maximum = Decimal(str(range_cfg["max"])) if "max" in range_cfg else None
            except (InvalidOperation, KeyError) as exc:
                raise CleaningError(f"Invalid valid_range for {spec['source']}") from exc
            below = minimum is not None and (number < minimum if range_cfg.get("min_inclusive", True) else number <= minimum)
            above = maximum is not None and (number > maximum if range_cfg.get("max_inclusive", True) else number >= maximum)
            if below or above:
                unique_append(categories, "out_of_range")
                action = range_cfg.get("action", spec.get("on_out_of_range", "flag"))
                bound = minimum if below else maximum
                if action == "cap":
                    value = decimal_text(bound)
                    unique_append(actions, "cap_to_explicit_bound")
                    unique_append(qc_codes, "out_of_range_capped")
                    unique_append(reasons, str(range_cfg.get("reason", "Capped only because the rule explicitly requests it")))
                else:
                    value, _ = handle_problem(
                        action, value, "out_of_range", state,
                        f"Value outside declared range [{minimum}, {maximum}] in target units"
                    )

        allowed_values = spec.get("allowed_values")
        pattern = spec.get("pattern")
        invalid = False
        if value != "" and allowed_values is not None:
            if not isinstance(allowed_values, list):
                raise CleaningError(f"allowed_values for {spec['source']} must be a list")
            invalid = value not in [str(item) for item in allowed_values]
        if value != "" and pattern is not None:
            invalid = invalid or re.fullmatch(pattern, value) is None
        if invalid:
            unique_append(categories, "invalid_value")
            value, _ = handle_problem(
                spec.get("on_invalid", "flag"), value, "invalid_value", state,
                "Value violates allowed_values or pattern"
            )

    if spec.get("required") and value == "":
        unique_append(qc_codes, "required_missing")
        unique_append(categories, "invalid_value")
        unique_append(reasons, "Required field is null after declared cleaning")
    event["cleaned_value"] = value
    event["changed"] = value != raw_value
    if spec.get("reason") and (event["changed"] or qc_codes or actions):
        unique_append(reasons, str(spec["reason"]))
    if (event["changed"] or qc_codes) and not reasons:
        unique_append(reasons, f"Applied declared rule {spec['rule_id']}; raw value retained for verification")
    event["status"] = (
        "flagged" if qc_codes else
        ("changed" if event["changed"] else ("processed" if actions else "unchanged"))
    )
    return value, qc_codes, state


def process_rows(records, specs, decimal_precision):
    rows = []
    events = []
    for record in records:
        row = {
            "source_row": record["source_row"],
            "raw": record["raw"],
            "values": {},
            "qc": {},
            "row_qc": [],
            "exclude": False,
            "exclusion_reasons": [],
        }
        for spec in specs:
            value, qc_codes, state = process_cell(record, spec, decimal_precision)
            row["values"][spec["target"]] = value
            row["qc"][spec["target"]] = qc_codes
            if state["exclude_row"]:
                row["exclude"] = True
                unique_append(row["exclusion_reasons"], f"{spec['target']}:rule_exclusion")
                unique_append(row["row_qc"], "rule_exclusion")
            event = state["event"]
            if event["actions"] or event["qc_codes"]:
                events.append(event)
        rows.append(row)
    return rows, events


def row_event(case_id, row, categories, actions, reasons, qc_codes, key_values):
    return {
        "case_id": case_id,
        "source_row": row["source_row"],
        "source_column": "__row__",
        "target_column": "__row__",
        "raw_value": json.dumps(key_values, ensure_ascii=False),
        "normalized_value": None,
        "cleaned_value": json.dumps(key_values, ensure_ascii=False),
        "rule_id": "duplicate_policy",
        "evidence": [],
        "actions": actions,
        "categories": categories,
        "qc_codes": qc_codes,
        "reasons": reasons,
        "changed": False,
        "status": "flagged",
    }


def apply_duplicate_policy(rows, events, rules, specs, case_id):
    policy = rules.get("duplicate_policy")
    stats = {
        "duplicate_groups": 0,
        "duplicate_rows": 0,
        "duplicate_conflict_groups": 0,
        "duplicate_excluded_rows": 0,
        "duplicate_key_missing_rows": 0,
    }
    uncertainties = []
    if not policy:
        return stats, uncertainties
    keys = policy.get("keys")
    action = policy.get("action", "flag")
    if not isinstance(keys, list) or not keys:
        raise CleaningError("duplicate_policy.keys must be a non-empty list")
    targets = {spec["target"] for spec in specs}
    if any(key not in targets for key in keys):
        raise CleaningError("duplicate_policy.keys must reference target columns")
    if action not in {"flag", "keep_first", "keep_last", "keep_most_complete", "error"}:
        raise CleaningError("Unsupported duplicate_policy.action")

    groups = defaultdict(list)
    for row in rows:
        key_values = {key: row["values"][key] for key in keys}
        if any(value == "" for value in key_values.values()):
            stats["duplicate_key_missing_rows"] += 1
            unique_append(row["row_qc"], "duplicate_key_missing")
            events.append(row_event(
                case_id, row, ["duplicate"], ["flag_only"],
                ["Duplicate key is incomplete; no deduplication performed"],
                ["duplicate_key_missing"], key_values,
            ))
            continue
        groups[tuple(key_values[key] for key in keys)].append(row)

    group_number = 0
    for key_tuple, members in groups.items():
        if len(members) < 2:
            continue
        group_number += 1
        group_id = f"D{group_number:04d}"
        stats["duplicate_groups"] += 1
        stats["duplicate_rows"] += len(members)
        key_values = dict(zip(keys, key_tuple))
        comparable = [
            {key: value for key, value in member["values"].items()}
            for member in members
        ]
        conflict = any(payload != comparable[0] for payload in comparable[1:])
        if conflict:
            stats["duplicate_conflict_groups"] += 1

        keep_row = None
        tie = False
        if action == "error":
            raise CleaningError(f"Duplicate group {group_id} conflicts with duplicate_policy action=error")
        if action == "keep_first":
            keep_row = members[0]
        elif action == "keep_last":
            keep_row = members[-1]
        elif action == "keep_most_complete":
            completeness = [sum(value != "" for value in member["values"].values()) for member in members]
            best = max(completeness)
            candidates = [member for member, score in zip(members, completeness) if score == best]
            keep_row = candidates[0]
            tie = len(candidates) > 1
            if tie:
                uncertainties.append(
                    f"Duplicate group {group_id}: completeness tie; earliest source row retained under explicit deterministic rule"
                )

        for member in members:
            unique_append(member["row_qc"], "duplicate_member")
            member["duplicate_group"] = group_id
            categories = ["duplicate"]
            actions = ["duplicate_flag"]
            reasons = [f"Member of duplicate group {group_id} under declared target keys"]
            qc_codes = ["duplicate_member"]
            if conflict:
                unique_append(categories, "duplicate_conflict")
                unique_append(qc_codes, "duplicate_conflict")
                unique_append(reasons, "Duplicate key has non-identical cleaned payloads")
            if tie:
                unique_append(qc_codes, "duplicate_resolution_tie")
            if keep_row is not None and member is not keep_row:
                member["exclude"] = True
                unique_append(member["exclusion_reasons"], f"{group_id}:duplicate_resolution")
                unique_append(member["row_qc"], "duplicate_excluded")
                unique_append(actions, "duplicate_exclude")
                unique_append(qc_codes, "duplicate_excluded")
                unique_append(reasons, f"Excluded by explicit duplicate_policy action={action}")
                stats["duplicate_excluded_rows"] += 1
            duplicate_event = row_event(case_id, member, categories, actions, reasons, qc_codes, key_values)
            duplicate_event["duplicate_group"] = group_id
            duplicate_event["duplicate_conflict"] = conflict
            duplicate_event["duplicate_excluded"] = bool(keep_row is not None and member is not keep_row)
            events.append(duplicate_event)
    return stats, uncertainties


def output_header(specs, output_cfg):
    header = []
    if output_cfg.get("include_source_row", True):
        header.append("source_row")
    header.extend(spec["target"] for spec in specs)
    if output_cfg.get("include_qc_columns", True):
        header.extend(f"{spec['target']}__qc" for spec in specs)
    if output_cfg.get("include_row_status", True):
        header.extend(["row_status", "row_qc"])
    reserved = {"source_row", "row_status", "row_qc"}
    collisions = reserved.intersection(spec["target"] for spec in specs)
    if collisions:
        raise CleaningError("Target column collides with reserved audit field: " + ", ".join(sorted(collisions)))
    return header


def output_record(row, specs, output_cfg, excluded):
    record = {}
    if output_cfg.get("include_source_row", True):
        record["source_row"] = str(row["source_row"])
    record.update(row["values"])
    if output_cfg.get("include_qc_columns", True):
        for spec in specs:
            record[f"{spec['target']}__qc"] = ";".join(row["qc"][spec["target"]]) or "ok"
    if output_cfg.get("include_row_status", True):
        all_qc = set(row["row_qc"])
        for codes in row["qc"].values():
            all_qc.update(codes)
        record["row_status"] = "excluded" if excluded else ("flagged" if all_qc else "kept")
        record["row_qc"] = ";".join(sorted(all_qc)) or "ok"
    return record


def write_csv(path, header, records):
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="raise", lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def build_quality_report(rows, events, specs, duplicate_stats, status, warnings, uncertainties, blank_rows):
    cell_events = [event for event in events if event["target_column"] != "__row__"]
    by_column = {}
    for spec in specs:
        target = spec["target"]
        related = [event for event in cell_events if event["target_column"] == target]
        missing = sum("missing" in event["categories"] for event in related)
        by_column[target] = {
            "source_column": spec["source"],
            "input_rows": len(rows),
            "missing_cells": missing,
            "missing_numerator": missing,
            "missing_denominator": len(rows),
            "missing_rate": round(missing / len(rows), 6) if rows else None,
            "changed_cells": sum(event["changed"] for event in related),
            "flagged_cells": sum(bool(event["qc_codes"]) for event in related),
            "parse_errors": sum("parse_error" in event["categories"] for event in related),
            "out_of_range": sum("out_of_range" in event["categories"] for event in related),
            "censored": sum("censored" in event["categories"] for event in related),
            "unit_conversions": sum("unit_conversion" in event["categories"] for event in related),
        }
    kept = sum(not row["exclude"] for row in rows)
    counts = {
        "input_rows": len(rows),
        "cleaned_rows": kept,
        "excluded_rows": len(rows) - kept,
        "blank_rows_skipped": blank_rows,
        "input_cells": len(rows) * len(specs),
        "audited_cells": len(cell_events),
        "cells_changed": sum(event["changed"] for event in cell_events),
        "cells_flagged": sum(bool(event["qc_codes"]) for event in cell_events),
        "missing_cells": sum("missing" in event["categories"] for event in cell_events),
        "parse_errors": sum("parse_error" in event["categories"] for event in cell_events),
        "out_of_range_cells": sum("out_of_range" in event["categories"] for event in cell_events),
        "censored_cells": sum("censored" in event["categories"] for event in cell_events),
        "format_conversions": sum("format_conversion" in event["categories"] for event in cell_events),
        "unit_conversions": sum("unit_conversion" in event["categories"] for event in cell_events),
        "rows_with_flags": sum(
            bool(row["row_qc"]) or any(row["qc"][spec["target"]] for spec in specs)
            for row in rows
        ),
        **duplicate_stats,
    }
    return {
        "status": status,
        "counts": counts,
        "by_column": by_column,
        "warnings": warnings,
        "uncertainties": uncertainties,
        "policy": {
            "statistical_imputation_performed": False,
            "distribution_only_outlier_removal_performed": False,
            "undeclared_rule_actions_performed": False,
        },
    }


def markdown_report(report, case_id, source_id):
    lines = [
        "# Data quality report",
        "",
        f"- case_id: `{case_id}`",
        f"- source: `{source_id}`",
        f"- status: **{report['status']}**",
        "- Statistical imputation: **not performed**",
        "",
        "## Reconciled counts",
        "",
        "| Metric | Count |",
        "|---|---:|",
    ]
    for key, value in report["counts"].items():
        lines.append(f"| {key} | {value} |")
    lines.extend([
        "",
        "## Field-level quality",
        "",
        "| Target field | Missing | Changed | Flagged | Parse errors | Out of range | Censored | Unit conversions |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for field, values in report["by_column"].items():
        lines.append(
            f"| {field} | {values['missing_cells']} | {values['changed_cells']} | "
            f"{values['flagged_cells']} | {values['parse_errors']} | {values['out_of_range']} | "
            f"{values['censored']} | {values['unit_conversions']} |"
        )
    lines.extend(["", "## Warnings", ""])
    lines.extend(f"- {warning}" for warning in report["warnings"])
    if not report["warnings"]:
        lines.append("- None recorded by this pipeline.")
    lines.extend(["", "## Uncertainties and limits", ""])
    lines.extend(f"- {item}" for item in report["uncertainties"])
    if not report["uncertainties"]:
        lines.append("- None recorded by this pipeline; case-level source limitations remain in result.json.")
    lines.append("")
    return "\n".join(lines)


def reconcile(
    records, rows, events, specs, report, cleaned_path, excluded_path, output_cfg,
    input_path, snapshot_path, input_hash_before,
):
    checks = []

    def check(name, passed, expected, actual):
        checks.append({"name": name, "passed": bool(passed), "expected": expected, "actual": actual})

    input_hash_after = sha256_path(input_path)
    check("input unchanged during run", input_hash_after == input_hash_before, input_hash_before, input_hash_after)
    snapshot_hash = sha256_path(snapshot_path)
    check("raw snapshot byte identity", snapshot_hash == input_hash_before, input_hash_before, snapshot_hash)

    with cleaned_path.open("r", encoding="utf-8", newline="") as handle:
        cleaned_read = list(csv.DictReader(handle))
    with excluded_path.open("r", encoding="utf-8", newline="") as handle:
        excluded_read = list(csv.DictReader(handle))
    check("cleaned row count", len(cleaned_read) == report["counts"]["cleaned_rows"], report["counts"]["cleaned_rows"], len(cleaned_read))
    check("excluded row count", len(excluded_read) == report["counts"]["excluded_rows"], report["counts"]["excluded_rows"], len(excluded_read))

    if output_cfg.get("include_source_row", True):
        expected_rows = sorted(record["source_row"] for record in records)
        actual_rows = sorted(int(item["source_row"]) for item in cleaned_read + excluded_read)
        check("source row conservation", actual_rows == expected_rows, expected_rows, actual_rows)
        check("source row uniqueness", len(actual_rows) == len(set(actual_rows)), len(actual_rows), len(set(actual_rows)))

        actual_by_row = {int(item["source_row"]): item for item in cleaned_read + excluded_read}
        serialization_mismatches = []
        for row in rows:
            expected_record = output_record(row, specs, output_cfg, row["exclude"])
            actual_record = actual_by_row.get(row["source_row"], {})
            for field, expected_value in expected_record.items():
                if actual_record.get(field) != expected_value:
                    serialization_mismatches.append({
                        "source_row": row["source_row"], "field": field,
                        "expected": expected_value, "actual": actual_record.get(field),
                    })
        check(
            "serialized cell and QC values",
            not serialization_mismatches,
            {"mismatch_count": 0},
            {
                "mismatch_count": len(serialization_mismatches),
                "examples": serialization_mismatches[:25],
            },
        )

    by_source_row = {record["source_row"]: record["raw"] for record in records}
    bad_raw = []
    for event in events:
        if event["source_column"] == "__row__":
            continue
        original = by_source_row[event["source_row"]][event["source_column"]]
        if original != event["raw_value"]:
            bad_raw.append({"source_row": event["source_row"], "column": event["source_column"]})
    check("audit raw values match input", not bad_raw, [], bad_raw)

    cell_events = [event for event in events if event["target_column"] != "__row__"]
    category_metrics = {
        "audited_cells": None,
        "cells_flagged": "flagged",
        "cells_changed": "changed",
        "missing_cells": "missing",
        "parse_errors": "parse_error",
        "out_of_range_cells": "out_of_range",
        "censored_cells": "censored",
        "format_conversions": "format_conversion",
        "unit_conversions": "unit_conversion",
    }
    for metric, category in category_metrics.items():
        if category is None:
            actual = len(cell_events)
        elif category == "flagged":
            actual = sum(bool(event["qc_codes"]) for event in cell_events)
        elif category == "changed":
            actual = sum(event["changed"] for event in cell_events)
        else:
            actual = sum(category in event["categories"] for event in cell_events)
        check(f"report count: {metric}", report["counts"][metric] == actual, actual, report["counts"][metric])

    for spec in specs:
        target = spec["target"]
        related = [event for event in cell_events if event["target_column"] == target]
        field_report = report["by_column"][target]
        field_checks = {
            "missing_cells": sum("missing" in event["categories"] for event in related),
            "changed_cells": sum(event["changed"] for event in related),
            "flagged_cells": sum(bool(event["qc_codes"]) for event in related),
            "parse_errors": sum("parse_error" in event["categories"] for event in related),
            "out_of_range": sum("out_of_range" in event["categories"] for event in related),
            "censored": sum("censored" in event["categories"] for event in related),
            "unit_conversions": sum("unit_conversion" in event["categories"] for event in related),
        }
        for metric, actual in field_checks.items():
            check(f"field {target}: {metric}", field_report[metric] == actual, actual, field_report[metric])

    duplicate_events = [event for event in events if "duplicate_group" in event]
    duplicate_actuals = {
        "duplicate_groups": len({event["duplicate_group"] for event in duplicate_events}),
        "duplicate_rows": len(duplicate_events),
        "duplicate_conflict_groups": len({event["duplicate_group"] for event in duplicate_events if event["duplicate_conflict"]}),
        "duplicate_excluded_rows": sum(event["duplicate_excluded"] for event in duplicate_events),
        "duplicate_key_missing_rows": sum("duplicate_key_missing" in event["qc_codes"] for event in events),
    }
    for metric, actual in duplicate_actuals.items():
        check(f"report count: {metric}", report["counts"][metric] == actual, actual, report["counts"][metric])

    check(
        "row accounting",
        report["counts"]["input_rows"] == report["counts"]["cleaned_rows"] + report["counts"]["excluded_rows"],
        report["counts"]["input_rows"],
        report["counts"]["cleaned_rows"] + report["counts"]["excluded_rows"],
    )
    check(
        "exclusion accounting",
        report["counts"]["excluded_rows"] == sum(row["exclude"] for row in rows),
        sum(row["exclude"] for row in rows),
        report["counts"]["excluded_rows"],
    )
    return {"all_passed": all(item["passed"] for item in checks), "checks": checks}


def run(args):
    started = utc_now()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    input_path = Path(args.input)
    rules_path = Path(args.rules)
    input_hash_before = sha256_path(input_path)
    run_log = [{
        "timestamp": started,
        "event": "run_started",
        "case_id": args.case_id,
        "pipeline_version": VERSION,
        "input_sha256": input_hash_before,
    }]
    rules = read_json(rules_path)
    if rules.get("schema_version") != "1.0":
        raise CleaningError("rules.schema_version must be '1.0'")
    decimal_precision = rules.get("decimal_precision", 50)
    if not isinstance(decimal_precision, int) or not 16 <= decimal_precision <= 1000:
        raise CleaningError("decimal_precision must be an integer from 16 to 1000")

    raw_specs = rules.get("columns")
    if isinstance(raw_specs, dict):
        expected_columns = list(raw_specs)
    elif isinstance(raw_specs, list):
        expected_columns = [spec.get("source", spec.get("name")) for spec in raw_specs]
    else:
        raise CleaningError("rules.columns is required")
    parsed = decode_and_parse(input_path, rules.get("input", {}), expected_columns)
    run_log.append({
        "timestamp": utc_now(),
        "event": "input_validated",
        "encoding": parsed["encoding"],
        "equivalent_encodings": parsed["equivalent_encodings"],
        "delimiter": parsed["delimiter"],
        "headers": parsed["headers"],
    })
    specs, unmapped = normalize_column_specs(rules, parsed["headers"])
    records, row_warnings, blank_rows = make_records(parsed, rules.get("input", {}))
    rows, events = process_rows(records, specs, decimal_precision)
    duplicate_stats, duplicate_uncertainties = apply_duplicate_policy(rows, events, rules, specs, args.case_id)
    run_log.append({
        "timestamp": utc_now(),
        "event": "cleaning_rules_applied",
        "input_rows": len(records),
        "cell_and_row_events": len(events),
        "duplicate_groups": duplicate_stats["duplicate_groups"],
    })

    for event in events:
        event["case_id"] = args.case_id

    output_cfg = rules.get("output", {})
    header = output_header(specs, output_cfg)
    kept_records = [output_record(row, specs, output_cfg, False) for row in rows if not row["exclude"]]
    excluded_records = [output_record(row, specs, output_cfg, True) for row in rows if row["exclude"]]
    cleaned_path = output_dir / "cleaned.csv"
    excluded_path = output_dir / "excluded_rows.csv"
    write_csv(cleaned_path, header, kept_records)
    write_csv(excluded_path, header, excluded_records)

    audit_path = output_dir / "cell_audit.jsonl"
    write_jsonl(audit_path, events)
    snapshot_path = output_dir / ("raw_snapshot" + input_path.suffix)
    shutil.copyfile(input_path, snapshot_path)
    executed_script_path = output_dir / "executed_clean_table.py"
    if Path(__file__).resolve() != executed_script_path.resolve():
        shutil.copyfile(Path(__file__), executed_script_path)
    resolved_rules = copy.deepcopy(rules)
    resolved_rules["input"] = dict(resolved_rules.get("input", {}))
    resolved_rules["input"]["encoding"] = parsed["encoding"]
    resolved_rules["input"]["delimiter"] = parsed["delimiter"]
    resolved_rules["case_id"] = args.case_id
    write_json(output_dir / "rules.resolved.json", resolved_rules)

    warnings = list(row_warnings)
    if unmapped and rules.get("unmapped_columns", "keep") == "keep":
        warnings.append("Unmapped columns preserved unchanged except configured passthrough behavior: " + ", ".join(unmapped))
    if parsed["decode_failures"]:
        warnings.extend("Rejected encoding candidate: " + failure for failure in parsed["decode_failures"])
    uncertainties = list(rules.get("uncertainties", [])) + duplicate_uncertainties
    unknown_units = sum("unknown_unit" in event["qc_codes"] for event in events)
    if unknown_units:
        uncertainties.append(f"{unknown_units} cells had unmapped units; no numeric conversion was asserted for those cells")
    if not rows:
        status = "empty"
        uncertainties.append("Input table contains a header but no data rows")
    else:
        status = "success_with_flags" if any(event["qc_codes"] for event in events) or any(row["exclude"] for row in rows) else "success"

    report = build_quality_report(
        rows, events, specs, duplicate_stats, status, warnings, uncertainties, blank_rows
    )
    reconciliation = reconcile(
        records, rows, events, specs, report, cleaned_path, excluded_path, output_cfg,
        input_path, snapshot_path, input_hash_before,
    )
    run_log.append({
        "timestamp": utc_now(),
        "event": "reconciliation_completed",
        "all_passed": reconciliation["all_passed"],
        "check_count": len(reconciliation["checks"]),
    })
    if not reconciliation["all_passed"]:
        report["status"] = "error"
        status = "error"
    write_json(output_dir / "reconciliation.json", reconciliation)
    write_json(output_dir / "quality_report.json", report)
    (output_dir / "quality_report.md").write_text(
        markdown_report(report, args.case_id, args.source_id or input_path.name), encoding="utf-8", newline="\n"
    )

    fragment = {
        "case_id": args.case_id,
        "status": status,
        "source_id": args.source_id or input_path.name,
        "cleaned_table": "cleaned.csv",
        "excluded_rows": "excluded_rows.csv",
        "cell_audit": "cell_audit.jsonl",
        "quality_report": "quality_report.json",
        "reconciliation": "reconciliation.json",
        "rules_resolved": "rules.resolved.json",
        "raw_snapshot": snapshot_path.name,
        "executed_code": executed_script_path.name,
        "run_log": "run_log.jsonl",
        "run_metadata": "run_metadata.json",
        "artifact_manifest": "artifact_manifest.json",
        "counts": report["counts"],
        "uncertainties": uncertainties,
        "statistical_imputation_performed": False,
    }
    write_json(output_dir / "cleaning_result.json", fragment)
    metadata = {
        "case_id": args.case_id,
        "status": status,
        "pipeline_version": VERSION,
        "started_at": started,
        "completed_at": utc_now(),
        "python_version": platform.python_version(),
        "dependencies": "Python standard library only",
        "input": {
            "path": str(input_path),
            "bytes": parsed["byte_count"],
            "sha256": input_hash_before,
            "verified_unchanged": sha256_path(input_path) == input_hash_before,
            "encoding": parsed["encoding"],
            "equivalent_encodings": parsed["equivalent_encodings"],
            "delimiter": parsed["delimiter"],
        },
        "rules": {"path": str(rules_path), "sha256": sha256_path(rules_path)},
        "script_sha256": sha256_path(Path(__file__)),
        "executed_code": executed_script_path.name,
        "raw_snapshot": snapshot_path.name,
    }
    write_json(output_dir / "run_metadata.json", metadata)
    run_log.append({
        "timestamp": utc_now(),
        "event": "run_completed",
        "status": status,
        "cleaned_rows": report["counts"]["cleaned_rows"],
        "excluded_rows": report["counts"]["excluded_rows"],
    })
    write_jsonl(output_dir / "run_log.jsonl", run_log)

    artifact_names = [
        snapshot_path.name, "rules.resolved.json", "cleaned.csv", "excluded_rows.csv",
        "cell_audit.jsonl", "quality_report.json", "quality_report.md",
        "reconciliation.json", "cleaning_result.json", "run_metadata.json",
        "run_log.jsonl", executed_script_path.name,
    ]
    manifest = {
        "case_id": args.case_id,
        "algorithm": "sha256",
        "artifacts": [
            {"path": name, "bytes": (output_dir / name).stat().st_size, "sha256": sha256_path(output_dir / name)}
            for name in artifact_names
        ],
    }
    write_json(output_dir / "artifact_manifest.json", manifest)
    print(json.dumps({"status": status, "case_id": args.case_id, "counts": report["counts"], "reconciliation_passed": reconciliation["all_passed"]}, ensure_ascii=False))
    return 0 if reconciliation["all_passed"] else 3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Delimited source table; never modified")
    parser.add_argument("--rules", required=True, help="Case-specific UTF-8 JSON rules")
    parser.add_argument("--output-dir", required=True, help="Directory for generated evidence and tables")
    parser.add_argument("--case-id", required=True, help="Exact case_id from /input/case.json")
    parser.add_argument("--source-id", help="Source identifier; defaults to input filename")
    args = parser.parse_args()
    try:
        return run(args)
    except Exception as exc:
        output_dir = Path(args.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        failure = {
            "case_id": args.case_id,
            "status": "failure",
            "error_type": type(exc).__name__,
            "message": str(exc),
            "input_not_modified": True,
            "limits": "Pipeline stopped at the reported error; no successful cleaning is claimed.",
        }
        write_json(output_dir / "failure.json", failure)
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

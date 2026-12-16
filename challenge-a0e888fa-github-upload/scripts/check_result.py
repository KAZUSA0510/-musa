#!/usr/bin/env python3
"""Validate case identity, output_contract coverage, and artifact references.

This checker validates structure and file integrity, not scientific correctness.
It deliberately does not synthesize missing result fields.
"""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

VERSION = "1.0.0"
CONTRACT_METADATA = {
    "type", "title", "description", "required", "required_fields", "properties",
    "fields", "additionalProperties", "$schema", "definitions", "$defs", "examples",
}
PATH_KEYS = {
    "path", "file", "cleaned_table", "excluded_rows", "cell_audit", "quality_report",
    "reconciliation", "raw_snapshot", "rules", "code_path", "query_path", "chart_path",
    "preview_path", "sql_path", "figure_path", "artifact_path", "rules_resolved",
    "executed_code", "run_log", "run_metadata", "artifact_manifest", "input_manifest",
}


def reject_constant(value):
    raise ValueError(f"Non-finite JSON constant is forbidden: {value}")


def load_json(path):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle, parse_constant=reject_constant)


def sha256_path(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def field_map(contract):
    """Return {field_name: specification}; an empty map means unsupported contract."""
    if isinstance(contract, list):
        fields = {}
        for item in contract:
            if isinstance(item, str):
                fields[item] = {}
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                fields[item["name"]] = item
            else:
                return {}
        return fields
    if not isinstance(contract, dict):
        return {}
    if isinstance(contract.get("properties"), dict):
        return dict(contract["properties"])
    if "fields" in contract:
        fields = contract["fields"]
        if isinstance(fields, dict):
            return dict(fields)
        if isinstance(fields, list):
            return field_map(fields)
        return {}
    if isinstance(contract.get("required_fields"), list):
        return {name: {} for name in contract["required_fields"] if isinstance(name, str)}
    direct = {key: value for key, value in contract.items() if key not in CONTRACT_METADATA}
    if direct and all(isinstance(key, str) for key in direct):
        return direct
    return {}


def expected_types(spec):
    if not isinstance(spec, dict):
        return []
    value = spec.get("type", spec.get("value_type"))
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def type_matches(value, expected):
    if expected == "null":
        return value is None
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return True


def validate_typed_fields(result, fields, prefix=""):
    errors = []
    for name, spec in fields.items():
        full_name = f"{prefix}{name}"
        if name not in result:
            errors.append({"kind": "missing_contract_field", "field": full_name})
            continue
        value = result[name]
        types = expected_types(spec)
        if types and not any(type_matches(value, expected) for expected in types):
            errors.append({
                "kind": "contract_type_mismatch",
                "field": full_name,
                "expected": types,
                "actual_type": type(value).__name__,
            })
        if isinstance(value, dict) and isinstance(spec, dict) and isinstance(spec.get("properties"), dict):
            nested = dict(spec["properties"])
            errors.extend(validate_typed_fields(value, nested, prefix=full_name + "."))
    return errors


def looks_like_path(value):
    if not isinstance(value, str) or not value or "://" in value or "\n" in value:
        return False
    suffixes = (".csv", ".json", ".jsonl", ".md", ".txt", ".py", ".sql", ".png", ".pdf", ".svg", ".tsv")
    return value.startswith(("/app/output/", "./", "../")) or value.lower().endswith(suffixes)


def resolve_reference(reference, output_root):
    path = Path(reference)
    if not path.is_absolute():
        path = output_root / path
    try:
        path.resolve().relative_to(output_root.resolve())
    except ValueError:
        return path, "reference resolves outside the output directory"
    return path, None


def check_references(value, output_root, location="result"):
    problems = []
    if isinstance(value, dict):
        if "path" in value and isinstance(value["path"], str):
            reference = value["path"]
            path, outside = resolve_reference(reference, output_root)
            if outside:
                problems.append({"kind": "artifact_outside_output", "field": location + ".path", "path": reference})
            elif not path.is_file():
                problems.append({"kind": "missing_artifact", "field": location + ".path", "path": reference})
            else:
                if isinstance(value.get("sha256"), str):
                    actual = sha256_path(path)
                    if actual != value["sha256"]:
                        problems.append({
                            "kind": "artifact_hash_mismatch", "field": location + ".path",
                            "path": reference, "expected": value["sha256"], "actual": actual,
                        })
                if isinstance(value.get("bytes"), int) and path.stat().st_size != value["bytes"]:
                    problems.append({
                        "kind": "artifact_size_mismatch", "field": location + ".path",
                        "path": reference, "expected": value["bytes"], "actual": path.stat().st_size,
                    })
        for key, item in value.items():
            child = f"{location}.{key}"
            if key != "path" and isinstance(item, str) and (key in PATH_KEYS or key.endswith(("_path", "_file"))) and looks_like_path(item):
                path, outside = resolve_reference(item, output_root)
                if outside:
                    problems.append({"kind": "artifact_outside_output", "field": child, "path": item})
                elif not path.is_file():
                    problems.append({"kind": "missing_artifact", "field": child, "path": item})
            if isinstance(item, (dict, list)):
                problems.extend(check_references(item, output_root, child))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            problems.extend(check_references(item, output_root, f"{location}[{index}]"))
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, help="Original /input/case.json")
    parser.add_argument("--result", required=True, help="Final /app/output/result.json")
    parser.add_argument("--output-root", required=True, help="Artifact root, normally /app/output")
    parser.add_argument("--report", help="Optional path for machine-readable validation report")
    args = parser.parse_args()

    problems = []
    try:
        case = load_json(args.case)
        result = load_json(args.result)
    except Exception as exc:
        report = {
            "status": "failure",
            "checker_version": VERSION,
            "problems": [{"kind": "json_read_error", "message": str(exc)}],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.report:
            Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 2

    output_root = Path(args.output_root)
    if not isinstance(case, dict) or not isinstance(result, dict):
        problems.append({"kind": "top_level_type", "message": "case.json and result.json must be objects"})
        fields = {}
    else:
        if "case_id" not in case:
            problems.append({"kind": "case_id_absent_from_input"})
        if result.get("case_id") != case.get("case_id"):
            problems.append({
                "kind": "case_id_mismatch", "expected": case.get("case_id"), "actual": result.get("case_id")
            })
        if "output_contract" not in case:
            problems.append({"kind": "output_contract_absent_from_input"})
            fields = {}
        else:
            fields = field_map(case["output_contract"])
            if not fields:
                problems.append({
                    "kind": "unsupported_output_contract",
                    "message": "Automatic extraction found no fields; inspect the original contract manually before submission.",
                })
            else:
                problems.extend(validate_typed_fields(result, fields))

    if isinstance(result, dict):
        problems.extend(check_references(result, output_root))

    reconciliation_path = output_root / "reconciliation.json"
    if reconciliation_path.is_file():
        try:
            reconciliation = load_json(reconciliation_path)
            if reconciliation.get("all_passed") is not True:
                problems.append({"kind": "reconciliation_failed", "path": str(reconciliation_path)})
        except Exception as exc:
            problems.append({"kind": "reconciliation_read_error", "message": str(exc)})

    report = {
        "status": "passed" if not problems else "failure",
        "checker_version": VERSION,
        "case_id": case.get("case_id") if isinstance(case, dict) else None,
        "contract_fields_checked": sorted(fields),
        "problem_count": len(problems),
        "problems": problems,
        "scope": "Structure, case identity, JSON types, references, hashes, and available reconciliation; scientific correctness requires source review.",
    }
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())

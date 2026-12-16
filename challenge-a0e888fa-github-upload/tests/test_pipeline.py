import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
CLEAN_SCRIPT = SKILL_ROOT / "scripts" / "clean_table.py"
CHECK_SCRIPT = SKILL_ROOT / "scripts" / "check_result.py"


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="scientific-cleaning-tests-")
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def run_clean(self, name, input_text, rules, expected_returncode=0, case_id=None, input_bytes=None):
        case_dir = self.root / name
        case_dir.mkdir()
        input_path = case_dir / "input.csv"
        rules_path = case_dir / "rules.json"
        output_dir = case_dir / "output"
        if input_bytes is None:
            input_path.write_text(input_text, encoding="utf-8")
        else:
            input_path.write_bytes(input_bytes)
        rules_path.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
        process = subprocess.run(
            [
                sys.executable, str(CLEAN_SCRIPT), "--input", str(input_path),
                "--rules", str(rules_path), "--output-dir", str(output_dir),
                "--case-id", case_id or name, "--source-id", "synthetic-regression",
            ],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(
            process.returncode, expected_returncode,
            msg=f"stdout:\n{process.stdout}\nstderr:\n{process.stderr}",
        )
        return output_dir, process, input_path

    @staticmethod
    def read_json(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    @staticmethod
    def read_csv(path):
        with Path(path).open("r", encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    @staticmethod
    def base_rules(columns, duplicate_policy=None):
        rules = {
            "schema_version": "1.0",
            "decimal_precision": 50,
            "input": {"encoding": "utf-8-sig", "delimiter": ","},
            "unmapped_columns": "keep",
            "columns": columns,
        }
        if duplicate_policy:
            rules["duplicate_policy"] = duplicate_policy
        return rules

    def test_minimal_example_zero_missing_duplicates_and_determinism(self):
        input_text = (SKILL_ROOT / "examples" / "synthetic" / "input.csv").read_text(encoding="utf-8")
        rules = self.read_json(SKILL_ROOT / "examples" / "synthetic" / "rules.json")
        output, process, _ = self.run_clean("minimal", input_text, rules)
        status = json.loads(process.stdout)
        self.assertEqual(status["status"], "success_with_flags")
        self.assertTrue(status["reconciliation_passed"])
        report = self.read_json(output / "quality_report.json")
        self.assertEqual(report["counts"]["input_rows"], 4)
        self.assertEqual(report["counts"]["missing_cells"], 1)
        self.assertEqual(report["counts"]["duplicate_groups"], 1)
        self.assertEqual(report["counts"]["duplicate_excluded_rows"], 0)
        self.assertFalse(report["policy"]["statistical_imputation_performed"])
        self.assertFalse(report["policy"]["undeclared_rule_actions_performed"])
        rows = self.read_csv(output / "cleaned.csv")
        self.assertEqual(rows[1]["mean_mg_L"], "0")
        self.assertEqual(rows[1]["mean_mg_L__qc"], "ok")
        self.assertEqual(rows[2]["mean_mg_L"], "")
        self.assertEqual(rows[2]["mean_mg_L__qc"], "not_detected")
        events = [json.loads(line) for line in (output / "cell_audit.jsonl").read_text(encoding="utf-8").splitlines()]
        zero_event = next(event for event in events if event["source_row"] == 3 and event["target_column"] == "mean_mg_L")
        self.assertEqual(zero_event["status"], "processed")
        self.assertFalse(zero_event["changed"])
        self.assertTrue(zero_event["reasons"])
        reconciliation = self.read_json(output / "reconciliation.json")
        self.assertTrue(reconciliation["all_passed"])
        self.assertGreaterEqual(len(reconciliation["checks"]), 20)
        self.assertTrue((output / "executed_clean_table.py").is_file())
        log_events = [json.loads(line)["event"] for line in (output / "run_log.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(log_events, ["run_started", "input_validated", "cleaning_rules_applied", "reconciliation_completed", "run_completed"])

        second_output, _, _ = self.run_clean("minimal-second", input_text, rules, case_id="minimal")
        for filename in ["cleaned.csv", "excluded_rows.csv", "cell_audit.jsonl", "quality_report.json"]:
            self.assertEqual((output / filename).read_bytes(), (second_output / filename).read_bytes())
        manifest = self.read_json(output / "artifact_manifest.json")
        for artifact in manifest["artifacts"]:
            digest = hashlib.sha256((output / artifact["path"]).read_bytes()).hexdigest()
            self.assertEqual(digest, artifact["sha256"])

    def test_censored_threshold_and_exact_decimal_conversion(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
            {
                "source": "value", "target": "value_mg_L", "type": "decimal",
                "allow_censored": True,
                "unit": {
                    "source_from_column": "unit", "target": "mg/L",
                    "factors": {"g/L": "1000", "mg/L": "1"},
                    "on_unknown_unit": "null",
                },
            },
        ])
        output, _, _ = self.run_clean(
            "censored", "id,value,unit\nA,<0.010,g/L\nB,1.2345,g/L\nC,2.50,mg/L\n", rules
        )
        rows = self.read_csv(output / "cleaned.csv")
        self.assertEqual(rows[0]["value_mg_L"], "")
        self.assertEqual(rows[0]["value_mg_L__qc"], "censored")
        self.assertEqual(Decimal(rows[1]["value_mg_L"]), Decimal("1234.5000"))
        self.assertEqual(rows[2]["value_mg_L"], "2.50")
        events = [json.loads(line) for line in (output / "cell_audit.jsonl").read_text(encoding="utf-8").splitlines()]
        censored = next(event for event in events if "censored" in event["categories"])
        self.assertEqual(censored["qualifier"], "<")
        self.assertEqual(censored["threshold_raw"], "0.010")
        self.assertEqual(censored["threshold_cleaned"], "10.000")
        self.assertEqual(self.read_json(output / "quality_report.json")["counts"]["censored_cells"], 1)

    def test_unknown_unit_is_not_guessed(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
            {
                "source": "value", "target": "value_mg_L", "type": "decimal",
                "unit": {
                    "source_from_column": "unit", "target": "mg/L",
                    "factors": {"mg/L": "1"}, "on_unknown_unit": "null",
                },
            },
        ])
        output, _, _ = self.run_clean("units", "id,value,unit\nA,1.2,unknown\nB,2,mg/L\n", rules)
        rows = self.read_csv(output / "cleaned.csv")
        self.assertEqual(rows[0]["value_mg_L"], "")
        self.assertEqual(rows[0]["value_mg_L__qc"], "unknown_unit")
        self.assertEqual(rows[1]["value_mg_L"], "2")
        report = self.read_json(output / "quality_report.json")
        self.assertIn("1 cells had unmapped units", report["uncertainties"][0])

    def test_conflicting_duplicates_are_preserved_in_exclusions(self):
        rules = self.base_rules(
            [
                {"source": "study", "target": "study", "type": "string"},
                {"source": "group", "target": "group", "type": "string"},
                {"source": "value", "target": "value", "type": "decimal"},
            ],
            {"keys": ["study", "group"], "action": "keep_first"},
        )
        output, _, _ = self.run_clean(
            "duplicates", "study,group,value\nS1,G1,1.0\nS1,G1,2.0\nS2,G2,3.0\n", rules
        )
        kept = self.read_csv(output / "cleaned.csv")
        excluded = self.read_csv(output / "excluded_rows.csv")
        self.assertEqual(len(kept), 2)
        self.assertEqual(len(excluded), 1)
        self.assertEqual(excluded[0]["value"], "2.0")
        self.assertIn("duplicate_excluded", excluded[0]["row_qc"])
        counts = self.read_json(output / "quality_report.json")["counts"]
        self.assertEqual(counts["duplicate_conflict_groups"], 1)
        self.assertEqual(counts["duplicate_excluded_rows"], 1)
        self.assertEqual(counts["input_rows"], counts["cleaned_rows"] + counts["excluded_rows"])

    def test_parse_and_range_failures_do_not_turn_zero_into_missing(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
            {
                "source": "value", "target": "value", "type": "decimal",
                "on_parse_error": "null",
                "valid_range": {"min": "0", "action": "null"},
            },
        ])
        output, _, _ = self.run_clean("problems", "id,value\nA,bad\nB,-1\nC,0\n", rules)
        rows = self.read_csv(output / "cleaned.csv")
        self.assertEqual(rows[0]["value__qc"], "parse_error")
        self.assertEqual(rows[1]["value__qc"], "out_of_range")
        self.assertEqual(rows[2]["value"], "0")
        self.assertEqual(rows[2]["value__qc"], "ok")
        counts = self.read_json(output / "quality_report.json")["counts"]
        self.assertEqual(counts["parse_errors"], 1)
        self.assertEqual(counts["out_of_range_cells"], 1)
        self.assertEqual(counts["missing_cells"], 0)

    def test_numeric_zero_missing_token_is_rejected_without_input_change(self):
        rules = self.base_rules([
            {"source": "value", "target": "value", "type": "decimal", "missing_tokens": {"0": "missing"}},
        ])
        output, _, input_path = self.run_clean(
            "zero-sentinel", "value\n0\n", rules, expected_returncode=2
        )
        self.assertEqual(input_path.read_text(encoding="utf-8"), "value\n0\n")
        failure = self.read_json(output / "failure.json")
        self.assertEqual(failure["status"], "failure")
        self.assertIn("true zero", failure["message"])

    def test_empty_table_has_explicit_status_and_valid_reconciliation(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
        ])
        output, process, _ = self.run_clean("empty", "id\n", rules)
        self.assertEqual(json.loads(process.stdout)["status"], "empty")
        self.assertEqual(self.read_json(output / "quality_report.json")["counts"]["input_rows"], 0)
        self.assertTrue(self.read_json(output / "reconciliation.json")["all_passed"])

    def test_invalid_thousands_grouping_is_not_silently_rewritten(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
            {
                "source": "value", "target": "value", "type": "decimal",
                "numeric": {"thousands_separator": ","}, "on_parse_error": "null",
            },
        ])
        output, _, _ = self.run_clean(
            "grouping", 'id,value\nA,"1,234"\nB,"12,34"\n', rules
        )
        rows = self.read_csv(output / "cleaned.csv")
        self.assertEqual(rows[0]["value"], "1234")
        self.assertEqual(rows[1]["value"], "")
        self.assertEqual(rows[1]["value__qc"], "parse_error")
        events = [json.loads(line) for line in (output / "cell_audit.jsonl").read_text(encoding="utf-8").splitlines()]
        invalid = next(event for event in events if event["source_row"] == 3 and event["target_column"] == "value")
        self.assertEqual(invalid["raw_value"], "12,34")
        self.assertIn("thousands grouping", invalid["reasons"][0])

    def test_unit_conversion_is_exact_beyond_context_precision(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
            {
                "source": "value", "target": "converted", "type": "decimal",
                "unit": {"source": "source-unit", "target": "target-unit", "factor": "1e-20"},
            },
        ])
        rules["decimal_precision"] = 16
        raw_value = "1234567890123456789012345678901234567890"
        output, _, _ = self.run_clean("precision", f"id,value\nA,{raw_value}\n", rules)
        converted = self.read_csv(output / "cleaned.csv")[0]["converted"]
        self.assertEqual(converted, "12345678901234567890.12345678901234567890")

    def test_auto_encoding_ambiguity_requires_explicit_declaration(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
            {"source": "value", "target": "value", "type": "string"},
        ])
        rules["input"]["encoding"] = "auto"
        output, _, _ = self.run_clean(
            "ambiguous-encoding", None, rules, expected_returncode=2,
            input_bytes=b"id,value\nA,\xa1\xa1\n",
        )
        failure = self.read_json(output / "failure.json")
        self.assertEqual(failure["status"], "failure")
        self.assertIn("Ambiguous automatic decoding", failure["message"])

    def test_utf16_auto_encoding_uses_expected_headers(self):
        rules = self.base_rules([
            {"source": "id", "target": "id", "type": "string"},
            {"source": "value", "target": "value", "type": "decimal"},
        ])
        rules["input"]["encoding"] = "auto"
        output, _, _ = self.run_clean(
            "utf16", None, rules, input_bytes="id,value\nA,1.20\n".encode("utf-16")
        )
        self.assertEqual(self.read_csv(output / "cleaned.csv")[0]["value"], "1.20")
        metadata = self.read_json(output / "run_metadata.json")
        self.assertEqual(metadata["input"]["encoding"], "utf-16")
        self.assertTrue(metadata["input"]["verified_unchanged"])

    def test_contract_checker_detects_then_accepts_repaired_result(self):
        case_dir = self.root / "contract"
        case_dir.mkdir()
        output = case_dir / "output"
        output.mkdir()
        case = {
            "case_id": "contract",
            "output_contract": {
                "type": "object",
                "properties": {
                    "case_id": {"type": "string"},
                    "status": {"type": "string"},
                    "cleaned_table": {"type": "string"},
                    "quality_report": {"type": "string"},
                    "statistics": {"type": "object"},
                },
            },
        }
        case_path = case_dir / "case.json"
        result_path = output / "result.json"
        case_path.write_text(json.dumps(case), encoding="utf-8")
        result_path.write_text(json.dumps({
            "case_id": "contract", "status": "partial",
            "cleaned_table": "absent.csv", "statistics": {},
        }), encoding="utf-8")

        def check():
            return subprocess.run(
                [
                    sys.executable, str(CHECK_SCRIPT), "--case", str(case_path),
                    "--result", str(result_path), "--output-root", str(output),
                ],
                text=True, capture_output=True, check=False,
            )

        failed = check()
        self.assertEqual(failed.returncode, 1)
        failure_report = json.loads(failed.stdout)
        kinds = {problem["kind"] for problem in failure_report["problems"]}
        self.assertIn("missing_contract_field", kinds)
        self.assertIn("missing_artifact", kinds)

        (output / "cleaned.csv").write_text("id\nA\n", encoding="utf-8")
        (output / "quality_report.json").write_text("{}\n", encoding="utf-8")
        result_path.write_text(json.dumps({
            "case_id": "contract", "status": "partial", "cleaned_table": "cleaned.csv",
            "quality_report": "quality_report.json", "statistics": {},
        }), encoding="utf-8")
        passed = check()
        self.assertEqual(passed.returncode, 0, msg=passed.stdout + passed.stderr)
        self.assertEqual(json.loads(passed.stdout)["status"], "passed")


if __name__ == "__main__":
    unittest.main()

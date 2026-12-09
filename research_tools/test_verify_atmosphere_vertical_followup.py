"""Focused archived-reanalysis tests using small synthetic, solver-free evidence."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

from . import atmosphere_vertical_followup as base
from . import test_atmosphere_vertical_followup as fixtures
from . import verify_atmosphere_vertical_followup as audit


class ArchivedVerificationTests(unittest.TestCase):
    # Reuse setup helpers, not its execution-path test methods.
    result = fixtures.FrozenFollowupTests.result
    checkpoint = fixtures.FrozenFollowupTests.checkpoint
    replace_plan = fixtures.FrozenFollowupTests.replace_plan

    def setUp(self):
        fixtures.FrozenFollowupTests.setUp(self)
        raw = base.encoded({"result": self.result()})
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("baseline.json", raw)
        payload = stream.getvalue()
        archive_record = {"path": "study.zip", "bytes": len(payload), "sha256": base.sha(payload)}
        part = {"path": "study.zip.part001", "bytes": len(payload), "sha256": base.sha(payload)}
        (self.history / part["path"]).write_bytes(payload)
        (self.history / "archive-manifest.json").write_bytes(base.encoded({
            "schema": "keum.v22-height-study-archive.v1", "archive": archive_record,
            "members": {"baseline.json": {"bytes": len(raw), "sha256": base.sha(raw)}}}))
        (self.history / "archive-parts.json").write_bytes(base.encoded({
            "schema": "keum.archive-parts.v1", "archive": archive_record, "parts": [part]}))
        for name in ("archive-manifest.json", "archive-parts.json"):
            self.plan["historical_input_sha256"][name] = base.sha((self.history / name).read_bytes())
        self.replace_plan(self.plan)
        self.archive = self.directory / "executed-analysis-sources"
        for name in self.plan["analysis_sources"]:
            target = self.archive / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((base.ROOT / name).read_bytes())
        for name in self.plan["tasks"]:
            self.checkpoint(name)
        self.original = base.analyze(self.directory)

    def _save_report(self, report):
        (self.directory / "report.json").write_bytes(base.encoded(report))

    def _forbid_execution(self):
        for name in ("read_plan", "prepare", "execute_task", "analyze"):
            context = patch.object(base, name, side_effect=AssertionError("Execution fallback forbidden: " + name))
            context.start()
            self.addCleanup(context.stop)

    def test_complete_reanalysis_uses_no_solver_fallback_and_preserves_negative_gate(self):
        before = {p.relative_to(self.directory): p.read_bytes()
                  for p in self.directory.rglob("*") if p.is_file()}
        self._forbid_execution()
        report = audit.verify(self.directory)
        self.assertTrue(report["verification_passed"])
        self.assertEqual(report["verified_results"], 11)
        self.assertEqual(report["new_solver_calls"], 0)
        self.assertFalse(report["archived_code_executed"])
        self.assertFalse(report["observational_validation"])
        self.assertFalse(report["recomputed_scientific_fields"]["coarse_relative_sensitivity_gate_passed"])
        self.assertEqual(report["recomputed_scientific_fields"]["conservative_height_analysis"],
                         self.original["conservative_height_analysis"])
        self.assertEqual(report["original_report_sha256"], base.sha(before[Path("report.json")]))
        self.assertEqual(report["verification_sha256"], base.canonical({
            key: value for key, value in report.items() if key != "verification_sha256"}))
        after = {p.relative_to(self.directory): p.read_bytes()
                 for p in self.directory.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.forbidden_solver.assert_not_called()

    def test_different_archived_reader_is_bytes_only_and_not_executed(self):
        # This source would immediately fail if imported or executed. Its hash
        # represents an older synthetic execution, not the current reader.
        name = audit.ARCHIVED_SOURCES[0]
        archived = b'raise AssertionError("ARCHIVED PYTHON MUST NEVER EXECUTE")\n'
        (self.archive / name).write_bytes(archived)
        self.plan["analysis_sources"][name] = base.sha(archived)
        self.replace_plan(self.plan)
        for task in self.plan["tasks"]:
            self.checkpoint(task)
        self.original["plan_sha256"] = self.plan["plan_sha256"]
        self._save_report(self.original)
        with self.assertRaisesRegex(ValueError, "runner or analysis implementation changed"):
            base.read_plan(self.directory)
        self._forbid_execution()
        report = audit.verify(self.directory)
        self.assertEqual(report["executed_analysis_sources"][name], base.sha(archived))
        self.assertNotEqual(report["executed_analysis_sources"][name],
                            report["current_analysis_and_reader_sources"][name])
        self.assertFalse(report["archived_code_executed"])
        self.forbidden_solver.assert_not_called()

    def test_plan_digest_and_rehashed_task_inventory_parameters_or_policy_fail(self):
        cases = (
            (lambda p: p.update(scope="changed without rehash"), False, "plan identity or digest"),
            (lambda p: p["tasks"].pop("tight_r8_dt5"), True, "eleven declared tasks"),
            (lambda p: p["tasks"]["legacy_r1"].update(solar_scale=2.0), True, "eleven declared tasks"),
            (lambda p: p["policy"].update(coarse_relative_sensitivity_tolerance=0.1), True, "diagnostic policy"),
        )
        for mutation, rehash, message in cases:
            with self.subTest(message=message):
                plan = deepcopy(self.plan)
                mutation(plan)
                self.replace_plan(plan, rehash=rehash)
                with self.assertRaisesRegex(ValueError, message):
                    audit.verify(self.directory)
        self.forbidden_solver.assert_not_called()

    def test_changed_historical_input_is_rejected(self):
        (self.history / "convergence.json").write_bytes(b'{"changed":true}\n')
        with self.assertRaisesRegex(ValueError, "Historical input changed"):
            audit.verify(self.directory)

    def test_missing_or_changed_archived_source_is_rejected(self):
        path = self.archive / audit.ARCHIVED_SOURCES[0]
        path.write_text("changed archive bytes\n")
        with self.assertRaisesRegex(ValueError, "Archived analysis source changed"):
            audit.verify(self.directory)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "Evidence file is missing"):
            audit.verify(self.directory)

    def test_traversal_and_extra_archived_files_are_rejected(self):
        plan = deepcopy(self.plan)
        digest = plan["analysis_sources"].pop(audit.ARCHIVED_SOURCES[0])
        plan["analysis_sources"]["../escape.py"] = digest
        self.replace_plan(plan)
        with self.assertRaisesRegex(ValueError, "analysis-source inventory.*whitelist"):
            audit.verify(self.directory)
        self.replace_plan(self.plan)
        (self.archive / "extra.py").write_text("# unexpected, never executed\n")
        with self.assertRaisesRegex(ValueError, "Unexpected file in archived analysis sources"):
            audit.verify(self.directory)

    def test_archived_file_symlink_is_rejected_even_with_matching_bytes(self):
        path = self.archive / audit.ARCHIVED_SOURCES[0]
        outside = self.root / "matching-source.py"
        outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "Symlink evidence path"):
            audit.verify(self.directory)

    def test_changed_current_physics_or_convergence_implementation_is_rejected(self):
        with patch.object(base.coupled, "source_binding", return_value={}):
            with self.assertRaisesRegex(ValueError, "current implementation"):
                audit.verify(self.directory)
        changed = audit.current_analysis_sources()
        changed[audit.ARCHIVED_SOURCES[1]] = "0" * 64
        with patch.object(audit, "current_analysis_sources", return_value=changed):
            with self.assertRaisesRegex(ValueError, "convergence/parser algorithm differs"):
                audit.verify(self.directory)

    def test_redundant_receipt_source_digest_is_checked_by_auditor(self):
        path = self.directory / "receipts/legacy_r1.json"
        receipt = json.loads(path.read_bytes())
        receipt["source_binding_sha256"] = "0" * 64
        path.write_bytes(base.encoded(receipt))
        with self.assertRaisesRegex(ValueError, "Receipt source_binding_sha256 differs"):
            audit.verify(self.directory)
        self.forbidden_solver.assert_not_called()

    def test_missing_result_does_not_trigger_recomputation(self):
        (self.directory / "results/tight_r8_dt5.json.gz").unlink()
        self._forbid_execution()
        with self.assertRaisesRegex(ValueError, "Evidence file is missing"):
            audit.verify(self.directory)
        self.forbidden_solver.assert_not_called()

    def test_tampered_scientific_report_is_rejected_field_by_field(self):
        mutations = (
            lambda r: r["summaries"]["legacy_r1"]["metrics"].update(O3_column_m2=0),
            lambda r: r["conservative_height_analysis"]["O3_column_m2"].update(conditional_convergence_gate_passed=False),
            lambda r: r.update(coarse_relative_sensitivity_gate_passed=True),
            lambda r: r["time_and_chemistry_controls"]["O3_column_m2"]["controls"][0]["absolute_changes"].update(combined_baseline_to_dt5_tight_rtol=99),
            lambda r: r["initial_column_relative_spread"].update(O3=0),
            lambda r: r["legacy_parity"].update(identical=False),
            lambda r: r.update(new_coupled_runs=1),
        )
        for index, mutation in enumerate(mutations):
            with self.subTest(mutation=index):
                report = deepcopy(self.original)
                mutation(report)
                self._save_report(report)
                with self.assertRaisesRegex(ValueError, "Original report differs from independently recomputed fields"):
                    audit.verify(self.directory)

    def test_changed_evidence_during_verification_is_rejected(self):
        original_loader = base.load_task
        changed = False

        def mutate_after_load(directory, plan, name):
            nonlocal changed
            result = original_loader(directory, plan, name)
            if not changed:
                changed = True
                (self.history / "convergence.json").write_bytes(b'{"changed_during_audit":true}\n')
            return result

        with patch.object(base, "load_task", side_effect=mutate_after_load):
            with self.assertRaisesRegex(ValueError, "Evidence changed during reanalysis"):
                audit.verify(self.directory)

    def test_cli_writes_separate_report_exclusively_and_check_only_does_not_write(self):
        original_bytes = (self.directory / "report.json").read_bytes()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(audit.main(["--directory", str(self.directory)]), 0)
        output = self.directory / "verification-reanalysis.json"
        before = output.read_bytes()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(audit.main(["--directory", str(self.directory), "--check-only"]), 0)
        self.assertEqual(output.read_bytes(), before)
        self.assertEqual((self.directory / "report.json").read_bytes(), original_bytes)
        with self.assertRaises(FileExistsError), redirect_stdout(io.StringIO()):
            audit.main(["--directory", str(self.directory)])
        self.forbidden_solver.assert_not_called()


if __name__ == "__main__":
    unittest.main()

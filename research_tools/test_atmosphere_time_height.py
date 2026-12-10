"""Independent continuation-provenance regressions using tiny arithmetic fixtures.

No atmospheric solver is run. Existing archive-validation fixtures provide real
hashes, raw fields and the production artifact validator; they are not physical
evidence. The new campaign must fail closed on changed or incomplete evidence.
"""
from contextlib import redirect_stdout
from copy import deepcopy
import gzip
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from . import atmosphere_time_height as campaign
from . import test_verify_atmosphere_vertical_followup as previous_tests
from .test_atmosphere_convergence import synthetic_result


class TimeHeightCampaignTests(unittest.TestCase):
    def setUp(self):
        # Local class avoids registering inherited historical tests a second time.
        class Fixture(previous_tests.ArchivedVerificationTests):
            def result(self, name="legacy_r1"):
                result = super().result(name)
                result["runtime"] = campaign.runtime()
                result["diagnostics"]["chemistry_steps"] = []
                return result

        self.fixture = Fixture()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.previous = self.fixture.directory
        self.directory = self.root / "time-height"
        context = patch.object(campaign, "PREVIOUS", self.previous)
        context.start()
        self.addCleanup(context.stop)
        def arithmetic_grids(config):
            refinement = config.vertical_refinement
            return (campaign.np.array([1000 * index / refinement
                                       for index in range(2 * refinement + 1)]),
                    campaign.np.array([400, 500, 600]))
        grid_patch = patch.object(campaign.base.Experiment, "grids", arithmetic_grids)
        grid_patch.start()
        self.addCleanup(grid_patch.stop)
        self.plan = campaign.prepare(self.directory)
        self.new = campaign.task_name(1, 2.5)
        self.reused = campaign.task_name(4, 20)

    def result(self, name):
        parameters = self.plan["tasks"][name]
        result = synthetic_result(parameters["vertical_refinement"])
        result["parameters"] = deepcopy(parameters)
        result["source_binding"] = deepcopy(self.plan["source_binding"])
        result["runtime"] = deepcopy(self.plan["runtime"])
        layers = len(result["grid"]["z_edges_m"]) - 1
        result["background"] = {"number_density_m3": [2e25] * layers}
        result["diagnostics"].update(chemistry_steps=[], elapsed_wall_s=0.01)
        return result

    def checkpoint(self, name=None, *, result=None):
        name = self.new if name is None else name
        return campaign.save_result(self.directory, self.plan, name,
                                    self.result(name) if result is None else result, 0.02)

    def all_checkpoints(self):
        for name in self.plan["new_tasks"]:
            self.checkpoint(name)

    def save_plan(self, value, *, rehash=True):
        if rehash:
            value["plan_sha256"] = campaign.canonical({k: v for k, v in value.items() if k != "plan_sha256"})
        (self.directory / "plan.json").write_bytes(campaign.encoded(value))

    def save_receipt(self, value, name=None):
        name = self.new if name is None else name
        (self.directory / "receipts" / (name + ".json")).write_bytes(campaign.encoded(value))

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def test_prepare_freezes_six_new_six_reused_and_unchanged_policy(self):
        self.assertEqual(campaign.read_plan(self.directory), self.plan)
        self.assertEqual(len(self.plan["tasks"]), 12)
        self.assertEqual(len(self.plan["new_tasks"]), 6)
        self.assertEqual(len(self.plan["reused_inputs"]), 6)
        self.assertEqual(self.plan["policy"]["original_conditional_policy"], campaign.convergence.POLICY)
        self.assertEqual(self.plan["policy"]["temporal_steps_s"], [20, 10, 5, 2.5])
        self.assertEqual(self.plan["policy"]["height_series_time_steps_s"], [5, 2.5])
        self.assertFalse(self.plan["policy"]["full_multidimensional_convergence_established"])
        self.fixture.forbidden_solver.assert_not_called()

    def test_prepare_requires_empty_directory_and_does_not_replace_plan(self):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "empty evidence directory"):
            campaign.prepare(self.directory)
        self.assertEqual(self.snapshot(), before)

    def test_reused_execution_reads_exact_archive_without_creating_new_result(self):
        before = self.snapshot()
        result, receipt = campaign.load_task(self.directory, self.plan, self.reused)
        self.assertEqual(result["parameters"], self.plan["tasks"][self.reused])
        self.assertEqual(receipt["origin"], "verified_previous_execution")
        resumed = campaign.execute_task(str(self.directory), self.reused)
        self.assertEqual(resumed["status"], "verified_existing")
        self.assertEqual(resumed["origin"], "verified_previous_execution")
        self.assertEqual(self.snapshot(), before)
        self.fixture.forbidden_solver.assert_not_called()

    def test_reused_input_cannot_be_saved_as_new_execution(self):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "archived input as a new calculation"):
            campaign.save_result(self.directory, self.plan, self.reused, self.result(self.reused), 0.01)
        self.assertEqual(self.snapshot(), before)

    def test_completed_new_checkpoint_roundtrip_and_resume_are_read_only(self):
        self.checkpoint()
        before = self.snapshot()
        result, receipt = campaign.load_task(self.directory, self.plan, self.new)
        self.assertEqual(result, self.result(self.new))
        self.assertEqual(receipt["origin"], "new_execution")
        self.assertEqual(campaign.execute_task(str(self.directory), self.new)["status"], "verified_existing")
        self.assertEqual(self.snapshot(), before)
        self.fixture.forbidden_solver.assert_not_called()

    def test_new_mocked_run_is_saved_once_with_frozen_parameters(self):
        with patch.dict("os.environ", self.plan["execution_environment"]):
            with patch.object(campaign.base.coupled, "run_experiment", return_value=self.result(self.new)) as mocked:
                outcome = campaign.execute_task(str(self.directory), self.new)
                self.assertEqual(mocked.call_count, 1)
                self.assertEqual(mocked.call_args.args[0], self.plan["tasks"][self.new])
                self.assertIn("progress", mocked.call_args.kwargs)
        self.assertEqual(outcome["status"], "completed")
        self.assertFalse((self.directory / "locks" / (self.new + ".lock")).exists())
        self.assertEqual(campaign.execute_task(str(self.directory), self.new)["status"], "verified_existing")
        self.fixture.forbidden_solver.assert_not_called()

    def test_wrong_runtime_or_thread_environment_prevents_new_solver(self):
        with patch.object(campaign, "runtime", return_value={"python": "changed", "numpy": "0", "scipy": "0"}):
            with self.assertRaisesRegex(ValueError, "Execution runtime differs"):
                campaign.execute_task(str(self.directory), self.new)
        with patch.dict("os.environ", {"OPENBLAS_NUM_THREADS": "2", "OMP_NUM_THREADS": "1"}):
            with self.assertRaisesRegex(ValueError, "thread environment differs"):
                campaign.execute_task(str(self.directory), self.new)
        self.fixture.forbidden_solver.assert_not_called()

    def test_rehashed_plan_cannot_change_tasks_policy_inventory_or_reuse_mapping(self):
        cases = (
            lambda p: p["tasks"][self.new].update(solar_scale=2),
            lambda p: p["task_sha256"].pop(self.new),
            lambda p: p["new_tasks"].pop(),
            lambda p: p["policy"]["original_conditional_policy"].update(relative_tolerance=0.1),
            lambda p: p["reused_inputs"][self.reused].update(original_task="tight_r8_dt20"),
            lambda p: p["reused_inputs"][self.reused].update(result="../escape.gz"),
            lambda p: p.update(previous_evidence_relative_path="../escape"),
            lambda p: p["previous_input_sha256"].pop("report.json"),
            lambda p: p.update(result_part_bytes=123),
            lambda p: p["execution_environment"].update(OMP_NUM_THREADS="2"),
        )
        for index, mutate in enumerate(cases):
            with self.subTest(case=index):
                value = deepcopy(self.plan)
                mutate(value)
                self.save_plan(value)
                with self.assertRaises(ValueError):
                    campaign.read_plan(self.directory)
        self.save_plan(self.plan)
        self.fixture.forbidden_solver.assert_not_called()

    def test_plan_digest_and_duplicate_json_keys_are_rejected(self):
        value = deepcopy(self.plan)
        value["created_at_utc"] = "changed"
        self.save_plan(value, rehash=False)
        with self.assertRaisesRegex(ValueError, "identity or hash changed"):
            campaign.read_plan(self.directory)
        raw = campaign.encoded(self.plan).decode()
        (self.directory / "plan.json").write_text('{"schema":"duplicate",' + raw[1:])
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            campaign.read_plan(self.directory)

    def test_current_physics_and_analysis_changes_are_rejected_before_solver(self):
        with patch.object(campaign.base.coupled, "source_binding", return_value={}):
            with self.assertRaisesRegex(ValueError, "current implementation"):
                campaign.execute_task(str(self.directory), self.new)
        with patch.object(campaign, "analysis_sources", return_value={}):
            with self.assertRaisesRegex(ValueError, "analysis implementation changed"):
                campaign.execute_task(str(self.directory), self.new)
        self.fixture.forbidden_solver.assert_not_called()

    def test_old_compressed_bytes_cannot_be_replaced_by_equivalent_json(self):
        relative = self.plan["reused_inputs"][self.reused]["result"]
        target = self.previous / relative
        original = target.read_bytes()
        target.write_bytes(gzip.compress(gzip.decompress(original), compresslevel=1, mtime=1))
        with self.assertRaisesRegex(ValueError, "Previous input bytes changed"):
            campaign.read_plan(self.directory)
        with self.assertRaisesRegex(ValueError, "Reused input bytes changed"):
            campaign.load_task(self.directory, self.plan, self.reused)

    def test_old_receipt_and_previous_verification_changes_are_rejected(self):
        target = self.previous / self.plan["reused_inputs"][self.reused]["receipt"]
        original = target.read_bytes()
        value = json.loads(original)
        value["source_binding_sha256"] = "0" * 64
        target.write_bytes(campaign.encoded(value))
        with self.assertRaisesRegex(ValueError, "Previous input bytes changed"):
            campaign.read_plan(self.directory)
        target.write_bytes(original)
        verification = self.directory / "previous-verification.json"
        verification.write_bytes(verification.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "Previous verification bytes changed"):
            campaign.read_plan(self.directory)

    def test_rehashed_previous_verification_stays_anchored_to_inputs_and_plan(self):
        target = self.directory / "previous-verification.json"
        original = json.loads(target.read_bytes())
        mutations = (
            lambda v: v.update(execution_plan_sha256="0" * 64),
            lambda v: v["input_files_sha256"].update({"followup/report.json": "0" * 64}),
            lambda v: v.update(original_report_sha256="0" * 64),
        )
        for mutation in mutations:
            verified = deepcopy(original)
            mutation(verified)
            verified["verification_sha256"] = campaign.canonical({
                k: v for k, v in verified.items() if k != "verification_sha256"})
            raw = campaign.encoded(verified)
            target.write_bytes(raw)
            plan = deepcopy(self.plan)
            plan["previous_audit_sha256"] = campaign.sha(raw)
            plan["previous_verification_sha256"] = verified["verification_sha256"]
            self.save_plan(plan)
            with self.assertRaises(ValueError):
                campaign.read_plan(self.directory)
        self.fixture.forbidden_solver.assert_not_called()

    def test_receipt_identity_hashes_counts_and_summary_are_all_required(self):
        receipt = self.checkpoint()
        cases = {
            "task": self.reused, "status": "running", "origin": "verified_previous_execution",
            "plan_sha256": "0" * 64, "source_binding_sha256": "0" * 64,
            "compressed_sha256": "0" * 64, "result_sha256": "0" * 64,
            "compressed_bytes": receipt["compressed_bytes"] + 1,
            "result_bytes": receipt["result_bytes"] + 1,
            "summary": {}, "elapsed_seconds": -1,
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                self.save_receipt({**receipt, field: value})
                with self.assertRaises(ValueError):
                    campaign.load_task(self.directory, self.plan, self.new)
        self.save_receipt(receipt)

    def test_result_parts_reject_wrong_paths_wrong_bytes_and_extra_parts(self):
        receipt = self.checkpoint()
        changed = deepcopy(receipt)
        changed["parts"][0]["path"] = "../escape"
        self.save_receipt(changed)
        with self.assertRaisesRegex(ValueError, "part path or order"):
            campaign.load_task(self.directory, self.plan, self.new)
        self.save_receipt(receipt)
        target = self.directory / receipt["parts"][0]["path"]
        original = target.read_bytes()
        target.write_bytes(original + b"changed")
        with self.assertRaisesRegex(ValueError, "part bytes changed"):
            campaign.load_task(self.directory, self.plan, self.new)
        target.write_bytes(original)
        extra = self.directory / "results" / (self.new + ".json.gz.part999")
        extra.write_bytes(b"not a recorded part")
        with self.assertRaisesRegex(ValueError, "Unexpected result part inventory"):
            campaign.load_task(self.directory, self.plan, self.new)

    def test_source_archive_and_checkpoint_symlinks_are_rejected(self):
        receipt = self.checkpoint()
        target = self.directory / receipt["parts"][0]["path"]
        outside = self.root / "outside-part"
        outside.write_bytes(target.read_bytes())
        target.unlink()
        target.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "Symlink evidence path"):
            campaign.load_task(self.directory, self.plan, self.new)
        archive_name = next(iter(self.plan["analysis_sources"]))
        archived = self.directory / "executed-analysis-sources" / archive_name
        outside_source = self.root / "outside-source.py"
        outside_source.write_bytes(archived.read_bytes())
        archived.unlink()
        archived.symlink_to(outside_source)
        with self.assertRaisesRegex(ValueError, "Symlink evidence path"):
            campaign.read_plan(self.directory)

    def test_orphan_part_or_missing_reused_result_never_triggers_solver(self):
        self.checkpoint()
        (self.directory / "receipts" / (self.new + ".json")).unlink()
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Evidence file is missing"):
            campaign.execute_task(str(self.directory), self.new)
        self.assertEqual(self.snapshot(), before)
        (self.previous / self.plan["reused_inputs"][self.reused]["result"]).unlink()
        with self.assertRaises(ValueError):
            campaign.execute_task(str(self.directory), self.reused)
        self.fixture.forbidden_solver.assert_not_called()

    def test_result_runtime_parameters_and_source_are_validated_before_writes(self):
        mutations = (
            lambda r: r["runtime"].update(numpy="changed"),
            lambda r: r["parameters"].update(solar_scale=2),
            lambda r: r["source_binding"].update(sha256="0" * 64),
        )
        before = self.snapshot()
        for mutation in mutations:
            result = self.result(self.new)
            mutation(result)
            with self.assertRaises(ValueError):
                self.checkpoint(result=result)
            self.assertEqual(self.snapshot(), before)

    def test_elapsed_is_validated_before_any_checkpoint_write(self):
        before = self.snapshot()
        for value in (-1, True, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Invalid elapsed time"):
                campaign.save_result(self.directory, self.plan, self.new, self.result(self.new), value)
            self.assertEqual(self.snapshot(), before)

    def test_validly_shaped_wrong_grid_is_rejected(self):
        result = self.result(self.new)
        result["grid"]["wavelengths_nm"] = [410, 510, 610]
        with self.assertRaisesRegex(ValueError, "grid differs from declared parameters"):
            campaign.validate_result(result, self.plan, self.new)

    def test_missing_macro_steps_are_rejected_even_with_completed_final_time(self):
        plan = deepcopy(self.plan)
        plan["tasks"][self.new].update(duration_s=20, coupling_step_s=5)
        result = self.result(self.new)
        result["parameters"] = deepcopy(plan["tasks"][self.new])
        result["history"].append({**deepcopy(result["history"][0]), "time_s": 20})
        result["diagnostics"]["chemistry_steps"] = [{}]
        with self.assertRaisesRegex(ValueError, "temporal history differs from declared steps"):
            campaign.validate_result(result, plan, self.new)

    def test_dangling_extra_archive_symlink_is_rejected(self):
        (self.directory / "executed-analysis-sources" / "unexpected.py").symlink_to(self.root / "missing.py")
        with self.assertRaisesRegex(ValueError, "Symlink in archived analysis sources"):
            campaign.read_plan(self.directory)

    def test_source_change_during_solve_preserves_failure_without_completed_result(self):
        with patch.dict("os.environ", self.plan["execution_environment"]):
            with patch.object(campaign.base.coupled, "source_binding", side_effect=[self.plan["source_binding"], {}]):
                with patch.object(campaign.base.coupled, "run_experiment", return_value=self.result(self.new)):
                    with self.assertRaisesRegex(ValueError, "sources changed during calculation"):
                        campaign.execute_task(str(self.directory), self.new)
        self.assertFalse((self.directory / "receipts" / (self.new + ".json")).exists())
        self.assertFalse(list((self.directory / "results").glob(self.new + ".json.gz.part*")))
        attempts = list((self.directory / "failed-attempts").glob(self.new + "-*.json"))
        self.assertEqual(len(attempts), 1)
        self.assertEqual(json.loads(attempts[0].read_text())["plan_sha256"], self.plan["plan_sha256"])
        self.assertFalse((self.directory / "locks" / (self.new + ".lock")).exists())

    def test_existing_execution_lock_prevents_duplicate_solver(self):
        locks = self.directory / "locks"
        locks.mkdir()
        (locks / (self.new + ".lock")).write_text("already running")
        with patch.dict("os.environ", self.plan["execution_environment"]):
            with self.assertRaises(FileExistsError):
                campaign.execute_task(str(self.directory), self.new)
        self.fixture.forbidden_solver.assert_not_called()

    def test_analyze_and_verify_are_read_only_and_keep_scope_separate_from_gates(self):
        self.all_checkpoints()
        before = self.snapshot()
        report = campaign.analyze(self.directory)
        self.assertEqual(report["new_coupled_runs"], 6)
        self.assertEqual(report["reused_coupled_runs"], 6)
        self.assertEqual(report["total_parameter_points"], 12)
        self.assertEqual(set(report["height_analysis"]), {"dt5", "dt2.5"})
        self.assertEqual(set(report["temporal_analysis"]), {"r4", "r8"})
        self.assertFalse(report["full_multidimensional_convergence_established"])
        self.assertFalse(report["observational_validation"])
        self.assertFalse(report["rigorous_error_bound"])
        self.assertFalse(report["archived_code_executed"])
        # Fixtures do not vary with dt: an unidentified order must never pass.
        self.assertFalse(any(report["conditional_temporal_gate_passed_by_grid"].values()))
        self.assertEqual(self.snapshot(), before)
        (self.directory / "report.json").write_bytes(campaign.encoded(report))
        before = self.snapshot()
        checked = campaign.verify(self.directory)
        self.assertEqual(checked["verified_new_results"], 6)
        self.assertEqual(checked["verified_reused_results"], 6)
        self.assertEqual(checked["new_solver_calls"], 0)
        self.assertEqual(self.snapshot(), before)
        self.fixture.forbidden_solver.assert_not_called()

    def test_missing_new_result_is_rejected_by_analysis_without_fallback(self):
        self.all_checkpoints()
        (self.directory / "receipts" / (self.new + ".json")).unlink()
        with self.assertRaisesRegex(ValueError, "Evidence file is missing"):
            campaign.analyze(self.directory)
        self.fixture.forbidden_solver.assert_not_called()

    def test_new_result_bytes_changed_during_analysis_are_rejected(self):
        self.all_checkpoints()
        original_load = campaign.load_task
        changed = False
        def mutate_after_load(directory, plan, name):
            nonlocal changed
            loaded = original_load(directory, plan, name)
            if not changed and name in plan["new_tasks"]:
                result, receipt = loaded
                target = Path(directory) / receipt["parts"][0]["path"]
                target.write_bytes(target.read_bytes() + b"changed during analysis")
                changed = True
            return loaded
        with patch.object(campaign, "load_task", side_effect=mutate_after_load):
            with self.assertRaisesRegex(ValueError, "New result evidence changed during analysis"):
                campaign.analyze(self.directory)
        self.fixture.forbidden_solver.assert_not_called()

    def test_scientific_report_tampering_is_rejected(self):
        self.all_checkpoints()
        report = campaign.analyze(self.directory)
        cases = (
            lambda r: r.update(new_coupled_runs=12),
            lambda r: r.update(full_multidimensional_convergence_established=True),
            lambda r: r["conditional_temporal_gate_passed_by_grid"].update(r8=True),
            lambda r: r["summaries"][self.new]["metrics"].update(O3_column_m2=0),
        )
        for mutate in cases:
            changed = deepcopy(report)
            mutate(changed)
            changed["report_sha256"] = campaign.canonical({k: v for k, v in changed.items() if k != "report_sha256"})
            (self.directory / "report.json").write_bytes(campaign.encoded(changed))
            with self.assertRaisesRegex(ValueError, "Stored report differs"):
                campaign.verify(self.directory)
        self.fixture.forbidden_solver.assert_not_called()

    def test_cli_analysis_exclusive_write_and_verify_no_writes(self):
        self.all_checkpoints()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(campaign.main(["analyze", "--directory", str(self.directory)]), 0)
        before = self.snapshot()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(campaign.main(["verify", "--directory", str(self.directory)]), 0)
        self.assertEqual(self.snapshot(), before)
        with redirect_stdout(io.StringIO()), self.assertRaises(FileExistsError):
            campaign.main(["analyze", "--directory", str(self.directory)])
        self.fixture.forbidden_solver.assert_not_called()


if __name__ == "__main__":
    unittest.main()

"""Adversarial tests for the separate paired-block harness; no model requests."""
from __future__ import annotations

import contextlib
import copy
from datetime import datetime, timedelta
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("paired_block_driver_under_test", HERE / "driver.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)
REPO = Path(os.environ.get("KEUM_TEST_CANDIDATE_ROOT") or next(
    str(p) for p in HERE.parents if (p / "scripts/selector_v11_repeats.py").is_file())).resolve()
ORIGINAL = driver.load_original(REPO)


class BlockHarnessTests(unittest.TestCase):
    def setUp(self):
        self.plan = driver.read(HERE / "plan.json")
        self.original = ORIGINAL.read(ORIGINAL.DEFAULT_PLAN)
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def env(self):
        return {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_NUMBER": "1",
                "GITHUB_RUN_ID": "123456", "GITHUB_SHA": "a" * 40,
                "GITHUB_REF": "refs/heads/" + self.plan["orchestration_branch"], "GITHUB_EVENT_NAME": "push",
                "GITHUB_REPOSITORY": "kotenev/keum-3d-vr", "GITHUB_WORKFLOW_SHA": "a" * 40,
                "GITHUB_WORKFLOW_REF": "kotenev/keum-3d-vr/.github/workflows/selector-v11-blocked.yml@refs/heads/" +
                self.plan["orchestration_branch"], "RUNNER_OS": "Linux", "RUNNER_ARCH": "X64"}

    def fixture(self, block=1, host=None, run_id="123456"):
        """Explicit synthetic failure evidence, never presented as a live result."""
        out = self.root / str(block)
        out.mkdir()
        plan = copy.deepcopy(self.plan)
        manifest = driver.read(HERE / "manifest.json")
        ORIGINAL.write_new(out / "registered-block-plan.json", (HERE / "plan.json").read_bytes())
        ORIGINAL.write_new(out / "harness-manifest.json", (HERE / "manifest.json").read_bytes())
        t0 = datetime.fromisoformat(plan["created_at"])
        at = lambda offset: (t0 + timedelta(seconds=offset)).isoformat()
        env = self.env()
        env["GITHUB_RUN_ID"] = run_id
        github = driver.github_identity(plan, env)
        budget = driver.make_outer_budget(plan, t0.timestamp(), t0.timestamp() + 1)
        ORIGINAL.write_new(out / "outer-budget.json", budget)
        orig_reg = {"synthetic_test_fixture": True, "plan_sha256": driver.ORIGINAL_PLAN_SHA,
                    "selector_freeze_sha256": driver.FREEZE_SHA,
                    "observed_checkout_refs": {"baseline": driver.BASELINE, "candidate": driver.CANDIDATE}}
        ORIGINAL.write_new(out / "driver-registration.json", orig_reg)
        series = {"schema": "keum.selector-paired-block-series-registration.v2", "registered_at": at(1),
                  "plan_sha256": driver.canonical(plan), "plan_file_sha256": driver.sha(HERE / "plan.json"),
                  "manifest_file_sha256": driver.sha(HERE / "manifest.json"),
                  "harness_files_sha256": manifest["files_sha256"], "orchestration_commit": "a" * 40,
                  "orchestration_tree": "b" * 40, "github": github, "model_inference_performed": False}
        ORIGINAL.write_new(out / "series-registration.json", series)
        host = host or format(block, "064x")
        reg = {"registered_at": at(2), "block": block, "plan_sha256": driver.canonical(plan),
               "original_driver_registration_sha256": driver.canonical(orig_reg),
               "series_registration_sha256": driver.canonical(series),
               "outer_budget_file_sha256": driver.sha(out / "outer-budget.json"),
               "host": {"fingerprint": host}, "github": github,
               "original_same_host_experiment_fulfilled": False}
        ORIGINAL.write_new(out / "block-registration.json", reg)
        ledger = driver.new_ledger(plan, plan["blocks"][block - 1])
        for i, slot in enumerate(plan["blocks"][block - 1]["schedule"]):
            directory = out / "attempts" / slot["run_id"]
            directory.mkdir(parents=True)
            started = at(3 + 2 * i)
            ORIGINAL.write_new(directory / "attempt-start.json", {**slot, "started_at": started})
            ORIGINAL.write_new(directory / "evaluation.log", b"Synthetic failure fixture; no model inference.\n")
            row = {**slot, "status": "failed", "started_at": started, "finished_at": at(4 + 2 * i),
                   "failure_reason": "Synthetic runtime failure", "report": None,
                   "host_fingerprint": host, "log": ORIGINAL.bind(directory / "evaluation.log", out),
                   "supplemental_files_sha256": ORIGINAL.attempt_files(directory)}
            ORIGINAL.write_new(directory / "attempt.json", row)
            ledger["attempts"][i] = row
        ORIGINAL.write_new(out / "block-ledger.json", ledger)
        return out

    def rewrite_ledger(self, out, change):
        value = driver.read(out / "block-ledger.json")
        change(value)
        ORIGINAL.atomic_json(out / "block-ledger.json", value)

    def completed_fixture(self):
        """Exercise the complete path using copied archival v10 observations.

        Only this temporary unit fixture changes the report timestamp. Warmup
        completion and path/registration metadata are explicit synthetic test
        fixtures. No historical file is changed and no model call is made.
        """
        out = self.fixture()
        ledger = driver.read(out / "block-ledger.json")
        index = next(i for i, row in enumerate(ledger["attempts"])
                     if row["suite"] == "fixture" and row["arm"] == "baseline")
        row = ledger["attempts"][index]
        directory = out / "attempts" / row["run_id"]
        archived = REPO / ("data/selector_v10_ci_2026-12-07/integration/16094912375/members/"
                           "home/runner/work/keum-3d-vr/keum-3d-vr/build")
        for name in ("runtime", "runtime-after"):
            shutil.copytree(archived / "runtime", directory / name)
            ORIGINAL.write_new(directory / name / "docker-connection.json",
                               {"host": "unix:///var/run/docker.sock", "endpoint": "http://127.0.0.1:11434"})
        report = driver.read(archived / "rag-evaluation/live.json")
        report["generated_at"] = (datetime.fromisoformat(row["started_at"]) + timedelta(milliseconds=500)).isoformat()
        report["synthetic_test_fixture"] = "Copied archival report with synthetic timestamp, never new inference"
        ORIGINAL.write_new(directory / "live.json", report)
        original_registration = driver.read(out / "driver-registration.json")
        payload = {"model": "qwen2.5:3b", "prompt": "Ready", "stream": False, "keep_alive": "40m",
                   "options": {"num_predict": 4, "temperature": 0}}
        original_registration.update(endpoint="http://127.0.0.1:11434", warmup={"payload": payload},
             original_output_directory=str(out), python={"executable": "/synthetic-test/python"},
             source_directories={"baseline": "/synthetic-test/baseline", "candidate": "/synthetic-test/candidate"})
        ORIGINAL.atomic_json(out / "driver-registration.json", original_registration)
        block_registration = driver.read(out / "block-registration.json")
        block_registration["original_driver_registration_sha256"] = driver.canonical(original_registration)
        ORIGINAL.atomic_json(out / "block-registration.json", block_registration)
        ORIGINAL.write_new(directory / "warmup-request.json", payload)
        ORIGINAL.write_new(directory / "warmup-response.json", {"done": True, "response": "", "synthetic_test_fixture": True})
        command = ORIGINAL.evaluation_command("/synthetic-test/python", Path("/synthetic-test/baseline"),
                    "fixture", self.original["suites"]["fixture"], directory / "live.json",
                    directory / "runtime/observed-model-metadata.json")
        ORIGINAL.write_new(directory / "evaluation-command.json", command)
        runtime = ORIGINAL.audit_ollama_runtime_evidence(directory / "runtime", self.original["runtime_image"])
        row.update(status="completed", failure_reason=None, report=ORIGINAL.bind(directory / "live.json", out),
                   runtime_directory=(directory / "runtime").relative_to(out).as_posix(),
                   runtime_files_sha256=runtime["files_sha256"],
                   model_metadata=ORIGINAL.bind(directory / "runtime/observed-model-metadata.json", out),
                   outcome="gates_passed", evaluation_exit_code=0)
        row["supplemental_files_sha256"] = ORIGINAL.attempt_files(directory)
        ORIGINAL.atomic_json(directory / "attempt.json", row)
        ORIGINAL.atomic_json(out / "block-ledger.json", ledger)
        return out, directory, index

    def rebind_changed_test_artifacts(self, out, directory, index):
        """Bypass mere checksum failure so semantic negative tests reach audits."""
        ledger = driver.read(out / "block-ledger.json")
        row = ledger["attempts"][index]
        row["report"] = ORIGINAL.bind(directory / "live.json", out)
        row["supplemental_files_sha256"] = ORIGINAL.attempt_files(directory)
        ORIGINAL.atomic_json(directory / "attempt.json", row)
        ORIGINAL.atomic_json(out / "block-ledger.json", ledger)

    def test_exact_plan_is_accepted_without_inference(self):
        driver.validate_plan(self.plan, self.original, ORIGINAL)

    def test_changed_arm_order_is_rejected(self):
        self.plan["blocks"][0]["schedule"][0:2] = self.plan["blocks"][0]["schedule"][0:2][::-1]
        with self.assertRaisesRegex(ValueError, "Within-block"):
            driver.validate_plan(self.plan, self.original, ORIGINAL)

    def test_missing_block_is_rejected(self):
        self.plan["blocks"].pop()
        with self.assertRaisesRegex(ValueError, "six"):
            driver.validate_plan(self.plan, self.original, ORIGINAL)

    def test_changed_original_gate_is_rejected(self):
        self.original["suites"]["fixture"]["contract"]["configured_gates"]["min_exact_match"] = 0.1
        with self.assertRaisesRegex(ValueError, "immutable"):
            driver.validate_plan(self.plan, self.original, ORIGINAL)

    def test_changed_candidate_commit_is_rejected(self):
        self.plan["source"]["candidate_commit"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "source"):
            driver.validate_plan(self.plan, self.original, ORIGINAL)

    def test_changed_host_scope_is_rejected(self):
        self.plan["execution"]["same_host_scope"] = "each_attempt"
        with self.assertRaisesRegex(ValueError, "controls"):
            driver.validate_plan(self.plan, self.original, ORIGINAL)

    def test_new_holdout_cannot_enter_plan(self):
        self.original["suites"]["new_holdout"] = self.original["suites"]["fixture"]
        with self.assertRaises(ValueError):
            driver.validate_plan(self.plan, self.original, ORIGINAL)

    def test_wrong_workflow_event_ref_and_architecture_rejected(self):
        for field, value in (("GITHUB_EVENT_NAME", "workflow_dispatch"), ("GITHUB_REF", "refs/heads/main"),
                             ("RUNNER_OS", "Windows"), ("RUNNER_ARCH", "ARM64"),
                             ("GITHUB_WORKFLOW_SHA", "b" * 40)):
            with self.subTest(field=field):
                env = self.env()
                env[field] = value
                with self.assertRaises(ValueError):
                    driver.github_identity(self.plan, env)

    def test_retry_and_replacement_workflow_run_rejected(self):
        for field in ("GITHUB_RUN_ATTEMPT", "GITHUB_RUN_NUMBER"):
            env = self.env()
            env[field] = "2"
            with self.assertRaisesRegex(ValueError, "registered"):
                driver.github_identity(self.plan, env)

    def test_plain_local_live_execution_rejected(self):
        with self.assertRaisesRegex(ValueError, "GitHub Actions"):
            driver.github_identity(self.plan, {})

    def test_output_cannot_be_reused(self):
        out = self.root / "once"
        ORIGINAL.reserve_output(out, ())
        with self.assertRaises(FileExistsError):
            ORIGINAL.reserve_output(out, ())

    def test_quality_failures_continue_without_retry(self):
        calls = []
        out = self.root / "schedule"
        out.mkdir()
        def execute(slot, directory):
            calls.append(slot["run_id"])
            return {**slot, "status": "completed", "outcome": "original_gates_failed"}, False
        with contextlib.redirect_stdout(io.StringIO()):
            ledger, interrupted = driver.run_block(self.plan, self.plan["blocks"][0], out, execute, ORIGINAL)
        self.assertFalse(interrupted)
        self.assertEqual(len(calls), 10)
        self.assertEqual(len(set(calls)), 10)
        self.assertEqual([r["run_id"] for r in ledger["attempts"]], calls)

    def test_interruption_preserves_all_missing_slots_without_resume(self):
        out = self.root / "interruption"
        out.mkdir()
        def execute(slot, directory):
            return {**slot, "status": "failed", "failure_reason": "test interrupt"}, True
        with contextlib.redirect_stdout(io.StringIO()):
            ledger, interrupted = driver.run_block(self.plan, self.plan["blocks"][0], out, execute, ORIGINAL)
        self.assertTrue(interrupted)
        self.assertEqual(len(ledger["attempts"]), 10)
        self.assertEqual(sum(r["status"] is None for r in ledger["attempts"]), 9)
        self.assertTrue((out / "attempts" / ledger["attempts"][0]["run_id"] / "attempt.json").is_file())

    def test_runtime_failure_stops_block_even_if_original_caught_exception(self):
        with patch.object(driver, "check_registration"), patch.object(ORIGINAL, "perform_attempt",
                return_value=({"status": "failed"}, False)):
            _, interrupted = driver.execute_attempt(None, None, None, None, None,
                {"host": {"fingerprint": "a" * 64}}, {}, self.root, self.root, ORIGINAL)
        self.assertTrue(interrupted)

    def test_complete_failure_evidence_cannot_become_quality_pass(self):
        out = self.fixture()
        audit = driver.audit_block(self.plan, self.original, out, ORIGINAL)
        self.assertEqual(audit["totals"]["candidate"]["case_count"], 216)
        self.assertEqual(audit["totals"]["candidate"]["raw_eligible_cases"], 215)
        self.assertFalse(audit["totals"]["candidate"]["all_original_gates_passed"])
        self.assertFalse(audit["original_same_host_experiment_fulfilled"])
        self.assertFalse(audit["policy_replay_verified"])

    def test_completed_attempt_path_validates_archival_runtime_report_and_command(self):
        out, directory, index = self.completed_fixture()
        audit = driver.audit_block(self.plan, self.original, out, ORIGINAL)
        row = audit["attempts"][index]
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["case_count"], 32)
        self.assertTrue(row["gates_passed"])
        self.assertGreater(row["pipeline_exact"], 0)
        self.assertFalse(audit["totals"]["baseline"]["all_original_gates_passed"])

    def test_post_runtime_image_mutation_is_rejected_after_rebinding_checksums(self):
        out, directory, index = self.completed_fixture()
        path = directory / "runtime-after/runtime-image.json"
        value = driver.read(path)
        value[0]["RepoDigests"] = ["ollama/ollama@sha256:" + "0" * 64]
        ORIGINAL.atomic_json(path, value)
        self.rebind_changed_test_artifacts(out, directory, index)
        with self.assertRaisesRegex(ValueError, "runtime does not match"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_post_runtime_model_mutation_is_rejected_after_rebinding_checksums(self):
        out, directory, index = self.completed_fixture()
        path = directory / "runtime-after/observed-model-metadata.json"
        value = driver.read(path)
        value["models"][0]["digest"] = "0" * 64
        ORIGINAL.atomic_json(path, value)
        self.rebind_changed_test_artifacts(out, directory, index)
        with self.assertRaisesRegex(ValueError, "model identity changed"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_evaluator_command_mutation_is_rejected_after_rebinding_checksums(self):
        out, directory, index = self.completed_fixture()
        path = directory / "evaluation-command.json"
        command = driver.read(path)
        command.extend(("--limit", "1"))
        ORIGINAL.atomic_json(path, command)
        self.rebind_changed_test_artifacts(out, directory, index)
        with self.assertRaisesRegex(ValueError, "Evaluator command changed"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_gold_mutation_is_rejected_after_rebinding_checksums(self):
        out, directory, index = self.completed_fixture()
        path = directory / "live.json"
        report = driver.read(path)
        report["cases"][0]["expected_ids"] = ["concept:999999"]
        ORIGINAL.atomic_json(path, report)
        self.rebind_changed_test_artifacts(out, directory, index)
        with self.assertRaisesRegex(ValueError, "gold changed"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_gate_mutation_is_rejected_after_rebinding_checksums(self):
        out, directory, index = self.completed_fixture()
        path = directory / "live.json"
        report = driver.read(path)
        report["configured_gates"]["min_exact_match"] = 0.1
        ORIGINAL.atomic_json(path, report)
        self.rebind_changed_test_artifacts(out, directory, index)
        with self.assertRaisesRegex(ValueError, "configured_gates"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_incomplete_warmup_is_rejected_after_rebinding_checksums(self):
        out, directory, index = self.completed_fixture()
        ORIGINAL.atomic_json(directory / "warmup-response.json", {"done": False, "synthetic_test_fixture": True})
        self.rebind_changed_test_artifacts(out, directory, index)
        with self.assertRaisesRegex(ValueError, "Incomplete warmup"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_missing_attempt_is_rejected(self):
        out = self.fixture()
        self.rewrite_ledger(out, lambda value: value["attempts"].pop())
        with self.assertRaisesRegex(ValueError, "ten"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_duplicated_attempt_is_rejected(self):
        out = self.fixture()
        self.rewrite_ledger(out, lambda value: value["attempts"].__setitem__(1, value["attempts"][0]))
        with self.assertRaisesRegex(ValueError, "ten"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_changed_host_is_rejected_even_without_a_model_report(self):
        out = self.fixture()
        self.rewrite_ledger(out, lambda value: value["attempts"][1].update(host_fingerprint="f" * 64))
        with self.assertRaisesRegex(ValueError, "Host changed"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_mutated_raw_evidence_is_rejected(self):
        out = self.fixture()
        path = next((out / "attempts").glob("*/evaluation.log"))
        path.write_text("tampered\n")
        with self.assertRaisesRegex(ValueError, "Supplemental evidence"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_timestamp_reordering_is_rejected(self):
        out = self.fixture()
        self.rewrite_ledger(out, lambda value: value["attempts"][1].update(started_at=value["attempts"][0]["started_at"]))
        with self.assertRaisesRegex(ValueError, "execution order"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_incomplete_block_never_passes_audit(self):
        out = self.fixture()
        self.rewrite_ledger(out, lambda value: value["attempts"][9].update(status=None))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_different_hosts_between_six_blocks_are_explicitly_permitted(self):
        directories = [self.fixture(i) for i in range(1, 7)]
        audit = driver.aggregate(self.plan, self.original, directories, ORIGINAL)
        self.assertEqual(len(audit["attempts"]), 60)
        self.assertEqual(len({a["host_fingerprint"] for a in audit["blocks"]}), 6)
        self.assertTrue(audit["different_hosts_between_blocks_permitted"])
        self.assertFalse(audit["original_same_host_experiment_fulfilled"])
        self.assertFalse(audit["totals"]["candidate"]["all_original_gates_passed"])

    def test_missing_reports_cannot_produce_a_primary_improvement_claim(self):
        directories = [self.fixture(i) for i in range(1, 7)]
        audit = driver.aggregate(self.plan, self.original, directories, ORIGINAL)
        self.assertFalse(audit["primary_comparisons_complete"])
        self.assertEqual(audit["status"], "complete_slots_audited_with_incomplete_comparisons")
        self.assertTrue(all(row["pipeline_exact_delta"] is None and row["raw_exact_delta"] is None
                            for row in audit["paired_deltas"]))
        self.assertIsNone(audit["descriptive_block_delta_summary"]["pipeline_exact_delta"]["mean"])
        self.assertEqual(audit["totals"]["candidate"]["conservative_pipeline_exact_rate_on_scheduled"], 0)
        self.assertIsNone(audit["totals"]["candidate"]["pipeline_exact_rate"])

    def test_shared_registration_cannot_be_substituted_after_block_registration(self):
        out = self.fixture()
        shared = driver.read(out / "series-registration.json")
        shared["orchestration_commit"] = "0" * 40
        ORIGINAL.atomic_json(out / "series-registration.json", shared)
        with self.assertRaisesRegex(ValueError, "Shared preregistration"):
            driver.audit_block(self.plan, self.original, out, ORIGINAL)

    def test_combining_different_workflow_runs_is_rejected(self):
        directories = [self.fixture(i, run_id="999" if i == 6 else "123456") for i in range(1, 7)]
        with self.assertRaisesRegex(ValueError, "different workflow runs"):
            driver.aggregate(self.plan, self.original, directories, ORIGINAL)

    def test_aggregate_requires_all_six_distinct_blocks(self):
        out = self.fixture()
        with self.assertRaisesRegex(ValueError, "distinct"):
            driver.aggregate(self.plan, self.original, [out] * 6, ORIGINAL)

    def test_missing_artifact_inventory_keeps_all_sixty_slots_visible(self):
        directories = [self.root / str(i) for i in range(1, 7)]
        self.fixture(1)
        inventory = driver.series_inventory(self.plan, directories)
        self.assertEqual(inventory["status"], "incomplete_series")
        self.assertEqual(sum(len(b["missing_or_unfinished_slots"]) for b in inventory["blocks"]), 50)
        self.assertEqual(sum(len(b["observed_slot_statuses"]) for b in inventory["blocks"]), 60)

    def test_sensitivity_missing_reports_are_not_silently_zero_success_rates(self):
        out = self.fixture()
        audit = driver.audit_block(self.plan, self.original, out, ORIGINAL)
        secondary = audit["totals"]["candidate"]["sensitivity_excluding_ambiguous_040"]
        self.assertEqual(secondary["case_count"], 215)
        self.assertIsNone(secondary["pipeline_exact"])
        self.assertIsNone(secondary["pipeline_exact_rate"])
        self.assertEqual(secondary["missing_report_attempts"], 5)
        self.assertFalse(secondary["acceptance_gates_applied"])

    def test_outer_budget_preserves_evidence_reserve_after_slow_setup(self):
        budget = driver.make_outer_budget(self.plan, 1000000, 1000000 + 50 * 60)
        self.assertEqual(budget["driver_timeout_seconds"], 290 * 60)
        self.assertFalse(budget["original_per_suite_budgets_changed"])
        driver.verify_outer_budget(self.plan, budget)

    def test_fast_setup_still_caps_driver_at_registered_320_minutes(self):
        budget = driver.make_outer_budget(self.plan, 1000000, 1000000 + 5 * 60)
        self.assertEqual(budget["driver_timeout_seconds"], 320 * 60)

    def test_no_remaining_budget_stops_before_inference(self):
        with self.assertRaisesRegex(ValueError, "No registered execution budget"):
            driver.make_outer_budget(self.plan, 1000000, 1000000 + 341 * 60)

    def test_changed_outer_budget_is_rejected(self):
        budget = driver.make_outer_budget(self.plan, 1000000, 1000000 + 50 * 60)
        budget["driver_timeout_seconds"] += 1
        with self.assertRaisesRegex(ValueError, "Outer budget changed"):
            driver.verify_outer_budget(self.plan, budget)

    def test_manifest_detects_source_drift(self):
        root = self.root / "harness"
        files = {}
        for name in driver.MANIFEST_PATHS:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("registered\n")
            files[name] = driver.sha(path)
        manifest = {"schema": "keum.selector-paired-block-harness-manifest.v2", "files_sha256": files}
        driver.verify_manifest(root, manifest)
        (root / "experiments/selector_v11_blocked/driver.py").write_text("changed\n")
        with self.assertRaisesRegex(ValueError, "bytes changed"):
            driver.verify_manifest(root, manifest)


if __name__ == "__main__":
    unittest.main()

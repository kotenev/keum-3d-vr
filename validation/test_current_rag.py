"""Current strict regression guards; all synthetic model responses stay local."""
import copy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from validation import current_rag as module
from evaluate_selection import check_gates, registry_text
from knowledge_service.runtime_state import audit_ollama_runtime


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def copy_inputs(root):
    """Copy the reviewable freeze inputs without copying git or creating a real freeze."""
    previous = module.read(module.ROOT / module.PREVIOUS)
    development_parent = module.development_parent_v11(module.ROOT)
    names = {module.PREVIOUS.as_posix(), module.PREVIOUS_AUDIT.as_posix(), module.V7_AUDIT.as_posix(), module.V8_AUDIT.as_posix(), module.V9_AUDIT.as_posix(),
             previous["challenge_path"], module.PROSPECTIVE_HOLDOUT.as_posix(), *module.GRAPH_INPUTS}
    for field in ("implementation_files_sha256", "historical_failure_files_sha256", "historical_evaluation_files_sha256"):
        names.update(previous[field])
    names.update(development_parent["files_sha256"])
    names.add(module.V11_DEVELOPMENT_PARENT.as_posix())
    for directory in ("concept_engine", "knowledge_service", "validation", "evidence_tools", "web_support"):
        names.update(path.relative_to(module.ROOT).as_posix() for path in (module.ROOT / directory).rglob("*.py") if path.is_file())
    names.update(path.relative_to(module.ROOT).as_posix() for path in (module.ROOT / ".github/workflows").glob("*") if path.is_file())
    names.update(path.relative_to(module.ROOT).as_posix() for path in (module.ROOT / "data").glob("rag_selection_policy_freeze_*.json")
                 if path.relative_to(module.ROOT) != module.MANIFEST)
    for source in module.SUITES.values():
        names.update(source["package"] + "/" + name for name in module.SUITE_FILES)
        names.update(path.relative_to(module.ROOT).as_posix() for path in (module.ROOT / source["archive"]).parent.rglob("*") if path.is_file())
    for directory in (module.V4_EVALUATION, module.V4_INTEGRATION, module.V7_BUNDLE, module.V8_BUNDLE, module.V9_BUNDLE, module.PREVIOUS_BUNDLE, module.V10_RESIDUAL_REVIEW, module.PROSPECTIVE_HOLDOUT_PACKAGE):
        names.update(path.relative_to(module.ROOT).as_posix() for path in (module.ROOT / directory).rglob("*") if path.is_file())
    for name in names:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(module.ROOT / name, target)


class HistoricalIdentityTests(unittest.TestCase):
    def test_v11_development_parent_keeps_its_observed_failure_and_source_identity(self):
        parent = module.development_parent_v11(module.ROOT)
        self.assertEqual(parent["source_commit"], "2c006819d2adb93c87b1c84e4ff1c40c4566c1c9")
        self.assertEqual(parent["case_count"], 216)
        self.assertGreater(parent["case_count"], parent["pipeline_exact"])
        self.assertFalse(parent["new_holdout_evaluated"])
        self.assertEqual(parent["files_sha256"][module.V11_FROZEN_PARENT.as_posix()],
                         module.V11_FROZEN_PARENT_SHA256)

    def test_unfinished_v11_development_parent_cannot_be_frozen(self):
        with mock.patch.object(module, "V11_DEVELOPMENT_PARENT_SHA256", "PENDING"), \
                self.assertRaisesRegex(ValueError, "complete original v11 CI"):
            module.development_parent_v11(module.ROOT)

    def test_published_v10_checkpoint_retains_its_original_v9_predecessor(self):
        published = module.previous_manifest(module.ROOT)
        self.assertEqual(published["previous_freeze_manifest"], module.V9_MANIFEST.as_posix())
        self.assertEqual(published["previous_freeze_manifest_sha256"], module.V9_MANIFEST_SHA256)

    def test_original_v7_is_exactly_the_history_recorded_by_published_v8(self):
        published = module.read(module.ROOT / module.V8_MANIFEST)
        self.assertEqual(module.original_v7_ci_evaluation(module.ROOT), published["previous_ci_evaluation"])

    def test_original_v8_is_exactly_the_failure_recorded_by_published_v9(self):
        published = module.read(module.ROOT / module.V9_MANIFEST)
        original = module.original_v8_ci_evaluation(module.ROOT)
        self.assertEqual(original, published["previous_ci_evaluation"])
        self.assertEqual(original["quality_status"], "failed")

    def test_original_v9_is_exactly_the_result_recorded_by_published_v10(self):
        published = module.read(module.ROOT / module.PREVIOUS)
        self.assertEqual(module.original_v9_ci_evaluation(module.ROOT), published["previous_ci_evaluation"])

    def test_unfinished_predecessor_cannot_be_frozen_as_complete_history(self):
        for field in ("PREVIOUS_BUNDLE_SHA256", "PREVIOUS_AUDIT_SHA256"):
            with self.subTest(field=field), mock.patch.object(module, field, "PENDING"), \
                 self.assertRaisesRegex(ValueError, "pending original CI completion"):
                module.previous_ci_evaluation(module.ROOT)


class FrozenCurrentInputsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        copy_inputs(self.root)
        self.checkout = mock.patch.object(module, "checkout_sha", return_value="a" * 40)
        self.checkout.start()
        self.addCleanup(self.checkout.stop)
        self.verified = module.freeze(self.root)

    def test_freeze_binds_both_failed_originals_helpers_and_unchanged_gates(self):
        manifest = module.read(self.root / module.MANIFEST)
        self.assertEqual(self.verified["status"], "verified")
        self.assertEqual(set(manifest["suites"]), set(module.SUITES))
        self.assertEqual(manifest["previous_freeze_manifest_sha256"], module.PREVIOUS_SHA256)
        self.assertEqual(manifest["evaluation_role"], module.ROLE)
        self.assertFalse(manifest["independent_holdout"])
        self.assertTrue(manifest["implementer_had_read_challenge_cases_at_freeze"])
        self.assertEqual(manifest["development_parent_v11"], module.development_parent_v11(self.root))
        for path in ("validation/current_rag.py", "validation/test_current_rag.py",
                     "validation/frozen_rag.py", "validation/rag_regression.py",
                     "knowledge_service/evaluation_acceptance.py", ".github/workflows/rag-regression.yml"):
            self.assertIn(path, manifest["implementation_files_sha256"])
        for contract in manifest["suites"].values():
            self.assertEqual(contract["original_quality_status"], "failed")
            self.assertEqual(contract["case_count"], 60)
            self.assertEqual(contract["thresholds"]["min_end_to_end_exact_match"], 0.85)
            self.assertEqual(contract["thresholds"]["min_correct_abstention_rate"], 0.85)
            self.assertIn(contract["original_archive"], manifest["historical_failure_files_sha256"])

    def test_v11_source_report_and_parent_declaration_cannot_be_substituted(self):
        parent = module.development_parent_v11(self.root)
        report = parent["sources"]["v11"]["original_reports"]["bilingual_2026_12_04"]["path"]
        for name in (report, module.V11_DEVELOPMENT_PARENT.as_posix()):
            path = self.root / name
            original = path.read_bytes()
            try:
                path.write_bytes(original + b" ")
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "v11"):
                    module.development_parent_v11(self.root)
            finally:
                path.write_bytes(original)

    def test_version_advance_retains_entire_original_v4_failed_matrix(self):
        manifest = module.read(self.root / module.MANIFEST)
        preceding = manifest["original_v4_exposed_evaluation"]
        self.assertEqual(preceding["manifest_sha256"], module.V4_EVALUATION_SHA256)
        self.assertEqual(preceding["source_commit"], module.V4_EVALUATED_COMMIT)
        self.assertEqual(preceding["quality_status"], "failed")
        self.assertEqual(preceding["suites"]["isolated_2026_12_06"]["raw_exact_count"], 39)
        self.assertEqual(preceding["suites"]["bilingual_2026_12_04"]["raw_completed_count"], 50)
        self.assertEqual(preceding["suites"]["bilingual_2026_12_04"]["budget_exhausted_count"], 8)
        for path in (self.root / module.V4_EVALUATION).rglob("*"):
            if path.is_file():
                self.assertEqual(manifest["historical_evaluation_files_sha256"][path.relative_to(self.root).as_posix()], module.sha(path))

    def test_changed_preceding_zip_report_log_or_snapshot_cannot_be_refrozen(self):
        base = self.root / module.V4_EVALUATION
        for name in ("isolated_2026_12_06/artifact.zip", "bilingual_2026_12_04/live.json",
                     "isolated_2026_12_06/github-job.log.gz", "manifest.json"):
            path = base / name
            original = path.read_bytes()
            try:
                path.write_bytes(original + b" ")
                with self.subTest(path=name), self.assertRaises(ValueError):
                    module.original_v4_exposed_evaluation(self.root)
            finally:
                path.write_bytes(original)

    def test_preceding_snapshot_cannot_be_relabelled_even_with_recomputed_file_hash(self):
        base = self.root / module.V4_EVALUATION
        summary_path = base / "isolated_2026_12_06/summary.json"
        summary = module.read(summary_path)
        summary["status"] = "passed"
        write(summary_path, summary)
        snapshot = module.read(base / "manifest.json")
        snapshot["files_sha256"]["isolated_2026_12_06/summary.json"] = module.sha(summary_path)
        write(base / "manifest.json", snapshot)
        with self.assertRaisesRegex(ValueError, "snapshot manifest changed"):
            module.original_v4_exposed_evaluation(self.root)

    def test_original_v4_integration_failure_and_every_snapshot_file_are_bound(self):
        manifest = module.read(self.root / module.MANIFEST)
        integration = manifest["original_v4_integration_evaluation"]
        self.assertEqual(integration["manifest_sha256"], module.V4_INTEGRATION_SHA256)
        self.assertEqual(integration["acceptance_status"], "diagnostic_failure")
        self.assertFalse(integration["accepted"])
        for path in (self.root / module.V4_INTEGRATION).rglob("*"):
            if path.is_file():
                self.assertEqual(manifest["historical_evaluation_files_sha256"][path.relative_to(self.root).as_posix()], module.sha(path))
        path = self.root / module.V4_INTEGRATION / "artifact.zip"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "integration evidence changed"):
            module.original_v4_integration_evaluation(self.root)

    def test_v10_retains_original_v6_failures_separately_from_later_evaluations(self):
        manifest = module.read(self.root / module.MANIFEST)
        preceding = manifest["original_v6_ci_evaluation"]
        self.assertEqual(manifest["previous_freeze_manifest"], module.PREVIOUS.as_posix())
        self.assertEqual(preceding["source_commit"], module.V6_EVALUATED_COMMIT)
        self.assertNotEqual(preceding["source_commit"], manifest["original_v4_exposed_evaluation"]["source_commit"])
        self.assertEqual(preceding["quality_status"], "failed")
        self.assertTrue(preceding["complete_model_report_coverage"])
        self.assertEqual(preceding["workflow_conclusions"]["rag"], "success")
        self.assertEqual(preceding["workflow_conclusions"]["integration"], "failure")
        self.assertEqual(preceding["suites"]["bilingual_2026_12_04"]["raw_exact_count"], 58)
        self.assertEqual(preceding["suites"]["isolated_2026_12_06"]["raw_exact_count"], 51)
        self.assertFalse(preceding["integration"]["accepted"])
        self.assertEqual(preceding["suites"]["isolated_2026_12_06"]["pipeline_exact_count"], 53)
        self.assertEqual(preceding["integration"]["suites"]["fixture"]["false_abstention_rate"], 4 / 24)
        self.assertIn("complete-preserved-evidence", preceding["workflow_conclusions"])
        self.assertEqual(preceding["integration"]["suites"]["challenge"]["false_abstention_rate"], 7 / 24)
        self.assertNotIn("previous_exposed_evaluation", manifest)
        self.assertNotIn("previous_integration_evaluation", manifest)
        self.assertEqual(manifest["historical_evaluation_files_sha256"][module.V6_AUDIT.as_posix()],
                         module.V6_AUDIT_SHA256)
        for path in (self.root / module.V6_BUNDLE).rglob("*"):
            if path.is_file():
                self.assertEqual(manifest["historical_evaluation_files_sha256"][path.relative_to(self.root).as_posix()],
                                 module.sha(path))
        self.assertIn("evidence_tools/bundle.py", manifest["implementation_files_sha256"])

    def test_v10_retains_v7_under_its_own_original_identity(self):
        manifest = module.read(self.root / module.MANIFEST)
        original = manifest["original_v7_ci_evaluation"]
        published_v8 = module.read(self.root / module.V8_MANIFEST)
        self.assertEqual(original, published_v8["previous_ci_evaluation"])
        self.assertEqual(original["source_commit"], module.V7_EVALUATED_COMMIT)
        self.assertNotEqual(original["source_commit"], manifest["previous_ci_evaluation"]["source_commit"])
        self.assertEqual(manifest["historical_evaluation_files_sha256"][module.V7_AUDIT.as_posix()],
                         module.V7_AUDIT_SHA256)
        for path in (self.root / module.V7_BUNDLE).rglob("*"):
            if path.is_file():
                self.assertEqual(manifest["historical_evaluation_files_sha256"][path.relative_to(self.root).as_posix()],
                                 module.sha(path))

    def test_v6_artifact_report_log_or_exact_source_audit_cannot_be_substituted(self):
        base = self.root / module.V6_BUNDLE
        bundle = module.read(base / "bundle.json")
        integration = next(report for report in bundle["reports"] if report["kind"] == "integration")
        rag_source = next(source for source in bundle["sources"] if source["name"] == "rag")
        rag_report = next(report for report in bundle["reports"] if report["kind"] == "rag")
        paths = [base / rag_source["artifacts"][0]["path"],
                 base / rag_report["path"], base / rag_source["logs"][0]["path"],
                 base / integration["acceptance"], base / "bundle.json", self.root / module.V6_AUDIT]
        for path in paths:
            original = path.read_bytes()
            try:
                path.write_bytes(original + b" ")
                with self.subTest(path=path.relative_to(self.root).as_posix()), self.assertRaises(ValueError):
                    module.original_v6_ci_evaluation(self.root)
            finally:
                path.write_bytes(original)

    def test_v6_audit_cannot_invent_acceptance_or_omit_failure_even_with_rebound_hash(self):
        path = self.root / module.V6_AUDIT
        original_bytes, original = path.read_bytes(), module.read(path)
        mutations = (
            lambda value: value.update(model_quality_status="passed"),
            lambda value: value.update(ci_workflow_status="passed"),
            lambda value: value.update(complete_model_report_coverage=False),
            lambda value: value.update(model_quality_failures=[]),
            lambda value: value["results"].pop("integration"),
            lambda value: value["results"]["integration"].update(accepted=True),
            lambda value: value["results"]["integration"]["suites"]["challenge"].update(gates_passed=True),
            lambda value: value.update(head_sha=module.V4_EVALUATED_COMMIT),
            lambda value: value.update(new_model_inference=True),
        )
        try:
            for index, mutate in enumerate(mutations):
                changed = copy.deepcopy(original)
                mutate(changed)
                write(path, changed)
                with self.subTest(mutation=index), \
                     mock.patch.object(module, "V6_AUDIT_SHA256", module.sha(path)), \
                     self.assertRaises(ValueError):
                    module.original_v6_ci_evaluation(self.root)
        finally:
            path.write_bytes(original_bytes)

    def test_v6_bundle_cannot_drop_failed_workflow_even_with_rebound_hash(self):
        path = self.root / module.V6_BUNDLE / "bundle.json"
        bundle = module.read(path)
        bundle["sources"] = [source for source in bundle["sources"] if source["name"] != "integration"]
        bundle["reports"] = [report for report in bundle["reports"] if report["kind"] != "integration"]
        write(path, bundle)
        with mock.patch.object(module, "V6_BUNDLE_SHA256", module.sha(path)), \
             self.assertRaisesRegex(ValueError, "workflow or its failure was omitted"):
            module.original_v6_ci_evaluation(self.root)

    def test_freeze_cannot_overwrite_existing_checkpoint(self):
        before = (self.root / module.MANIFEST).read_bytes()
        with self.assertRaisesRegex(ValueError, "Never overwrite"):
            module.freeze(self.root)
        self.assertEqual((self.root / module.MANIFEST).read_bytes(), before)

    def test_published_residual_review_cannot_be_redefined_before_a_new_freeze(self):
        path = self.root / module.V10_RESIDUAL_REVIEW / "complete-review.md"
        original = path.read_bytes()
        for mutation in ("changed", "missing"):
            try:
                if mutation == "missing":
                    path.unlink()
                else:
                    path.write_bytes(original + b"relabelled")
                with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, "complete v10 residual review"):
                    module.historical_bindings(self.root, module.previous_manifest(self.root))
            finally:
                path.write_bytes(original)

    def test_prospective_draft_is_frozen_without_claiming_review_or_quality(self):
        manifest = module.read(self.root / module.MANIFEST)
        self.assertIn(module.PROSPECTIVE_HOLDOUT.as_posix(), manifest["prospective_holdout_files_sha256"])
        self.assertEqual(manifest["prospective_holdout_status"], "unrun_draft_pending_independent_gold_review")
        path = self.root / module.PROSPECTIVE_HOLDOUT
        original = path.read_bytes()
        try:
            path.write_bytes(original + b" ")
            with self.assertRaisesRegex(ValueError, "Prospective holdout"):
                module.verify(self.root)
        finally:
            path.write_bytes(original)

    def test_v11_binds_complete_v10_without_relabelling_the_observed_outcome(self):
        manifest = module.read(self.root / module.MANIFEST)
        preceding = manifest["previous_ci_evaluation"]
        audit = module.read(self.root / module.PREVIOUS_AUDIT)
        self.assertEqual(preceding["source_commit"], module.PREVIOUS_EVALUATED_COMMIT)
        self.assertNotEqual(preceding["source_commit"], manifest["original_v6_ci_evaluation"]["source_commit"])
        self.assertNotEqual(preceding["source_commit"], manifest["original_v7_ci_evaluation"]["source_commit"])
        self.assertEqual(module.PREVIOUS_EVALUATED_COMMIT, "9cc4f8b27161720d45e0638bfa0546e776990767")
        self.assertEqual(preceding["integration"], audit["results"]["integration"])
        self.assertEqual(preceding["quality_status"], audit["model_quality_status"])
        self.assertEqual(len(preceding["workflow_conclusions"]), 10)
        self.assertTrue(preceding["complete_model_report_coverage"])
        self.assertEqual(preceding["quality_status"], "passed")
        self.assertEqual(preceding["suites"]["isolated_2026_12_06"]["pipeline_exact_count"], 55)
        self.assertEqual(manifest["original_v8_ci_evaluation"]["quality_status"], "failed")
        self.assertEqual(manifest["original_v9_ci_evaluation"]["suites"]["isolated_2026_12_06"]["pipeline_exact_count"], 53)
        self.assertEqual(manifest["original_v9_ci_evaluation"],
                         module.read(self.root / module.PREVIOUS)["previous_ci_evaluation"])
        self.assertIn((module.V10_RESIDUAL_REVIEW / "complete-review.json").as_posix(),
                      manifest["historical_evaluation_files_sha256"])
        for path in (self.root / module.PREVIOUS_BUNDLE).rglob("*"):
            if path.is_file():
                self.assertEqual(manifest["historical_evaluation_files_sha256"][path.relative_to(self.root).as_posix()],
                                 module.sha(path))

    def assert_replay_rejects_relabelled_audit(self, audit_path, hash_constant, verify):
        path = self.root / audit_path
        original_bytes, original = path.read_bytes(), module.read(path)
        mutations = (
            lambda value: value.update(model_quality_status="passed" if value["model_quality_status"] == "failed" else "failed"),
            lambda value: value.update(complete_model_report_coverage=False),
            lambda value: value["results"].pop("integration"),
            lambda value: value["results"]["integration"].update(accepted=not value["results"]["integration"]["accepted"]),
            lambda value: value.update(head_sha=module.V6_EVALUATED_COMMIT),
            lambda value: value.update(new_model_inference=True),
        )
        try:
            for index, mutate in enumerate(mutations):
                changed = copy.deepcopy(original)
                mutate(changed)
                write(path, changed)
                with self.subTest(mutation=index), \
                     mock.patch.object(module, hash_constant, module.sha(path)), self.assertRaises(ValueError):
                    verify(self.root)
        finally:
            path.write_bytes(original_bytes)

    def test_v7_replay_cannot_relabel_status_or_omit_a_report_after_rebinding_audit_hash(self):
        self.assert_replay_rejects_relabelled_audit(module.V7_AUDIT, "V7_AUDIT_SHA256", module.original_v7_ci_evaluation)

    def test_v8_replay_cannot_relabel_status_or_omit_a_report_after_rebinding_audit_hash(self):
        self.assert_replay_rejects_relabelled_audit(module.V8_AUDIT, "V8_AUDIT_SHA256", module.original_v8_ci_evaluation)

    def test_v9_replay_cannot_relabel_status_or_omit_a_report_after_rebinding_audit_hash(self):
        self.assert_replay_rejects_relabelled_audit(module.V9_AUDIT, "V9_AUDIT_SHA256", module.original_v9_ci_evaluation)

    def test_v10_replay_cannot_relabel_status_or_omit_a_report_after_rebinding_audit_hash(self):
        self.assert_replay_rejects_relabelled_audit(module.PREVIOUS_AUDIT, "PREVIOUS_AUDIT_SHA256", module.previous_ci_evaluation)

    def test_changed_sources_workflows_canonical_inputs_or_archives_fail(self):
        names = ["concept_engine/selection_policy.py", "knowledge_service/evaluation_acceptance.py",
                 "validation/current_rag.py", ".github/workflows/rag-regression.yml",
                 module.GRAPH_INPUTS[-1], module.PREVIOUS.as_posix(),
                 *(source["archive"] for source in module.SUITES.values())]
        for name in names:
            path = self.root / name
            original = path.read_bytes()
            try:
                path.write_bytes(original + b" ")
                with self.subTest(path=name), self.assertRaises(ValueError):
                    module.verify(self.root)
            finally:
                path.write_bytes(original)

    def test_new_python_helper_cannot_escape_source_bindings(self):
        for directory in ("knowledge_service", "evidence_tools", "web_support"):
            path = self.root / directory / "new_helper.py"
            path.write_text("VALUE = 'not in the freeze'\n", encoding="utf-8")
            try:
                with self.subTest(directory=directory), \
                     self.assertRaisesRegex(ValueError, "implementation, helper, test or workflow"):
                    module.verify(self.root)
            finally:
                path.unlink()

    def test_manifest_cannot_relabel_exposure_model_or_relax_threshold(self):
        path = self.root / module.MANIFEST
        original = module.read(path)
        mutations = (
            lambda value: value.update(independent_holdout=True),
            lambda value: value.update(implementer_had_read_challenge_cases_at_freeze=False),
            lambda value: value.update(challenge_path="data/different.json"),
            lambda value: value["runtime_identity"].update(llm_digest="0" * 64),
            lambda value: value["runtime_identity"].update(llm_runtime_image="ollama/ollama:latest"),
            lambda value: value["validation"].update(live_regression_status="passed"),
            lambda value: value["suites"]["isolated_2026_12_06"]["thresholds"].update(min_end_to_end_exact_match=0.1),
            lambda value: value["suites"]["bilingual_2026_12_04"].update(original_quality_status="passed"),
        )
        for index, mutate in enumerate(mutations):
            value = copy.deepcopy(original)
            mutate(value)
            write(path, value)
            with self.subTest(mutation=index), self.assertRaises(ValueError):
                module.verify(self.root)
        write(path, original)

    def test_sealed_gold_or_protocol_change_is_rejected_against_original_zip(self):
        for suite, source in module.SUITES.items():
            for name in ("benchmark.json", "protocol.json"):
                path = self.root / source["package"] / name
                original = path.read_bytes()
                value = module.read(path)
                if name == "benchmark.json":
                    value["cases"][0]["relevant_ids"] = ["concept:substituted-gold"]
                else:
                    value["thresholds"]["min_correct_abstention_rate"] = 0.0
                write(path, value)
                with self.subTest(suite=suite, name=name), self.assertRaisesRegex(ValueError, "Sealed suite differs"):
                    module.suite_contract(suite, self.root)
                path.write_bytes(original)


class SyntheticLiveAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.graph = {"nodes": [
            {"id": "concept:alpha", "kind": "concept", "label": "Alpha", "description": "Alpha is an abstract dimensionless registry example."},
            {"id": "concept:beta", "kind": "concept", "label": "Beta", "description": "Beta is a second abstract dimensionless registry example."}], "edges": []}
        self.thresholds = {"min_exact_match": 0.75, "min_end_to_end_exact_match": 0.85,
                           "max_invalid_rate": 0.02, "max_unavailable_rate": 0.0, "max_fallback_rate": 0.0,
                           "min_correct_abstention_rate": 0.85, "max_false_abstention_rate": 0.1}
        self.benchmark = {"schema": "keum.rag_selection_benchmark.v1", "version": "synthetic-current-harness",
                          "registry_text_sha256_at_authoring": module.digest(registry_text(self.graph)),
                          "registry_policy": "require_exact_snapshot", "cases": [
            {"id": "synthetic-positive", "query": "Give the registry descriptions of Alpha and Beta", "relevant_ids": ["concept:alpha", "concept:beta"],
             "candidate_ids": ["concept:alpha", "concept:beta"]},
            {"id": "synthetic-negative", "query": "Convert Alpha to kilograms", "relevant_ids": [], "candidate_ids": ["concept:alpha"]}],
            "pre_registration": {"thresholds": self.thresholds, "retrieval": "lexical", "k": 8}}
        self.metadata = {"models": [{"name": module.DEFAULT_LLM_MODEL, "digest": module.DEFAULT_LLM_DIGEST}]}
        self.metadata_file = self.root / "observed.json"
        write(self.metadata_file, self.metadata)
        container = [{"Config": {"Image": module.DEFAULT_OLLAMA_IMAGE},
                      "State": {"Running": True}, "Image": "sha256:" + "a" * 64}]
        image = [{"Id": "sha256:" + "a" * 64, "RepoDigests": [module.DEFAULT_OLLAMA_IMAGE]}]
        version = {"version": "synthetic-runtime-1"}
        for name, value in (("runtime-container.json", container), ("runtime-image.json", image),
                            ("ollama-version.json", version),
                            ("runtime-audit.json", audit_ollama_runtime(container, image, version))):
            write(self.root / name, value)
        write(self.root / "data/synthetic.json", self.benchmark)
        for name in ("data/catalog.json", "data/references.json"):
            write(self.root / name, {})
        for name in module.IMPLEMENTATION_FILES:
            path = self.root / "concept_engine" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((module.ROOT / "concept_engine" / name).read_bytes())
        self.contract = {"benchmark": "data/synthetic.json", "case_count": 2, "model": module.DEFAULT_LLM_MODEL,
                         "model_digest": module.DEFAULT_LLM_DIGEST, "evaluation_timeout_seconds": 1800,
                         "request_timeout_seconds": 60, "thresholds": self.thresholds, "retrieval": "lexical", "k": 8,
                         "original_archive_sha256": "a" * 64}
        self.verified = {"status": "verified", "manifest_sha256": "b" * 64,
                         "implementation_digest_sha256": "c" * 64,
                         "suites": {"bilingual_2026_12_04": self.contract}}
        self.env = mock.patch.dict(os.environ, {"KEUM_LLM_MODEL": module.DEFAULT_LLM_MODEL,
                                   "KEUM_LLM_RETRIES": "0", "KEUM_LLM_RESPONSE_FORMAT": "json_schema"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.builder = mock.patch.object(module, "build", return_value=self.graph)
        self.builder.start()
        self.addCleanup(self.builder.stop)

    def report(self, raw_error=False):
        def fake_endpoint(context):
            ids = (["concept:alpha"] if raw_error else ["concept:alpha", "concept:beta"]) if context["query"].startswith("Give") else []
            return json.dumps({"concept_ids": ids})
        result = module.evaluate(self.graph, self.benchmark, mode="live", retrieval="lexical", k=8,
                                 selector=fake_endpoint, timeout=1800, request_timeout=60, model_metadata=self.metadata)
        result.update(benchmark_file_sha256=module.sha(self.root / self.contract["benchmark"]),
                      input_files_sha256={name: module.sha(self.root / name) for name in ("data/catalog.json", "data/references.json")},
                      model_metadata_file_sha256=module.sha(self.metadata_file), configured_gates=copy.deepcopy(self.thresholds))
        result["gate_failures"] = check_gates(result, **self.thresholds)
        result["gates_passed"] = not result["gate_failures"]
        return result

    def test_raw_model_error_stays_failed_even_when_pipeline_repairs_it(self):
        report = self.report(raw_error=True)
        result = module.audit_report(report, self.contract, self.metadata, self.metadata_file, self.root)
        self.assertEqual(result["raw_exact_count"], 1)
        self.assertEqual(result["pipeline_exact_count"], 2)
        self.assertEqual(result["raw_completed_count"], 2)
        self.assertFalse(result["gates_passed"])
        self.assertIn("selection exact match", result["gate_failures"][0])

    def test_model_input_configuration_gold_response_and_metrics_substitutions_fail(self):
        original = self.report()
        mutations = (
            lambda value: value["model_identity"].update(digest="0" * 64),
            lambda value: value.update(model="substituted-model"),
            lambda value: value.update(benchmark_file_sha256="0" * 64),
            lambda value: value.update(model_metadata_file_sha256="0" * 64),
            lambda value: value.update(input_files_sha256={}),
            lambda value: value.update(implementation_sha256={}),
            lambda value: value["model_configuration"].update(retries=1),
            lambda value: value["model_configuration"].update(max_tokens=999),
            lambda value: value["configured_gates"].update(min_exact_match=0.0),
            lambda value: value["cases"][0].update(expected_ids=[]),
            lambda value: value["cases"][0]["selector_response"].update(response='{"concept_ids":[]}'),
            lambda value: value["selection_quality"]["quality"].update(exact_match=0.0),
            lambda value: value["cases"].pop(),
            lambda value: value.update(mode="offline"),
            lambda value: value.update(status="invented-status"),
        )
        for index, mutate in enumerate(mutations):
            changed = copy.deepcopy(original)
            mutate(changed)
            with self.subTest(mutation=index), self.assertRaises(ValueError):
                module.audit_report(changed, self.contract, self.metadata, self.metadata_file, self.root)

    def execute_fixture(self, report, *, exit_code=0, missing=False, error=None, changed_freeze=False,
                        change_runtime=False):
        output = self.root / "build" / ("run-" + str(len(list(self.root.glob("build/run-*")))))
        def execute(command, **kwargs):
            self.assertIn("--preregistered-gates", command)
            self.assertEqual(command[command.index("--k") + 1], "8")
            self.assertEqual(command[command.index("--retrieval") + 1], "lexical")
            self.assertEqual(kwargs["env"]["KEUM_LLM_RETRIES"], "0")
            self.assertEqual(kwargs["env"]["KEUM_LLM_RESPONSE_FORMAT"], "json_schema")
            if error is not None:
                raise error
            if not missing:
                write(output / "live.json", report)
                (output / "live.md").write_text("Synthetic full report fixture\n", encoding="utf-8")
            if change_runtime:
                write(self.root / "ollama-version.json", {"version": "changed-during-inference"})
            return subprocess.CompletedProcess(command, exit_code)
        verification = [self.verified, dict(self.verified, manifest_sha256="d" * 64)] if changed_freeze else [self.verified, self.verified]
        with mock.patch.object(module, "verify", side_effect=verification), \
             mock.patch.object(module, "checkout_sha", return_value="e" * 40), \
             mock.patch.object(module.subprocess, "run", side_effect=execute):
            result = module.run("bilingual_2026_12_04", output, self.metadata_file, self.root)
        self.assertEqual(module.read(output / "summary.json"), result)
        self.assertEqual((output / "observed-model-metadata.json").read_bytes(), self.metadata_file.read_bytes())
        return result, output

    def test_successful_run_retains_complete_raw_responses_and_strict_replay(self):
        report = self.report()
        result, output = self.execute_fixture(report)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(module.read(output / "live.json"), report)
        self.assertEqual(result["recorded_response_audit"]["raw_completed_count"], 2)
        self.assertTrue(result["new_model_inference"])
        self.assertFalse(result["independent_holdout"])
        self.assertEqual(result["original_quality_status"], "failed")
        self.assertEqual(result["files_sha256"]["live.json"], module.sha(output / "live.json"))
        runtime = module.audit_run_runtime(result, output / "runtime")
        self.assertTrue(runtime["audit"]["current"])
        self.assertEqual(len(runtime["files_sha256"]), 4)

    def test_missing_or_changed_runtime_is_rejected_before_model_execution(self):
        path = self.root / "runtime-audit.json"
        path.unlink()
        output = self.root / "build/must-not-run"
        with mock.patch.object(module, "verify", return_value=self.verified), \
             mock.patch.object(module.subprocess, "run") as execute, self.assertRaises((OSError, ValueError)):
            module.run("bilingual_2026_12_04", output, self.metadata_file, self.root)
        execute.assert_not_called()
        self.assertFalse(output.exists())

    def test_runtime_changes_during_inference_preserve_a_failed_result(self):
        result, output = self.execute_fixture(self.report(), change_runtime=True)
        self.assertEqual(result["status"], "failed")
        self.assertIsNotNone(result["audit_error"])
        self.assertEqual(module.read(output / "runtime/ollama-version.json"),
                         {"version": "synthetic-runtime-1"})
        self.assertTrue(result["new_model_inference"])

    def test_retained_run_cannot_omit_or_substitute_runtime_bindings(self):
        result, output = self.execute_fixture(self.report())
        for mutate in (lambda value: value.pop("runtime_evidence"),
                       lambda value: value["files_sha256"].pop("runtime/runtime-image.json"),
                       lambda value: value["runtime_evidence"]["audit"].update(version="invented")):
            changed = copy.deepcopy(result)
            mutate(changed)
            with self.assertRaisesRegex(ValueError, "runtime"):
                module.audit_run_runtime(changed, output / "runtime")

    def test_quality_failure_cannot_be_hidden_by_zero_process_exit(self):
        report = self.report(raw_error=True)
        result, output = self.execute_fixture(report, exit_code=0)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["recorded_response_audit"]["gates_passed"])
        self.assertEqual(module.read(output / "live.json"), report)

    def test_report_changed_after_audit_cannot_bind_unverified_bytes_as_passed(self):
        real_audit = module.audit_report
        def mutate_after_audit(report, contract, metadata, metadata_file, root):
            replay = real_audit(report, contract, metadata, metadata_file, root)
            changed = copy.deepcopy(report)
            changed["cases"][0]["selector_response"]["response"] = '{"concept_ids":[]}'
            write(metadata_file.parent / "live.json", changed)
            return replay
        with mock.patch.object(module, "audit_report", side_effect=mutate_after_audit):
            result, output = self.execute_fixture(self.report())
        self.assertEqual(result["status"], "failed")
        self.assertIn("Captured live report changed", result["audit_error"])
        self.assertNotEqual(result["audited_report_sha256"], result["files_sha256"]["live.json"])
        self.assertEqual(result["files_sha256"]["live.json"], module.sha(output / "live.json"))

    def test_missing_outputs_timeout_changed_freeze_and_bad_metadata_preserve_failure(self):
        for kwargs in ({"missing": True}, {"error": subprocess.TimeoutExpired("synthetic", 1)},
                       {"changed_freeze": True}, {"exit_code": 2}):
            with self.subTest(kwargs=kwargs):
                result, output = self.execute_fixture(self.report(), **kwargs)
                self.assertEqual(result["status"], "failed")
                self.assertTrue((output / "evaluation.log").exists())
        bad = self.report()
        bad["model_identity"]["digest"] = "0" * 64
        result, output = self.execute_fixture(bad)
        self.assertEqual(result["status"], "failed")
        self.assertIn("model identity", result["audit_error"])
        self.assertEqual(module.read(output / "live.json"), bad)

    def test_wrong_observed_model_is_rejected_before_output_or_model_execution(self):
        write(self.metadata_file, {"models": [{"name": module.DEFAULT_LLM_MODEL, "digest": "0" * 64}]})
        output = self.root / "build/must-not-exist"
        with mock.patch.object(module, "verify", return_value=self.verified), \
             mock.patch.object(module.subprocess, "run") as execute, \
             self.assertRaisesRegex(ValueError, "Observed model differs"):
            module.run("bilingual_2026_12_04", output, self.metadata_file, self.root)
        execute.assert_not_called()
        self.assertFalse(output.exists())

    def test_malformed_report_shape_still_preserves_failed_summary(self):
        for malformed in ([], {"model_identity": {}}, dict(self.report(), selection_quality=["not metrics"])):
            with self.subTest(malformed=type(malformed).__name__):
                result, output = self.execute_fixture(malformed)
                self.assertEqual(result["status"], "failed")
                self.assertFalse(result["new_model_inference"])
                self.assertEqual(result["model_execution_evidence_status"], "unverifiable")
                self.assertEqual(module.read(output / "live.json"), malformed)

    def test_offline_never_claims_model_quality_or_creates_model_calls(self):
        output = self.root / "build/offline.json"
        with mock.patch.object(module, "verify", return_value=self.verified), \
             mock.patch("evaluate_selection.select_evidence", side_effect=AssertionError("Offline cannot call a model")):
            result = module.offline("bilingual_2026_12_04", output, self.root)
        self.assertFalse(result["new_model_inference"])
        self.assertEqual(result["model_quality_status"], "not_evaluated")
        self.assertIsNone(module.read(output)["selection_quality"])

    def test_cli_returns_nonzero_for_preserved_failure(self):
        with mock.patch.object(module, "run", return_value={"status": "failed"}), redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(["run", "--suite", "bilingual_2026_12_04", "--observed-metadata", "observed.json",
                                          "--runtime-dir", "build/runtime", "--output", "build/inference"]), 1)

    def test_output_paths_preserve_existing_results_and_bound_inputs(self):
        for path in (self.metadata_file, self.root / "data/new.json", self.root / "validation/new.json",
                     self.root / "evidence_tools/new.json"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                module.output_location(path, self.root)


if __name__ == "__main__":
    unittest.main()

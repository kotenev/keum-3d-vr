"""Adversarial checks for preserved PR18 bytes and explicitly declared repairs."""
import copy
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from completion_tools import failure_followup_transition as transition
from completion_tools import portability_revision_transition, portability_scope_transition, research_scope_transition, scope, snapshots


class FailureFollowupTransitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        names = {transition.BASELINE_SCOPE,
                 transition.ARCHIVE + "/research-scope-2026-12-11-portability-v2.json"}
        names.update(transition.ARCHIVE + "/source/" + name for name in transition.ALLOWED_REPLACEMENTS)
        for old in (portability_revision_transition, portability_scope_transition, research_scope_transition):
            names.update(old.IMMUTABLE_FILES_SHA256)
        for name in names:
            target = cls.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(transition.ROOT / name, target)
        cls.old_bytes = {name: (cls.root / name).read_bytes() for name in names}
        cls.previous = transition.baseline(cls.root)

    def setUp(self):
        self.current = dict(self.previous["files_sha256"])
        for name in (*transition.ALLOWED_REPLACEMENTS, *transition.ALLOWED_ADDITIONS):
            self.current[name] = hashlib.sha256(("fixture:" + name).encode()).hexdigest()

    def compare(self):
        return transition.compare_current(self.root, self.current)

    def test_explicit_replacements_and_additions_retain_the_exact_baseline(self):
        report = self.compare()
        self.assertEqual(report["previous_source_count"], 445)
        self.assertEqual(report["unchanged_previous_source_count"], 445 - len(transition.ALLOWED_REPLACEMENTS))
        self.assertEqual(set(report["replaced_sources"]), set(transition.ALLOWED_REPLACEMENTS))
        self.assertEqual(set(report["added_sources_sha256"]), set(transition.ALLOWED_ADDITIONS))
        self.assertEqual(report["original_input_count"], 1791)
        self.assertFalse(report["scientific_acceptance_asserted"])
        self.assertFalse(report["historical_scientific_evidence_modified"])
        self.assertFalse((self.root / transition.NEW_SCOPE).exists())
        self.assertEqual(self.old_bytes, {name: (self.root / name).read_bytes() for name in self.old_bytes})

    def test_every_inherited_evidence_binding_remains_identical(self):
        result = transition.original_input_bindings(self.root, self.current)
        for name, value in self.previous["original_inputs_sha256"].items():
            self.assertEqual(result[name], value)
        for name in transition.ALLOWED_REPLACEMENTS:
            self.assertEqual(result[transition.ARCHIVE + "/source/" + name], self.previous["files_sha256"][name])

    def test_undeclared_policy_or_scientific_source_change_is_rejected(self):
        for name in ("concept_engine/selection_policy.py", "research_tools/atmosphere_time_height.py",
                     "research_tools/independent_ozone_refinement_audit.py"):
            with self.subTest(name=name):
                original = self.current[name]
                self.current[name] = "e" * 64
                with self.assertRaisesRegex(ValueError, "undeclared source replacement"):
                    self.compare()
                self.current[name] = original

    def test_removal_of_any_previous_source_is_rejected(self):
        del self.current["concept_engine/selection_policy.py"]
        with self.assertRaisesRegex(ValueError, "source removed"):
            self.compare()

    def test_an_extra_or_missing_source_addition_is_rejected(self):
        self.current["research_tools/unreviewed.py"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "additions differ"):
            self.compare()
        del self.current["research_tools/unreviewed.py"]
        del self.current[transition.ALLOWED_ADDITIONS[0]]
        with self.assertRaisesRegex(ValueError, "additions differ"):
            self.compare()

    def test_original_source_archive_cannot_be_replaced(self):
        for name in transition.ALLOWED_REPLACEMENTS:
            path = self.root / transition.ARCHIVE / "source" / name
            original = path.read_bytes()
            try:
                path.write_bytes(original + b"\n# altered\n")
                with self.assertRaisesRegex(ValueError, "archived or inherited input changed"):
                    self.compare()
            finally:
                path.write_bytes(original)

    def test_rehashing_old_freeze_cannot_relabel_history(self):
        path = self.root / transition.BASELINE_SCOPE
        original = path.read_bytes()
        try:
            altered = copy.deepcopy(self.previous)
            altered["files_sha256"]["concept_engine/selection_policy.py"] = "f" * 64
            altered["source_digest_sha256"] = transition.digest(altered["files_sha256"])
            path.write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, "published PR18 freeze changed"):
                self.compare()
        finally:
            path.write_bytes(original)

    def test_historical_verifiers_are_scoped_to_the_published_inventory(self):
        result = self.compare()
        reports = result["historical_transitions"]
        self.assertEqual(set(reports), {"pr17_to_research", "portability", "portability_revision"})
        self.assertTrue(all(r["current_source_count"] == 445 for r in reports.values()))
        self.assertGreater(result["current_source_count"], 445)

    def test_current_inventory_rejects_unsafe_paths_and_non_hash_values(self):
        for name, value in (("../escape.py", "a" * 64), ("research_tools/invalid.py", "invalid")):
            with self.subTest(name=name):
                self.current[name] = value
                with self.assertRaises(ValueError):
                    self.compare()
                del self.current[name]

    def test_missing_and_symlinked_archive_are_rejected(self):
        name = transition.ALLOWED_REPLACEMENTS[0]
        path = self.root / transition.ARCHIVE / "source" / name
        original = path.read_bytes()
        try:
            path.unlink()
            with self.assertRaises(ValueError):
                self.compare()
            same = self.root / "same-content.yml"
            same.write_bytes(original)
            path.symlink_to(same)
            with self.assertRaisesRegex(ValueError, "symlink"):
                self.compare()
        finally:
            path.unlink(missing_ok=True)
            path.write_bytes(original)

    def test_successor_cannot_reuse_published_freeze(self):
        with mock.patch.object(scope, "EXTENSION", Path(transition.BASELINE_SCOPE)):
            with self.assertRaisesRegex(ValueError, "separate successor freeze"):
                transition.verify(self.root)

    def test_both_pinned_trees_read_the_original_shared_http_sources(self):
        expected = {
            "main": set(snapshots.LATER_RETAINED_FILES),
            "selector": {
                "concept_engine/audit_online_bibliography.py",
                "concept_engine/discover_bibliography.py",
                "concept_engine/reconcile_sources.py",
            },
        }
        for source in snapshots.PINNED:
            rows = {row["path"]: row for row in snapshots.inventory(source)["files"]}
            self.assertEqual(set(rows) & set(snapshots.LATER_RETAINED_FILES), expected[source])
            for name in sorted(expected[source]):
                archive = snapshots.LATER_RETAINED_FILES[name]
                with self.subTest(source=source, name=name):
                    row = rows[name]
                    self.assertFalse(row["retained"])
                    raw = snapshots.original_bytes(source, row)
                    self.assertEqual(raw, (snapshots.ROOT / archive).read_bytes())
                    self.assertEqual(snapshots.git_hash("blob", raw), row["blob"])
                    self.assertEqual(snapshots.sha256(raw), row["sha256"])

    def test_shared_source_archive_still_obeys_original_hash_and_size(self):
        name, archive = next(iter(snapshots.LATER_RETAINED_FILES.items()))
        row = next(row for row in snapshots.inventory("main")["files"] if row["path"] == name)
        target = self.root / archive
        original = target.read_bytes()
        try:
            target.write_bytes(original + b"\n")
            with self.assertRaisesRegex(ValueError, "historical file bytes changed"):
                snapshots.original_bytes("main", row, self.root)
        finally:
            target.write_bytes(original)


class FollowupInputSealTests(unittest.TestCase):
    """Use small, complete payloads to attack the real seal and source freeze."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in transition.REQUIRED_FOLLOWUP_INPUTS:
            self.write(name, b"retained fixture payload\n")
        for index_name in transition.BUNDLE_INDEXES:
            member = (Path(index_name).parent / "fixture-member.bin").as_posix()
            self.write(member, b"indexed original response\n")
            self.write_json(index_name, {"files": {"fixture-member.bin": self.binding(member)}})
        bib = transition.FOLLOWUP_DIRECTORY + "/bibliography/github-run-48818009145"
        part = bib + "/source-artifact.zip.part-01"
        log = bib + "/job-150098882967.log"
        self.write(part, b"small retained ZIP fixture")
        self.write(log, b"preserved failed job\n")
        self.write_json(bib + "/receipt.json", {"parts": [{"path": part, **self.binding(part)}],
            "job_log": {"path": log, **self.binding(log)}, "files": {}})
        self.campaign = transition.FOLLOWUP_DIRECTORY + "/ozone-knot-aligned"
        source = self.campaign + "/executed-sources/research_tools/fixture.py"
        self.write(source, b"# preserved executed physics source\n")
        plan = {"schema": "keum.ozone-knot-aligned.v1", "tasks": {name: {} for name in transition.OZONE_TASKS},
                "sources_sha256": {"research_tools/fixture.py": self.binding(source)["sha256"]}}
        plan["plan_sha256"] = transition.digest(plan)
        self.write_json(self.campaign + "/plan.json", plan)
        for name in transition.OZONE_TASKS:
            relative = "results/" + name + ".json.gz.part000"
            path = self.campaign + "/" + relative
            self.write(path, ("complete payload fixture " + name).encode())
            binding = self.binding(path)
            self.write_json(self.campaign + "/receipts/" + name + ".json", {
                "task": name, "plan_sha256": plan["plan_sha256"], "compressed_bytes": binding["bytes"],
                "parts": [{"path": relative, **binding}]})
            self.write_json(self.campaign + "/summaries/" + name + ".json", {"task": name})
        self.write_json(self.campaign + "/report.json", {"completed_runs": 8, "plan_sha256": plan["plan_sha256"],
            "ozone_conditional_height_gate_passed": False, "ozone_height_and_controls_passed": False})

    def write(self, name, raw):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        return target

    def write_json(self, name, value):
        return self.write(name, (json.dumps(value, sort_keys=True) + "\n").encode())

    def binding(self, name):
        raw = (self.root / name).read_bytes()
        return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}

    def test_complete_seal_binds_executable_data_and_negative_results(self):
        report = transition.seal_inputs(self.root)
        bindings = transition.followup_input_bindings(self.root)
        evaluator = transition.FOLLOWUP_DIRECTORY + "/selector-second-challenge/evaluate.py"
        self.assertFalse(scope.is_source(evaluator))
        self.assertEqual(bindings[evaluator], self.binding(evaluator)["sha256"])
        self.assertIn(transition.INPUT_MANIFEST, bindings)
        self.assertTrue(set(transition.REQUIRED_FOLLOWUP_INPUTS).issubset(bindings))
        self.assertFalse(report["scientific_acceptance_asserted"])
        self.assertEqual(report["new_input_count"], len(bindings) - 1)

    def test_no_manifest_is_never_treated_as_an_empty_optional_input_set(self):
        with self.assertRaisesRegex(ValueError, "missing regular file"):
            transition.followup_input_bindings(self.root)

    def test_missing_critical_inputs_block_sealing_without_creating_a_manifest(self):
        names = ["selector-second-challenge/evaluate.py", "selector-second-challenge/suite.json",
                 "primary-passages/supplement.json", "bibliography/metadata-revision/review.json",
                 "ozone-knot-aligned/report.json"]
        for suffix in names:
            path = self.root / transition.FOLLOWUP_DIRECTORY / suffix
            original = path.read_bytes()
            with self.subTest(path=suffix):
                try:
                    path.unlink()
                    with self.assertRaisesRegex(ValueError, "critical follow-up inputs missing"):
                        transition.seal_inputs(self.root)
                    self.assertFalse((self.root / transition.INPUT_MANIFEST).exists())
                finally:
                    path.write_bytes(original)

    def test_all_eight_receipts_and_full_parts_are_required(self):
        for relative in ("receipts/r4_time-control.json", "results/r4_time-control.json.gz.part000"):
            path = self.root / self.campaign / relative
            original = path.read_bytes()
            with self.subTest(path=relative):
                try:
                    path.unlink()
                    with self.assertRaisesRegex(ValueError, "receipt set|payload part"):
                        transition.seal_inputs(self.root)
                finally:
                    path.write_bytes(original)

    def test_receipt_identity_and_part_order_cannot_hide_missing_calculations(self):
        path = self.root / self.campaign / "receipts/r4_height.json"
        receipt = json.loads(path.read_bytes())
        receipt["parts"][0]["path"] = "results/r3_height.json.gz.part000"
        path.write_text(json.dumps(receipt))
        with self.assertRaisesRegex(ValueError, "missing, reordered, or external"):
            transition.seal_inputs(self.root)

    def test_undeclared_ozone_payload_cannot_be_sealed(self):
        self.write(self.campaign + "/results/unplanned.json.gz.part000", b"extra")
        with self.assertRaisesRegex(ValueError, "unreceipted ozone"):
            transition.seal_inputs(self.root)

    def test_complete_file_count_cannot_replace_the_complete_campaign_report(self):
        path = self.root / self.campaign / "report.json"
        report = json.loads(path.read_bytes()); report["completed_runs"] = 2
        path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "complete ozone report"):
            transition.seal_inputs(self.root)

    def test_missing_archived_evaluator_source_or_bibliography_part_blocks_seal(self):
        names = [transition.FOLLOWUP_DIRECTORY + "/selector-second-challenge/fixture-member.bin",
                 transition.FOLLOWUP_DIRECTORY + "/bibliography/github-run-48818009145/source-artifact.zip.part-01",
                 self.campaign + "/executed-sources/research_tools/fixture.py"]
        for name in names:
            path = self.root / name; original = path.read_bytes()
            with self.subTest(path=name):
                try:
                    path.unlink()
                    with self.assertRaisesRegex(ValueError, "missing or changed"):
                        transition.seal_inputs(self.root)
                finally:
                    path.write_bytes(original)

    def test_seal_cannot_be_overwritten_or_created_after_source_freeze(self):
        transition.seal_inputs(self.root)
        before = (self.root / transition.INPUT_MANIFEST).read_bytes()
        with self.assertRaisesRegex(ValueError, "never overwrite"):
            transition.seal_inputs(self.root)
        self.assertEqual((self.root / transition.INPUT_MANIFEST).read_bytes(), before)
        (self.root / transition.INPUT_MANIFEST).unlink()
        self.write_json(transition.NEW_SCOPE, {})
        with self.assertRaisesRegex(ValueError, "must precede"):
            transition.seal_inputs(self.root)

    def test_changed_deleted_or_extra_new_inputs_fail_closed(self):
        ordinary = transition.FOLLOWUP_DIRECTORY + "/retained-failure.log"
        path = self.write(ordinary, b"failed before correction\n")
        transition.seal_inputs(self.root)
        original = path.read_bytes()
        for kind in ("changed", "deleted", "extra"):
            with self.subTest(kind=kind):
                extra = self.root / transition.FOLLOWUP_DIRECTORY / "unreviewed-extra.json"
                try:
                    if kind == "changed": path.write_bytes(b"now marked passed\n")
                    elif kind == "deleted": path.unlink()
                    else: extra.write_bytes(b"{}")
                    with self.assertRaisesRegex(ValueError, "sealed follow-up input set or bytes changed"):
                        transition.followup_input_bindings(self.root)
                finally:
                    path.write_bytes(original)
                    extra.unlink(missing_ok=True)

    def test_symlinked_payload_or_directory_is_not_silently_omitted(self):
        for kind in ("file", "directory"):
            with self.subTest(kind=kind):
                link = self.root / transition.FOLLOWUP_DIRECTORY / "foreign"
                target = self.write("external-file", b"elsewhere") if kind == "file" else self.root
                try:
                    link.symlink_to(target, target_is_directory=kind == "directory")
                    with self.assertRaisesRegex(ValueError, "symlink"):
                        transition.followup_input_inventory(self.root)
                finally:
                    link.unlink()

    def test_only_named_post_seal_and_runtime_artifacts_can_grow(self):
        transition.seal_inputs(self.root)
        before = transition.followup_input_bindings(self.root)
        for prefix in transition.POST_SEAL_DIRECTORIES:
            self.write(prefix + "/diagnostic.json", b"{}")
        for relative in ("__pycache__/evaluate.cpython-312.pyc", "module.pyc", "write.json.tmp", "download.partial"):
            self.write(transition.FOLLOWUP_DIRECTORY + "/" + relative, b"runtime-only")
        self.assertEqual(transition.followup_input_bindings(self.root), before)
        self.write(transition.FOLLOWUP_DIRECTORY + "/post-seal-ci-sibling/extra.json", b"{}")
        with self.assertRaisesRegex(ValueError, "sealed follow-up input set"):
            transition.followup_input_bindings(self.root)

    def test_scope_freeze_rejects_rehashed_evaluator_or_rewritten_seal(self):
        transition.seal_inputs(self.root)
        # Isolate the older source checkpoints, not the input seal or the real
        # byte-scope verifier. Their own adversarial tests run above.
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(scope.workflows, "verify", return_value=[]))
            stack.enter_context(mock.patch.object(scope, "protected_source_files", return_value={}))
            stack.enter_context(mock.patch.object(scope, "source_files", return_value={"scripts/fixture.py": "a" * 64}))
            stack.enter_context(mock.patch.object(scope, "original_input_files", side_effect=transition.followup_input_bindings))
            scope.freeze(self.root)
            scope.verify_byte_scope(self.root)
            seal_path = self.root / transition.INPUT_MANIFEST
            original_seal = seal_path.read_bytes()
            evaluator = self.root / transition.FOLLOWUP_DIRECTORY / "selector-second-challenge/evaluate.py"
            original_evaluator = evaluator.read_bytes()
            for kind in ("evaluator_and_rehashed_seal", "seal_metadata_only"):
                with self.subTest(kind=kind):
                    try:
                        manifest = json.loads(original_seal)
                        if kind == "evaluator_and_rehashed_seal":
                            evaluator.write_bytes(original_evaluator + b"# changed scorer\n")
                            files, required = transition.followup_input_inventory(self.root)
                            manifest.update(files=files, required_inputs=required, input_digest_sha256=transition.digest(files))
                        else:
                            manifest["sealed_at_utc"] = "2099-01-01T00:00:00+00:00"
                        seal_path.write_text(json.dumps(manifest))
                        # Self-consistency alone accepts this, but the committed
                        # successor freeze also pins the seal bytes and rejects it.
                        transition.followup_input_bindings(self.root)
                        with self.assertRaisesRegex(ValueError, "composition input set changed"):
                            scope.verify_byte_scope(self.root)
                    finally:
                        evaluator.write_bytes(original_evaluator)
                        seal_path.write_bytes(original_seal)


if __name__ == "__main__":
    unittest.main()

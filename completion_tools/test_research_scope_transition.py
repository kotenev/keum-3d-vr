"""Preservation and adversarial tests for the published-to-research transition."""
import copy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from completion_tools import research_scope_transition as transition
from completion_tools import scope


class ResearchScopeTransitionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in transition.IMMUTABLE_FILES_SHA256:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(transition.ROOT / name, target)
        self.before = {name: (self.root / name).read_bytes()
                       for name in transition.IMMUTABLE_FILES_SHA256}
        self.previous = json.loads(self.before[transition.PREVIOUS_SCOPE])
        # A hash inventory fixture, not a new source freeze or an executed model.
        self.current = dict(self.previous["files_sha256"])
        self.current["completion_tools/scope.py"] = "b" * 64
        self.current["research_tools/synthetic_added.py"] = "a" * 64

    def compare(self):
        return transition.compare_current(self.root, self.current)

    def test_allowed_replacement_and_every_addition_are_explicit_and_read_only(self):
        result = self.compare()
        self.assertEqual(result["status"], "permitted_transition")
        self.assertEqual(result["previous_source_count"], 390)
        self.assertEqual(result["current_source_count"], 391)
        self.assertEqual(result["unchanged_previous_source_count"], 389)
        self.assertEqual(set(result["replaced_sources"]), {"completion_tools/scope.py"})
        self.assertEqual(result["added_sources_sha256"], {"research_tools/synthetic_added.py": "a" * 64})
        self.assertEqual(result["removed_sources"], [])
        self.assertFalse(result["historical_artifacts_modified"])
        self.assertFalse(result["new_model_inference"])
        self.assertEqual(result["solver_calls"], 0)
        self.assertEqual(self.before, {name: (self.root / name).read_bytes() for name in self.before})
        self.assertEqual(sorted(self.before), sorted(p.relative_to(self.root).as_posix()
                                                   for p in self.root.rglob("*") if p.is_file()))

    def test_any_previous_source_removal_is_rejected(self):
        del self.current["research_tools/atmosphere_time_height.py"]
        with self.assertRaisesRegex(ValueError, "published source removed"):
            self.compare()

    def test_previously_new_pr17_sources_cannot_be_modified(self):
        # These were additions in current-scope, outside the two older snapshots.
        for name in ("completion_tools/workflows.py", "completion_tools/rag_runner.py"):
            with self.subTest(name=name):
                original = self.current[name]
                self.current[name] = "e" * 64
                with self.assertRaisesRegex(ValueError, "undeclared published source replacement"):
                    self.compare()
                self.current[name] = original

    def test_each_pinned_manifest_or_verifier_rejects_changed_bytes(self):
        for name, old in self.before.items():
            with self.subTest(name=name):
                (self.root / name).write_bytes(old + b"\n")
                with self.assertRaisesRegex(ValueError, "immutable published composition changed"):
                    self.compare()
                (self.root / name).write_bytes(old)

    def test_rehashing_both_old_scopes_cannot_relabel_the_published_checkpoint(self):
        altered = copy.deepcopy(self.previous)
        altered["files_sha256"]["completion_tools/workflows.py"] = "f" * 64
        altered["source_digest_sha256"] = transition.digest(altered["files_sha256"])
        raw = json.dumps(altered).encode()
        for name in (transition.PREVIOUS_SCOPE, transition.ARCHIVED_SCOPE):
            (self.root / name).write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "immutable published composition changed"):
            self.compare()

    def test_missing_and_symlinked_historical_evidence_are_rejected(self):
        path = self.root / transition.ARCHIVED_VERIFIER
        path.unlink()
        with self.assertRaisesRegex(ValueError, "missing regular file"):
            self.compare()
        real = self.root / "same-bytes.py"
        real.write_bytes(self.before[transition.ARCHIVED_VERIFIER])
        path.symlink_to(real)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.compare()

    def test_malformed_current_inventory_is_rejected(self):
        for name, value in (("../outside.py", "a" * 64),
                            ("research_tools/another.py", "not-a-sha256")):
            with self.subTest(name=name):
                self.current[name] = value
                with self.assertRaises(ValueError):
                    self.compare()
                del self.current[name]

    def test_scope_input_contract_includes_all_four_fixed_historical_bindings(self):
        bindings = scope.original_input_files(transition.ROOT)
        for name, expected in transition.IMMUTABLE_FILES_SHA256.items():
            self.assertEqual(bindings[name], expected)

    def frozen_manifest_fixture(self):
        manifest = {
            "files_sha256": self.current,
            "source_digest_sha256": transition.digest(self.current),
            "original_inputs_sha256": dict(transition.IMMUTABLE_FILES_SHA256),
            "new_source_files": ["research_tools/synthetic_added.py"],
        }
        target = self.root / scope.EXTENSION
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(manifest), encoding="utf-8")
        return manifest

    def verify_with_scope_fixture(self, manifest):
        # Test transition-to-freeze binding after the independently tested scope
        # verifier, without constructing or freezing a real repository snapshot.
        with mock.patch.object(scope, "verify_byte_scope", return_value=(manifest, {})), \
                mock.patch.object(scope, "source_files", return_value=self.current):
            return transition.verify(self.root)

    def test_verified_new_freeze_reports_its_identity_and_all_previous_bindings(self):
        manifest = self.frozen_manifest_fixture()
        result = self.verify_with_scope_fixture(manifest)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["new_scope"], scope.EXTENSION.as_posix())
        self.assertEqual(result["new_scope_sha256"], scope.file_sha(self.root, scope.EXTENSION.as_posix()))
        self.assertTrue(result["new_freeze_binds_all_previous_artifacts"])
        self.assertTrue(result["all_additions_declared_in_new_freeze"])

    def test_new_freeze_cannot_omit_a_prior_binding_or_added_source(self):
        for mutation, message in (
            (lambda m: m["original_inputs_sha256"].pop(transition.PREVIOUS_SCOPE), "immutable previous composition binding"),
            (lambda m: m.update(new_source_files=[]), "source added since"),
            (lambda m: m.update(source_digest_sha256="0" * 64), "exact current inventory"),
        ):
            with self.subTest(message=message):
                manifest = self.frozen_manifest_fixture()
                mutation(manifest)
                with self.assertRaisesRegex(ValueError, message):
                    self.verify_with_scope_fixture(manifest)

    def test_cli_retains_failure_and_returns_nonzero_without_creating_a_freeze(self):
        before = {p.relative_to(self.root).as_posix(): p.read_bytes()
                  for p in self.root.rglob("*") if p.is_file()}
        stream = io.StringIO()
        with mock.patch.object(transition, "verify", side_effect=ValueError("changed source")), \
                redirect_stdout(stream):
            status = transition.main(["verify", "--root", str(self.root)])
        result = json.loads(stream.getvalue())
        self.assertEqual(status, 1)
        self.assertEqual(result["status"], "failed")
        self.assertIn("changed source", result["error"])
        self.assertFalse((self.root / scope.EXTENSION).exists())
        self.assertEqual(before, {p.relative_to(self.root).as_posix(): p.read_bytes()
                                  for p in self.root.rglob("*") if p.is_file()})


if __name__ == "__main__":
    unittest.main()

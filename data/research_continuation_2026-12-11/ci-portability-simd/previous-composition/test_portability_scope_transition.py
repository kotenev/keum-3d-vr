"""Adversarial checks for preserving the published 438-source composition."""
import copy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from completion_tools import portability_scope_transition as transition
from completion_tools import scope


class PortabilityScopeTransitionTests(unittest.TestCase):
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
        # A hash inventory fixture; no real source or evidence file is changed.
        self.current = dict(self.previous["files_sha256"])
        self.current["completion_tools/scope.py"] = "a" * 64
        self.current[".github/workflows/research-evidence-2026-12-11.yml"] = "b" * 64
        self.added = "research_tools/independent_portability_test_fixture.py"
        self.current[self.added] = "c" * 64

    def compare(self):
        return transition.compare_current(self.root, self.current)

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def test_only_two_named_replacements_and_all_additions_are_reported(self):
        result = self.compare()
        self.assertEqual(result["previous_commit"], "1fea9a935df171101ee9fafe16de4fb27b245c97")
        self.assertEqual(result["previous_source_count"], 438)
        self.assertEqual(result["protected_previous_source_count"], 436)
        self.assertEqual(result["unchanged_previous_source_count"], 436)
        self.assertEqual(result["current_source_count"], 439)
        self.assertEqual(set(result["replaced_sources"]), set(transition.ALLOWED_REPLACEMENTS))
        self.assertEqual(result["added_sources_sha256"], {self.added: "c" * 64})
        self.assertEqual(result["removed_sources"], [])
        self.assertFalse(result["original_scientific_sources_changed"])
        self.assertFalse(result["historical_artifacts_modified"])
        self.assertEqual(result["solver_calls"], 0)
        self.assertEqual(self.files(), self.before)

    def test_436_protected_sources_include_new_scientific_and_guard_modules(self):
        for name in ("research_tools/atmosphere_carbon_chamber.py",
                     "research_tools/atmosphere_transport_benchmarks.py",
                     "research_tools/atmosphere_ozone_resolved.py",
                     "completion_tools/research_scope_transition.py"):
            with self.subTest(name=name):
                previous = self.current[name]
                self.current[name] = "e" * 64
                with self.assertRaisesRegex(ValueError, "undeclared replacement of a previous 438-scope source"):
                    self.compare()
                self.current[name] = previous

    def test_old_source_cannot_be_removed_and_reintroduced_under_an_alias(self):
        old = self.current.pop("research_tools/atmosphere_carbon_chamber.py")
        self.current["research_tools/carbon_chamber_alias.py"] = old
        with self.assertRaisesRegex(ValueError, "previous source removed"):
            self.compare()

    def test_every_prior_manifest_and_archived_replacement_is_immutable(self):
        for name, raw in self.before.items():
            with self.subTest(name=name):
                (self.root / name).write_bytes(raw + b"\n")
                with self.assertRaisesRegex(ValueError, "immutable previous composition changed"):
                    self.compare()
                (self.root / name).write_bytes(raw)

    def test_rehashing_both_438_manifests_cannot_relabel_the_previous_commit(self):
        changed = copy.deepcopy(self.previous)
        changed["files_sha256"]["research_tools/atmosphere_carbon_chamber.py"] = "f" * 64
        changed["source_digest_sha256"] = transition.digest(changed["files_sha256"])
        raw = json.dumps(changed).encode()
        for name in (transition.PREVIOUS_SCOPE, transition.ARCHIVED_SCOPE):
            (self.root / name).write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "immutable previous composition changed"):
            self.compare()

    def test_old_390_manifest_cannot_be_replaced_during_438_transition(self):
        (self.root / transition.EARLIER_SCOPE).write_bytes(b"{}\n")
        with self.assertRaisesRegex(ValueError, "immutable previous composition changed"):
            self.compare()

    def test_missing_and_symlinked_archive_files_are_rejected(self):
        target = self.root / transition.ARCHIVED_WORKFLOW
        target.unlink()
        with self.assertRaisesRegex(ValueError, "missing regular file"):
            self.compare()
        real = self.root / "same-workflow-bytes.yml"
        real.write_bytes(self.before[transition.ARCHIVED_WORKFLOW])
        target.symlink_to(real)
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

    def test_scope_input_contract_includes_both_manifests_and_all_archive_bindings(self):
        actual = scope.original_input_files(transition.ROOT)
        for name, expected in transition.IMMUTABLE_FILES_SHA256.items():
            self.assertEqual(actual[name], expected)
        self.assertEqual(scope.EXTENSION.as_posix(), transition.NEW_SCOPE)
        self.assertNotEqual(scope.EXTENSION.as_posix(), transition.PREVIOUS_SCOPE)

    def frozen_manifest_fixture(self):
        manifest = {"files_sha256": self.current,
                    "source_digest_sha256": transition.digest(self.current),
                    "original_inputs_sha256": dict(transition.IMMUTABLE_FILES_SHA256),
                    "new_source_files": [self.added]}
        target = self.root / scope.EXTENSION
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(manifest), encoding="utf-8")
        return manifest

    def verify_with_scope_fixture(self, manifest):
        # The existing scope verifier has separate byte-scope tests. This fixture
        # exercises the additional binding to the exact 438-source composition.
        with mock.patch.object(scope, "verify_byte_scope", return_value=(manifest, {})), \
                mock.patch.object(scope, "source_files", return_value=self.current):
            return transition.verify(self.root)

    def test_verified_new_freeze_reports_exact_preservation_and_its_own_identity(self):
        manifest = self.frozen_manifest_fixture()
        result = self.verify_with_scope_fixture(manifest)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["new_scope"], transition.NEW_SCOPE)
        self.assertEqual(result["new_scope_sha256"], scope.file_sha(self.root, transition.NEW_SCOPE))
        self.assertTrue(result["both_previous_manifests_preserved"])
        self.assertTrue(result["original_436_sources_preserved"])
        self.assertTrue(result["all_additions_declared_in_new_freeze"])

    def test_new_freeze_cannot_omit_a_prior_binding_or_added_source(self):
        for mutation, message in (
            (lambda m: m["original_inputs_sha256"].pop(transition.PREVIOUS_SCOPE), "immutable prior composition binding"),
            (lambda m: m["original_inputs_sha256"].pop(transition.ARCHIVED_WORKFLOW), "immutable prior composition binding"),
            (lambda m: m.update(new_source_files=[]), "declared source addition"),
            (lambda m: m.update(new_source_files=[self.added, self.added]), "declared source addition"),
            (lambda m: m.update(source_digest_sha256="0" * 64), "exact current inventory"),
        ):
            with self.subTest(message=message):
                manifest = self.frozen_manifest_fixture()
                mutation(manifest)
                with self.assertRaisesRegex(ValueError, message):
                    self.verify_with_scope_fixture(manifest)

    def test_reusing_the_previous_438_freeze_path_is_rejected(self):
        with mock.patch.object(scope, "EXTENSION", Path(transition.PREVIOUS_SCOPE)):
            with self.assertRaisesRegex(ValueError, "separate versioned portability freeze"):
                transition.verify(self.root)

    def test_cli_preflight_is_read_only_and_does_not_create_a_freeze(self):
        before = self.files()
        stream = io.StringIO()
        with mock.patch.object(scope, "source_files", return_value=self.current), redirect_stdout(stream):
            status = transition.main(["preflight", "--root", str(self.root)])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(stream.getvalue())["status"], "permitted_transition")
        self.assertEqual(self.files(), before)
        self.assertFalse((self.root / transition.NEW_SCOPE).exists())

    def test_cli_returns_nonzero_and_preserves_every_prior_file_on_failure(self):
        before = self.files()
        stream = io.StringIO()
        with mock.patch.object(transition, "verify", side_effect=ValueError("changed source")), redirect_stdout(stream):
            status = transition.main(["verify", "--root", str(self.root)])
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(stream.getvalue())["status"], "failed")
        self.assertEqual(self.files(), before)
        self.assertFalse((self.root / transition.NEW_SCOPE).exists())


if __name__ == "__main__":
    unittest.main()

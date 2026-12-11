"""Integrity regressions for CI provenance and immutable source replay."""
import copy
import gzip
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

from evidence_tools.bundle import (SCHEMA, archive_members, file_inventory,
                                    read, replay_reports, safe_path, sha,
                                    snapshot_commit, strict_json, verify)


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repository = self.root / "repository"
        self.repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repository, check=True)
        (self.repository / "source.txt").write_text("immutable source\n")
        subprocess.run(["git", "add", "source.txt"], cwd=self.repository, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "Baseline"], cwd=self.repository, check=True)
        self.head = self.git("rev-parse", "HEAD")
        self.tree = self.git("rev-parse", "HEAD^{tree}")
        self.package = self.root / "package"
        self.package.mkdir()
        self.checkout = subprocess.check_output([
            "git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit-tree", self.tree, "-p", self.head, "-m", "CI checkout"],
            cwd=self.repository, text=True).strip()
        self.write("checkout.json", {"sha": self.checkout, "tree": {"sha": self.tree},
                                     "parents": [{"sha": self.head}]})
        (self.package / "checkout.raw").write_bytes(subprocess.check_output(
            ["git", "cat-file", "commit", self.checkout], cwd=self.repository))
        run = {"id": 71, "run_attempt": 1, "path": ".github/workflows/test.yml",
               "repository": {"full_name": "example/repo"}, "head_sha": self.head,
               "status": "completed", "conclusion": "success",
               "html_url": "https://github.com/example/repo/actions/runs/71"}
        self.write("run.json", run)
        self.write("jobs.json", {"total_count": 1, "jobs": [{"id": 81, "run_id": 71,
                     "run_attempt": 1, "head_sha": self.head, "status": "completed", "conclusion": "success"}]})
        raw_log = (self.checkout + "\nRan 12 tests in 0.123s\nOK\n").encode()
        (self.package / "job.log.gz").write_bytes(gzip.compress(raw_log, mtime=0))
        self.write("report.json", {"status": "original_evidence_verified", "new_model_inference": False,
                                  "original_result": {"original_gate_status": "failed"}})
        with zipfile.ZipFile(self.package / "artifact.zip", "w") as archive:
            archive.writestr("report.json", (self.package / "report.json").read_bytes())
        raw = (self.package / "artifact.zip").read_bytes()
        artifact = {"id": 91, "size_in_bytes": len(raw), "digest": "sha256:" + sha(raw),
                    "workflow_run": {"id": 71, "head_sha": self.head}}
        self.write("artifacts.json", {"artifacts": [artifact]})
        self.bundle = {"schema": SCHEMA, "repository": "example/repo", "head_sha": self.head,
                       "head_tree_sha": self.tree, "checkout_sha": self.checkout,
                       "checkout_record": "checkout.json", "checkout_commit_object": "checkout.raw", "reports": [], "sources": [{
                           "name": "one", "run": "run.json", "jobs": "jobs.json", "run_id": 71,
                           "run_attempt": 1, "conclusion": "success", "workflow_path": run["path"],
                           "logs": [{"job_id": 81, "path": "job.log.gz", "sha256": sha(raw_log),
                                     "size_bytes": len(raw_log)}],
                           "artifacts": [{"metadata": "artifacts.json", "id": 91, "path": "artifact.zip",
                                          "sha256": sha(raw), "size_bytes": len(raw),
                                          "retained_members": {"report.json": "report.json"}}]}]}
        self.seal()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repository, text=True).strip()

    def write(self, name, value):
        (self.package / name).write_text(json.dumps(value), encoding="utf-8")

    def seal(self):
        self.bundle["files_sha256"] = file_inventory(self.package)
        self.write("bundle.json", self.bundle)

    def test_complete_source_and_denominator_from_log(self):
        result = verify(self.package, self.repository)
        self.assertEqual(result["status"], "retained_evidence_verified")
        self.assertEqual(result["sources"]["one"]["logs"][0]["observed_unittest_counts"], [12])
        self.assertTrue(result["sources"]["one"]["full_job_identity_available"])
        self.assertEqual(result["model_quality_status"], "not_evaluated")
        self.assertFalse(result["new_model_inference"])

    def test_corrupted_original_zip_rejected_even_with_resealed_file_inventory(self):
        path = self.package / "artifact.zip"
        path.write_bytes(path.read_bytes() + b"modified")
        self.seal()
        with self.assertRaisesRegex(ValueError, "Original artifact bytes differ"):
            verify(self.package, self.repository)

    def test_rewritten_extracted_report_cannot_replace_archived_member(self):
        self.write("report.json", {"status": "passed", "new_model_inference": True})
        self.seal()
        with self.assertRaisesRegex(ValueError, "Retained member differs"):
            verify(self.package, self.repository)

    def test_failed_job_cannot_be_promoted_by_run_and_manifest_success(self):
        value = read(self.package / "jobs.json")
        value["jobs"][0]["conclusion"] = "failure"
        self.write("jobs.json", value)
        self.seal()
        with self.assertRaisesRegex(ValueError, "Successful run contradicts"):
            verify(self.package, self.repository)

    def test_different_attempt_or_head_rejected(self):
        original = read(self.package / "jobs.json")
        for field, replacement in (("run_attempt", 2), ("head_sha", "b" * 40)):
            with self.subTest(field=field):
                value = copy.deepcopy(original)
                value["jobs"][0][field] = replacement
                self.write("jobs.json", value)
                self.seal()
                with self.assertRaisesRegex(ValueError, "different run, attempt or commit"):
                    verify(self.package, self.repository)

    def test_missing_jobs_rejected(self):
        value = read(self.package / "jobs.json")
        value["total_count"] = 2
        self.write("jobs.json", value)
        self.seal()
        with self.assertRaisesRegex(ValueError, "Incomplete or duplicate jobs"):
            verify(self.package, self.repository)

    def test_artifact_from_previous_attempt_is_rejected(self):
        value = read(self.package / "jobs.json")
        value["jobs"][0].update(started_at="2026-12-06T12:00:00Z", completed_at="2026-12-06T12:10:00Z")
        self.write("jobs.json", value)
        value = read(self.package / "artifacts.json")
        value["artifacts"][0]["created_at"] = "2026-12-06T11:00:00Z"
        self.write("artifacts.json", value)
        self.seal()
        with self.assertRaisesRegex(ValueError, "not created during the recorded job attempt"):
            verify(self.package, self.repository)

    def test_partial_passing_model_report_does_not_make_full_model_quality_pass(self):
        self.bundle["reports"] = [{"name": "one-suite", "kind": "rag", "suite": "bilingual_2026_12_04",
                                    "source": "one", "path": "report.json"}]
        self.seal()
        with patch("evidence_tools.bundle.replay_reports", return_value={"one-suite": {"gates_passed": True}}):
            result = verify(self.package, self.repository)
        self.assertEqual(result["model_quality_status"], "incomplete")
        self.assertFalse(result["complete_model_report_coverage"])

    def test_omitting_failed_matrix_sibling_cannot_promote_failed_source(self):
        value = read(self.package / "jobs.json")
        sibling = dict(value["jobs"][0], id=82, conclusion="failure")
        value["jobs"].append(sibling)
        value["total_count"] = 2
        self.write("jobs.json", value)
        value = read(self.package / "run.json")
        value["conclusion"] = "failure"
        self.write("run.json", value)
        self.bundle["sources"][0]["conclusion"] = "failure"
        self.bundle["reports"] = [{"name": "one-suite", "kind": "rag", "suite": "bilingual_2026_12_04",
                                    "source": "one", "path": "report.json"}]
        self.seal()
        with patch("evidence_tools.bundle.replay_reports", return_value={"one-suite": {"gates_passed": True}}):
            result = verify(self.package, self.repository)
        self.assertEqual(result["model_quality_status"], "failed")
        self.assertEqual(result["failed_model_sources"], ["one"])

    def test_resealed_api_record_cannot_replace_actual_checkout_tree(self):
        value = read(self.package / "checkout.json")
        value["parents"] = [{"sha": self.head}, {"sha": "b" * 40}]
        self.write("checkout.json", value)
        self.seal()
        with self.assertRaisesRegex(ValueError, "not the evaluated tree"):
            verify(self.package, self.repository)

    def test_fresh_clone_without_synthetic_merge_object_uses_retained_raw_object(self):
        clone = self.root / "fresh-clone"
        subprocess.run(["git", "clone", "--quiet", "--no-local", str(self.repository), str(clone)], check=True)
        missing = subprocess.run(["git", "cat-file", "-e", self.checkout], cwd=clone,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertNotEqual(missing.returncode, 0)
        result = verify(self.package, clone)
        self.assertEqual(result["checkout_sha"], self.checkout)
        self.assertEqual(result["head_tree_sha"], self.tree)

    def test_resealed_raw_merge_object_cannot_change_immutable_git_id(self):
        path = self.package / "checkout.raw"
        path.write_bytes(path.read_bytes() + b"modified\n")
        self.seal()
        with self.assertRaisesRegex(ValueError, "commit bytes differ from their immutable object ID"):
            verify(self.package, self.repository)

    def test_unanchored_report_cannot_enter_derived_results(self):
        self.write("summary.json", {"status": "passed"})
        self.bundle["reports"] = [{"name": "invented", "kind": "historical_replay", "source": "one", "path": "summary.json"}]
        self.seal()
        with self.assertRaisesRegex(ValueError, "not bound to an original artifact"):
            verify(self.package, self.repository)

    def test_runtime_evidence_must_come_from_original_artifact_of_the_model_run(self):
        self.bundle["reports"] = [{"name": "invented-runtime", "kind": "rag", "source": "one",
                                   "path": "report.json", "runtime_directory": "runtime"}]
        runtime = self.package / "runtime"
        runtime.mkdir()
        for filename in ("runtime-container.json", "runtime-image.json", "ollama-version.json", "runtime-audit.json"):
            (runtime / filename).write_text("{}")
        self.seal()
        with self.assertRaisesRegex(ValueError, "not bound to an original artifact.*runtime/"):
            verify(self.package, self.repository)

    def test_decoded_job_log_is_bound_separately(self):
        (self.package / "job.log.gz").write_bytes(gzip.compress(b"success; 100000 tests", mtime=0))
        self.seal()
        with self.assertRaisesRegex(ValueError, "Decoded source log differs"):
            verify(self.package, self.repository)

    def test_production_graph_and_screenshots_must_be_original_browser_artifact_members(self):
        self.bundle["reports"] = [{"name": "invented-graph", "kind": "webxr_graph", "source": "one",
                                   "path": "report.json", "directory": "production"}]
        self.seal()
        with self.assertRaisesRegex(ValueError, "not bound to an original artifact.*production/loaded-graph.json"):
            verify(self.package, self.repository)

    def test_replay_preserves_failed_quality_as_successful_integrity(self):
        self.bundle["reports"] = [{"name": "past", "kind": "historical_replay", "source": "one", "path": "report.json"}]
        self.seal()
        result = verify(self.package, self.repository)
        self.assertEqual(result["results"]["past"]["original_gate_status"], "failed")
        self.assertEqual(result["status"], "retained_evidence_verified")
        self.assertEqual(result["model_quality_status"], "not_evaluated")

    def test_working_file_and_untracked_code_are_not_exported(self):
        (self.repository / "source.txt").write_text("tampered working copy")
        (self.repository / "sitecustomize.py").write_text("raise RuntimeError('untracked')")
        snapshot = snapshot_commit(self.repository, self.head, self.root / "snapshot")
        self.assertEqual((snapshot / "source.txt").read_text(), "immutable source\n")
        self.assertFalse((snapshot / "sitecustomize.py").exists())

    def test_snapshot_budget_is_checked_before_writing_any_blob(self):
        size = len(b"immutable source\n")
        destination = self.root / "oversize"
        with patch("evidence_tools.bundle.MAX_SNAPSHOT_BYTES", size - 1), \
             self.assertRaisesRegex(ValueError, "Excessive committed snapshot bytes"):
            snapshot_commit(self.repository, self.head, destination)
        self.assertEqual(list(destination.iterdir()), [])
        with patch("evidence_tools.bundle.MAX_SNAPSHOT_BYTES", size):
            accepted = snapshot_commit(self.repository, self.head, self.root / "within-budget")
        self.assertEqual((accepted / "source.txt").read_bytes(), b"immutable source\n")

    def test_local_export_ignore_and_committed_export_subst_are_not_applied(self):
        (self.repository / ".gitattributes").write_text("source.txt export-subst\n")
        (self.repository / "source.txt").write_text("literal $Format:%H$\n")
        subprocess.run(["git", "add", ".gitattributes", "source.txt"], cwd=self.repository, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "Attributes"], cwd=self.repository, check=True)
        head = self.git("rev-parse", "HEAD")
        (self.repository / ".git/info/attributes").write_text("source.txt export-ignore\n")
        snapshot = snapshot_commit(self.repository, head, self.root / "snapshot")
        self.assertEqual((snapshot / "source.txt").read_text(), "literal $Format:%H$\n")

    def test_exact_commit_replay_denies_python_network_and_process_events(self):
        validation = self.repository / "validation"
        validation.mkdir()
        (validation / "__init__.py").write_text("")
        (validation / "current_rag.py").write_text(
            "import sys\n"
            "def verify(root): return None\n"
            "def suite_contract(name, root): return {}\n"
            "def audit_report(report, contract, observed, observed_file, root):\n"
            "    sys.audit(report['event'])\n"
            "    return {'gates_passed': True}\n")
        subprocess.run(["git", "add", "validation"], cwd=self.repository, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "Replay audit hook fixture"], cwd=self.repository, check=True)
        head = self.git("rev-parse", "HEAD")
        self.write("observed.json", {})
        task = {"name": "probe", "kind": "rag", "path": "probe.json", "suite": "test",
                "observed_metadata": "observed.json"}
        for event in ("socket.connect", "subprocess.Popen", "os.fork", "os.forkpty", "os.exec"):
            with self.subTest(event=event):
                self.write("probe.json", {"event": event})
                with self.assertRaisesRegex(ValueError, "Network and child processes forbidden"):
                    replay_reports(self.repository, self.package, head, [task])

    def test_git_replacement_does_not_change_exported_evaluated_source(self):
        (self.repository / "source.txt").write_text("replacement source")
        subprocess.run(["git", "add", "source.txt"], cwd=self.repository, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "Later"], cwd=self.repository, check=True)
        replacement = self.git("rev-parse", "HEAD")
        subprocess.run(["git", "replace", self.head, replacement], cwd=self.repository, check=True)
        snapshot = snapshot_commit(self.repository, self.head, self.root / "snapshot")
        self.assertEqual((snapshot / "source.txt").read_text(), "immutable source\n")
        result = verify(self.package, self.repository)
        self.assertEqual(result["head_tree_sha"], self.tree)

    def test_symlink_directory_cannot_be_ignored_by_inventory(self):
        (self.package / "hidden").symlink_to(self.repository, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Symlink evidence directory"):
            file_inventory(self.package)


class ParsingTests(unittest.TestCase):
    def test_duplicate_keys_and_nonfinite_numbers_rejected(self):
        for raw in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":1e9999}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                strict_json(raw)

    def test_archive_ambiguous_names_traversal_and_duplicates_rejected(self):
        for name in ("../escape", "/escape", "a/../b", "a//b", "a\\b", "C:/escape", "."):
            with self.subTest(name=name):
                blob = io.BytesIO()
                with zipfile.ZipFile(blob, "w") as archive:
                    archive.writestr(name, b"payload")
                blob.seek(0)
                with self.assertRaises(ValueError):
                    archive_members(blob)
        blob = io.BytesIO()
        with warnings.catch_warnings(), zipfile.ZipFile(blob, "w") as archive:
            warnings.simplefilter("ignore", UserWarning)
            archive.writestr("same", b"one")
            archive.writestr("same", b"two")
        blob.seek(0)
        with self.assertRaisesRegex(ValueError, "Duplicate ZIP member"):
            archive_members(blob)


if __name__ == "__main__":
    unittest.main()

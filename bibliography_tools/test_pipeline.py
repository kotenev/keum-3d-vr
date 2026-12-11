import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from bibliography_tools import pipeline


class LiveDiagnosticsTests(unittest.TestCase):
    def fixture(self, root):
        discovery = root / "build/discovery.json"
        discovery.parent.mkdir(parents=True)
        discovery.write_bytes(b'{"synthetic":true}\n')
        report = root / "build/metadata-conflicts.json"
        report.write_text(json.dumps({"discovery_input": {"sha256": pipeline.sha(discovery.read_bytes())}}))
        return report, discovery, root / "build/current-editorial"

    def test_stale_and_invalid_decisions_save_diagnostics_before_failing(self):
        for problems, stale in (([], 1), (["synthetic invalid evidence"], 0)):
            with self.subTest(problems=problems, stale=stale), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                report, discovery, output = self.fixture(root)
                after = {"input_errors": problems, "summary": {"stale_resolutions": stale},
                         "findings": [{"conflict_id": "synthetic", "status": "unresolved"}]}
                audit = {"counts": {"stale": stale}, "diagnostics": ["original evidence retained"]}
                with mock.patch.object(pipeline, "metadata_replay", return_value=(after, audit)) as replay:
                    with self.assertRaisesRegex(ValueError, "complete after-report and audit were saved"):
                        pipeline.online(report, discovery, output, root)
                self.assertEqual(json.loads((output / "metadata-after.json").read_bytes()), after)
                self.assertEqual(json.loads((output / "metadata-remediation-audit.json").read_bytes()), audit)
                self.assertFalse((output / "status.json").exists())
                self.assertEqual(replay.call_args.kwargs, {"reject_stale": False, "live_revisions": True})

    def test_input_alias_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report, discovery, output = self.fixture(root)
            output.mkdir()
            alias = output / "metadata-after.json"
            alias.symlink_to(report)
            before = report.read_bytes()
            with self.assertRaisesRegex(ValueError, "output directory must be new"):
                pipeline.online(report, discovery, output, root)
            self.assertEqual(report.read_bytes(), before)

    def test_existing_successful_output_cannot_be_mixed_with_stale_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report, discovery, output = self.fixture(root)
            output.mkdir()
            previous = {
                "status.json": b'{"status":"synthetic_previous_success"}\n',
                "README.md": b"Previous successful report\n",
                "metadata-after.json": b'{"snapshot":"previous"}\n',
            }
            for name, raw in previous.items():
                (output / name).write_bytes(raw)
            stale = {"input_errors": [], "summary": {"stale_resolutions": 1}, "findings": []}
            with mock.patch.object(pipeline, "metadata_replay", return_value=(stale, {})) as replay:
                with self.assertRaisesRegex(ValueError, "output directory must be new"):
                    pipeline.online(report, discovery, output, root)
            replay.assert_not_called()
            self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()}, previous)

    def test_hardlinked_input_in_existing_output_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report, discovery, output = self.fixture(root)
            output.mkdir()
            alias = output / "metadata-after.json"
            os.link(report, alias)
            before = report.read_bytes()
            with mock.patch.object(pipeline, "metadata_replay") as replay:
                with self.assertRaisesRegex(ValueError, "output directory must be new"):
                    pipeline.online(report, discovery, output, root)
            replay.assert_not_called()
            self.assertEqual(report.read_bytes(), before)
            self.assertEqual(alias.read_bytes(), before)

    def test_dangling_output_symlink_is_rejected_without_creating_its_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report, discovery, output = self.fixture(root)
            destination = root / "build/missing-output"
            output.symlink_to(destination, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "output directory must be new"):
                pipeline.online(report, discovery, output, root)
            self.assertFalse(destination.exists())


class PageAttributionDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report, cls.documents = pipeline.status_documents()

    def fixture(self, root):
        path = root / "mkdocs/page-attribution.md"
        path.parent.mkdir(parents=True)
        prefix = "# Атрибуция\n\n"
        history = "\n\n## Исторический срез 3 декабря\n\n75 атрибуций; 69 связей Babbitt сохранены.\n"
        path.write_text(prefix + pipeline.PAGE_STATUS_START + "\n" + pipeline.PAGE_STATUS_END + history,
                        encoding="utf-8")
        return path, prefix, history

    def test_docs_check_rejects_stale_attribution_counter_without_rewriting(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
                pipeline, "status_documents", return_value=(self.report, self.documents)):
            root = Path(temporary)
            path, prefix, history = self.fixture(root)
            pipeline.docs(root)
            correct = path.read_text(encoding="utf-8")
            count = next(row["value"] for row in self.report["registry_snapshot"]["metrics"]
                         if row["name"] == "passage_attributions")
            actual_row = f"| Атрибуции фрагментов | {count} |"
            self.assertIn(actual_row, correct)
            stale = correct.replace(actual_row, f"| Атрибуции фрагментов | {count + 1} |", 1)
            path.write_text(stale, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "stale status document: mkdocs/page-attribution.md"):
                pipeline.docs(root, check=True)
            self.assertEqual(path.read_text(encoding="utf-8"), stale)
            pipeline.docs(root)
            self.assertEqual(path.read_text(encoding="utf-8"), correct)
            self.assertTrue(correct.startswith(prefix))
            self.assertTrue(correct.endswith(history))
            self.assertEqual(pipeline.docs(root, check=True)["status"], "verified")

    def test_removed_or_duplicated_generated_markers_cannot_bypass_check(self):
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
                pipeline, "status_documents", return_value=(self.report, self.documents)):
            root = Path(temporary)
            path, _, _ = self.fixture(root)
            pipeline.docs(root)
            correct = path.read_text(encoding="utf-8")
            for broken in (correct.replace(pipeline.PAGE_STATUS_START, "", 1),
                           correct + "\n" + pipeline.PAGE_STATUS_END):
                with self.subTest(document=broken[-80:]):
                    path.write_text(broken, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "one ordered generated status block"):
                        pipeline.docs(root, check=True)
                    self.assertEqual(path.read_text(encoding="utf-8"), broken)


if __name__ == "__main__":
    unittest.main()

"""Failure/reporting tests only; mocked browsers are not browser-run evidence."""
import builtins
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest import mock

from bibliography_tools import smoke_human_review_packets as smoke


class BrowserSmokeReportingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "diagnostics" / "smoke.json"
        self.stdout, self.stderr = io.StringIO(), io.StringIO()

    def invoke(self, *arguments):
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return smoke.main([*arguments, "--output", str(self.output)])

    def saved(self):
        return json.loads(self.output.read_bytes())

    def browser_stub(self):
        package = ModuleType("playwright")
        package.__path__ = []
        module = ModuleType("playwright.sync_api")
        manager = mock.MagicMock()
        module.sync_playwright = mock.Mock(return_value=manager)
        runtime = manager.__enter__.return_value
        runtime.chromium.executable_path = "/mock/playwright/chromium"
        browser = runtime.chromium.launch.return_value
        browser.version = "999.0.0.0-test-fixture"
        page = browser.new_context.return_value.new_page.return_value
        return {"playwright": package, "playwright.sync_api": module}, runtime, browser, page

    def assert_no_real_review(self, report):
        self.assertEqual(report["actual_human_reviews_created"], 0)
        self.assertIs(report["real_ledger_written"], False)

    def layout_measurement(self, client_width, scroll_width=None, *, opened=0, offenders=None):
        return {"viewport": {"inner_width": client_width, "inner_height": 844},
                "document": {"client_width": client_width,
                             "scroll_width": scroll_width if scroll_width is not None else client_width,
                             "body_client_width": client_width, "body_scroll_width": client_width},
                "details": {"total": 2, "open": opened},
                "offender_count": len(offenders or []), "offenders": offenders or []}

    def test_missing_playwright_is_a_saved_failure_before_fixture_setup(self):
        original_import = builtins.__import__

        def missing(name, *args, **kwargs):
            if name == "playwright.sync_api":
                raise ModuleNotFoundError("No module named 'playwright'", name="playwright")
            return original_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=missing), mock.patch.object(smoke, "HumanReviewTest") as fixture:
            self.assertEqual(self.invoke(), 1)
            fixture.assert_not_called()
        report = self.saved()
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["stage"], "load_playwright")
        self.assertEqual(report["failure"], {"type": "ModuleNotFoundError", "message": "No module named 'playwright'"})
        self.assertEqual(report["completed_checks"], [])
        self.assertFalse(report["browser_runtime"]["launch_succeeded"])
        self.assert_no_real_review(report)

    def test_fixture_failure_is_recorded_without_attempting_browser_launch(self):
        modules, runtime, _, _ = self.browser_stub()
        with mock.patch.dict(sys.modules, modules), mock.patch.object(smoke.human, "prepare", side_effect=ValueError("fixture inputs changed")):
            self.assertEqual(self.invoke(), 1)
        runtime.chromium.launch.assert_not_called()
        report = self.saved()
        self.assertEqual(report["stage"], "prepare_synthetic_fixture")
        self.assertEqual(report["failure"], {"type": "ValueError", "message": "fixture inputs changed"})
        self.assertEqual(report["completed_checks"], [])
        self.assert_no_real_review(report)

    def test_launch_failure_keeps_runtime_provenance_and_no_completed_ui_checks(self):
        modules, runtime, _, _ = self.browser_stub()
        runtime.chromium.launch.side_effect = RuntimeError("Chromium is unavailable")
        with mock.patch.dict(sys.modules, modules):
            self.assertEqual(self.invoke(), 1)
        report = self.saved()
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["stage"], "launch_chromium")
        self.assertEqual(report["failure"], {"type": "RuntimeError", "message": "Chromium is unavailable"})
        self.assertEqual(report["completed_checks"], [])
        self.assertEqual(report["browser_runtime"], {
            "kind": "playwright_managed", "requested_executable_path": None,
            "executable_path": None, "playwright_reported_executable_path": "/mock/playwright/chromium", "browser_version": None,
            "launch_succeeded": False})
        self.assert_no_real_review(report)

    def test_exception_during_ui_check_retains_only_checks_that_completed(self):
        modules, runtime, _, page = self.browser_stub()
        page.locator.return_value.count.return_value = 1
        page.evaluate.side_effect = [self.layout_measurement(width, opened=opened)
                                     for width in (320, 390, 1280) for opened in (0, 2)]
        page.locator.return_value.click.side_effect = RuntimeError("export control failed")
        with mock.patch.dict(sys.modules, modules):
            self.assertEqual(self.invoke("--executable-path", "/mock/system/chromium"), 1)
        runtime.chromium.launch.assert_called_once_with(headless=True, executable_path="/mock/system/chromium")
        report = self.saved()
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["stage"], "synthetic_empty_attestation")
        self.assertEqual(report["failure"], {"type": "RuntimeError", "message": "export control failed"})
        self.assertEqual(report["completed_checks"], ["synthetic_card_count", *[
            f"synthetic_layout_{width}_{state}"
            for width in (320, 390, 1280) for state in ("collapsed", "expanded")]])
        self.assertEqual(len(report["layout_checks"]), 6)
        self.assertTrue(all(check["passed"] for check in report["layout_checks"]))
        self.assertNotIn("synthetic_exported_decisions_validated", report)
        self.assertEqual(report["browser_runtime"], {
            "kind": "explicit_executable", "requested_executable_path": "/mock/system/chromium",
            "executable_path": "/mock/system/chromium", "playwright_reported_executable_path": "/mock/playwright/chromium",
            "browser_version": "999.0.0.0-test-fixture",
            "launch_succeeded": True})
        self.assert_no_real_review(report)

    def test_overflow_saves_dimensions_and_offenders_for_the_complete_layout_matrix(self):
        modules, _, _, page = self.browser_stub()
        page.locator.return_value.count.return_value = 1
        offender = {"element": "p", "id": "", "classes": ["meta"],
                    "text_excerpt": "synthetic-long-item-id", "left": 20, "right": 620,
                    "width": 600, "client_width": 280, "scroll_width": 600,
                    "outside_viewport": True, "internal_overflow": True}
        samples = [self.layout_measurement(width, opened=opened)
                   for width in (320, 390, 1280) for opened in (0, 2)]
        samples[1] = self.layout_measurement(320, 620, opened=2, offenders=[offender])
        page.evaluate.side_effect = samples
        with mock.patch.dict(sys.modules, modules):
            self.assertEqual(self.invoke(), 1)
        report = self.saved()
        self.assertEqual(report["stage"], "synthetic_layout_320_expanded")
        self.assertEqual(report["failure"], {
            "type": "ValueError", "message": "synthetic_layout_overflows: 320px/expanded: scroll=620, client=320"})
        checks = report["layout_checks"]
        self.assertEqual([(row["requested_viewport"]["width"], row["details_state"]) for row in checks],
                         [(width, state) for width in (320, 390, 1280) for state in ("collapsed", "expanded")])
        self.assertEqual(checks[1]["offenders"], [offender])
        self.assertEqual(checks[1]["details"], {"total": 2, "open": 2})
        self.assertEqual(checks[1]["document"]["scroll_width"], 620)
        self.assertFalse(checks[1]["passed"])
        self.assertNotIn("synthetic_layout_320_expanded", report["completed_checks"])
        self.assertIn("synthetic_layout_1280_expanded", report["completed_checks"])
        page.locator.return_value.click.assert_not_called()
        self.assert_no_real_review(report)

    def test_layout_measurement_error_retains_earlier_measurements_and_original_failure(self):
        modules, _, _, page = self.browser_stub()
        page.locator.return_value.count.return_value = 1
        page.evaluate.side_effect = [self.layout_measurement(320), RuntimeError("layout measurement failed")]
        with mock.patch.dict(sys.modules, modules):
            self.assertEqual(self.invoke(), 1)
        report = self.saved()
        self.assertEqual(report["stage"], "synthetic_layout_320_expanded")
        self.assertEqual(report["failure"], {"type": "RuntimeError", "message": "layout measurement failed"})
        self.assertEqual(report["completed_checks"], ["synthetic_card_count", "synthetic_layout_320_collapsed"])
        self.assertEqual(len(report["layout_checks"]), 1)
        self.assertTrue(report["layout_checks"][0]["passed"])
        page.locator.return_value.click.assert_not_called()
        self.assert_no_real_review(report)

    def test_cleanup_error_does_not_replace_the_original_failure(self):
        modules, runtime, _, _ = self.browser_stub()
        runtime.chromium.launch.side_effect = RuntimeError("original launch failure")
        original_cleanup = smoke.HumanReviewTest.doCleanups

        def cleanup_failure(fixture):
            original_cleanup(fixture)
            raise ValueError("secondary cleanup failure")

        with mock.patch.dict(sys.modules, modules), mock.patch.object(smoke.HumanReviewTest, "doCleanups", autospec=True, side_effect=cleanup_failure):
            self.assertEqual(self.invoke(), 1)
        report = self.saved()
        self.assertEqual(report["stage"], "launch_chromium")
        self.assertEqual(report["failure"], {"type": "RuntimeError", "message": "original launch failure"})
        self.assertEqual(report["cleanup_errors"], [{"type": "ValueError", "message": "secondary cleanup failure"}])
        self.assert_no_real_review(report)

    def test_cli_preserves_success_report_and_returns_zero(self):
        # This checks CLI serialization only; it does not execute a browser.
        expected = smoke._report()
        expected.update(status="passed", stage="complete", completed_checks=["report_serialization_fixture_only"])
        with mock.patch.object(smoke, "run", return_value=expected) as run:
            self.assertEqual(self.invoke("--executable", "/mock/chromium"), 0)
        self.assertEqual(run.call_args.args, ("/mock/chromium", None))
        self.assertEqual(self.saved(), expected)
        self.assertEqual(json.loads(self.stdout.getvalue()), expected)
        self.assert_no_real_review(self.saved())

    def test_existing_failure_report_is_not_overwritten_or_rerun(self):
        self.output.parent.mkdir()
        original = b'{"status":"failed","failure":{"message":"earlier failure"}}\n'
        self.output.write_bytes(original)
        with mock.patch.object(smoke, "run") as run, self.assertRaises(SystemExit) as stopped:
            self.invoke()
        self.assertEqual(stopped.exception.code, 2)
        run.assert_not_called()
        self.assertEqual(self.output.read_bytes(), original)

    def test_report_created_during_run_is_preserved_and_write_error_is_nonzero(self):
        original = b'{"status":"failed","failure":{"message":"concurrent evidence"}}\n'

        def raced(executable, packet_dir, *, diagnostics):
            self.output.write_bytes(original)
            diagnostics.update(status="failed", stage="launch_chromium",
                               failure={"type": "RuntimeError", "message": "current launch failure"})
            raise RuntimeError("current launch failure")

        with mock.patch.object(smoke, "run", side_effect=raced):
            self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.output.read_bytes(), original)
        fallback = json.loads(self.stderr.getvalue())
        self.assertEqual(fallback["failure"]["message"], "current launch failure")
        self.assertEqual(fallback["report_write_error"]["type"], "FileExistsError")
        self.assert_no_real_review(fallback)

    def test_failed_result_never_returns_success_even_without_an_exception(self):
        expected = smoke._report()
        expected.update(stage="launch_chromium", failure={"type": "RuntimeError", "message": "recorded failure"})
        with mock.patch.object(smoke, "run", return_value=expected):
            self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.saved(), expected)


if __name__ == "__main__":
    unittest.main()

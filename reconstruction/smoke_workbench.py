#!/usr/bin/env python3
"""Exercise the local geometry workbench in Chromium without creating approvals.

Install the pinned Playwright package and its normal Chromium distribution first.
The script serves repository files on a free loopback port, reads a real published
source image and generates extraction candidates under build/. All exported review
records remain drafts. Failure to launch a browser is a failure, never a UI pass.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib.metadata
import json
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reconstruction.pipeline import process
from reconstruction.validate_reviews import LINKS, MANIFEST, verify

SOURCE = ROOT / "reconstruction/sources/additional_10/66261.jpg"
CANONICAL = (
    ROOT / "data/catalog.json", ROOT / "data/references.json",
    ROOT / "data/page_attributions.json", ROOT / "data/knowledge_claims.json",
    LINKS, MANIFEST,
)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


@contextmanager
def local_server():
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT), **kwargs)

        def log_message(self, _format, *args):
            # Browser errors are captured in the report; routine GET logs add no
            # useful information. No external server or public binding is used.
            pass

        def do_GET(self):
            if self.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            super().do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run(output, browser_path=None):
    output = Path(output).resolve()
    require(output.is_relative_to((ROOT / "build").resolve()), "Smoke output must stay under the repository build/ directory")
    output.mkdir(parents=True, exist_ok=True)
    before = {str(path.relative_to(ROOT)): digest(path) for path in CANONICAL}
    report = {
        "schema": "keum.workbench-smoke.v1", "status": "running",
        "checks": {}, "console_errors": [], "page_errors": [], "request_failures": [],
        "dialogs": [], "scientific_approvals_created": 0,
        "manual_verified_records_created": 0,
        "limitations": ["UI smoke is not expert image review or a fidelity measurement."],
    }
    browser = page = None
    failed = False
    try:
        from playwright.sync_api import sync_playwright

        report["playwright_version"] = importlib.metadata.version("playwright")
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        links = json.loads(LINKS.read_text(encoding="utf-8"))
        require(links["concept_count"] == 581 and len(links["records"]) == 581, "Unexpected current concept registry")
        require({413, 581} <= {row["concept_id"] for row in links["records"]}, "Current concepts are missing")
        source_row = next(row for row in manifest["records"] if row["image_id"] == 50)
        source_sha = digest(SOURCE)
        require(source_sha == source_row["sha256"], "Published source bytes differ from the manifest")
        candidate_dir = output / "image_50"
        candidate_summary = process(SOURCE, candidate_dir, image_id=50, max_side=850)
        candidate_path = candidate_dir / "candidates.json"
        candidate_sha = digest(candidate_path)
        candidate_data = json.loads(candidate_path.read_text(encoding="utf-8"))
        require(sum(candidate_summary["counts"].values()) > 0, "Actual extraction produced no overlay primitives")
        report["source_sha256"] = source_sha
        report["candidate_sha256"] = candidate_sha
        report["candidate_counts"] = candidate_summary["counts"]
        report["checks"]["actual_source_and_candidate_generation"] = "passed"
        downloads = []
        with local_server() as base_url, sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(headless=True, **({'executable_path': browser_path} if browser_path else {}))
                report["browser_version"] = browser.version
                context = browser.new_context(viewport={"width": 1440, "height": 1100}, accept_downloads=True)
                page = context.new_page()
                page.set_default_timeout(15000)
                page.on("console", lambda message: report["console_errors"].append(message.text) if message.type == "error" else None)
                page.on("pageerror", lambda error: report["page_errors"].append(str(error)))
                page.on("requestfailed", lambda request: report["request_failures"].append({"url": request.url, "failure": request.failure}))
                page.on("download", lambda download: downloads.append(download.suggested_filename))

                def handle_dialog(dialog):
                    report["dialogs"].append({"type": dialog.type, "message": dialog.message})
                    dialog.accept()

                page.on("dialog", handle_dialog)
                response = page.goto(base_url + "/reconstruction/manual_workbench.html", wait_until="load")
                require(response is not None and response.ok, "Workbench did not load")
                require(page.locator("label").filter(has_text="текущий реестр: 581").count() == 1, "Workbench still advertises an obsolete registry")
                registry_response = page.request.get(base_url + "/reconstruction/results/concept_image_links_581.json")
                require(registry_response.ok and registry_response.json()["concept_count"] == 581, "Current registry is unavailable over the local server")
                page.locator("#conceptId").fill("581")
                require(page.locator("#conceptId").evaluate("element => element.checkValidity()"), "Workbench rejects current concept IDs")
                page.locator("#conceptId").fill("413")
                page.locator("#imageId").fill("50")
                report["checks"]["current_registry_and_concept_after_412"] = "passed"

                page.locator("#image").set_input_files(str(SOURCE))
                page.wait_for_function("expected => JSON.parse(document.getElementById('bindings').textContent).source_sha256 === expected", arg=source_sha)
                dimensions = page.locator("#source").evaluate("element => [element.naturalWidth, element.naturalHeight]")
                require(dimensions == source_row["original_size"], "Displayed original has wrong dimensions")
                page.locator("#modelFile").set_input_files(str(candidate_path))
                page.wait_for_function("expected => JSON.parse(document.getElementById('bindings').textContent).model_sha256 === expected", arg=candidate_sha)
                require(page.locator("#modelKind").input_value() == "candidates_json", "Candidate model kind was lost")
                require(page.locator("#status").input_value() == "draft", "File loading promoted an approval")
                require(page.locator("#draw").get_attribute("viewBox") == f"0 0 {dimensions[0]} {dimensions[1]}", "Overlay uses the wrong coordinate frame")
                overlays = {"lines": page.locator("#draw > line").count(),
                            "circles": page.locator("#draw > ellipse").count(),
                            "polygons": page.locator("#draw > polygon").count()}
                require(overlays == candidate_summary["counts"], "Candidate overlay primitives are missing")
                if candidate_data["geometry"]["circles"]:
                    radius = candidate_data["geometry"]["circles"][0]["r"]
                    expected_rx = radius * dimensions[0] / candidate_data["analysis_size"][0]
                    expected_ry = radius * dimensions[1] / candidate_data["analysis_size"][1]
                    ellipse = page.locator("#draw > ellipse").first
                    require(abs(float(ellipse.get_attribute("rx")) - expected_rx) < 1e-8
                            and abs(float(ellipse.get_attribute("ry")) - expected_ry) < 1e-8,
                            "Candidate scale does not preserve the source coordinate mapping")
                page.locator("#showCandidates").uncheck()
                require(page.locator("#draw > line, #draw > ellipse, #draw > polygon").count() == 0, "Overlay toggle failed")
                page.locator("#showCandidates").check()
                require(page.locator("#draw > line").count() == candidate_summary["counts"]["lines"], "Overlay did not return after toggling")
                require(not report["dialogs"], "Unexpected alert while loading original/candidates")
                report["checks"]["local_hashes_dimensions_and_overlay"] = "passed"

                draft_path = output / "draft-review.json"
                with page.expect_download() as downloaded:
                    page.locator("#export").click()
                downloaded.value.save_as(str(draft_path))
                draft = json.loads(draft_path.read_text(encoding="utf-8"))
                require(draft.get("schema") == "keum.manual-review.v2" and draft.get("status") == "draft", "Export is not a v2 draft")
                require(draft["concept_id"] == 413 and draft["image_id"] == 50, "Export lost the selected identities")
                require(draft["source"]["sha256"] == source_sha and draft["model"]["sha256"] == candidate_sha, "Exported hashes differ from the uploaded bytes")
                validated = verify(draft, manifest, links, source_root=SOURCE.parent, model_root=candidate_dir)
                require(validated["source_bytes_verified"] and validated["model_bytes_verified"], "Export cannot be checked against its actual files")
                require(not validated["geometry_verified"] and not validated["manual_declaration_accepted"], "Draft was incorrectly approved")
                report["draft_validation"] = validated
                report["checks"]["draft_download_and_backend_replay"] = "passed"

                download_count = len(downloads)
                page.locator("#status").select_option("verified")
                with page.expect_event("dialog") as blocked:
                    page.locator("#export").click()
                require(blocked.value.type == "alert" and "проверяющего и обоснование" in blocked.value.message,
                        "Incomplete verified review was not blocked for missing declarations")
                require(len(downloads) == download_count, "Incomplete verified review produced a download")
                # Return the visible application to its honest draft state. No fake
                # reviewer, completed check or expert approval is ever entered.
                page.locator("#status").select_option("draft")
                report["checks"]["incomplete_verified_export_blocked"] = "passed"
                page.locator("#export").scroll_into_view_if_needed()
                screenshot = output / "workbench.png"
                page.screenshot(path=str(screenshot), full_page=True)
                report["screenshot"] = str(screenshot.relative_to(ROOT))
                require(not report["console_errors"] and not report["page_errors"] and not report["request_failures"],
                        "Browser emitted console, page or request errors")
                report["checks"]["browser_errors_absent"] = "passed"
                report["downloaded_files"] = downloads
                context.close()
                browser.close()
                browser = None
            finally:
                # Preserve a failed UI state before sync_playwright tears down
                # its connection. A missing browser has no screenshot to claim.
                if sys.exc_info()[0] is not None and page is not None:
                    try:
                        page.screenshot(path=str(output / "failure.png"), full_page=True, timeout=5000)
                        report["failure_screenshot"] = str((output / "failure.png").relative_to(ROOT))
                    except Exception:
                        pass
    except Exception as exc:
        failed = True
        message = str(exc)
        report["status"] = "blocked" if "Executable doesn't exist" in message or "No module named 'playwright'" in message else "failed"
        report["error"] = {"type": type(exc).__name__, "message": message}
    after = {str(path.relative_to(ROOT)): digest(path) for path in CANONICAL}
    report["canonical_files_changed"] = [name for name, value in before.items() if after.get(name) != value]
    if report["canonical_files_changed"]:
        failed = True
        report["status"] = "failed"
    if not failed:
        report["status"] = "passed"
    report["canonical_sha256"] = before
    result_path = output / "smoke-result.json"
    result_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "report": str(result_path.relative_to(ROOT)),
                      "checks": report["checks"], "error": report.get("error")}, ensure_ascii=False))
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/ui-smoke")
    parser.add_argument("--browser", help="Explicit local Chromium executable; default is Playwright's browser")
    args = parser.parse_args(argv)
    return run(args.output, args.browser)


if __name__ == "__main__":
    raise SystemExit(main())

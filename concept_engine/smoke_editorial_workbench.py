"""Exercise the local review UI with actual packets and unapproved drafts only."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import threading

from . import editorial_review as review
from .editorial_server import ReviewApplication, make_server


@contextmanager
def smoke_application(output):
    with tempfile.TemporaryDirectory(prefix="editorial-smoke-", dir=output) as temporary:
        temp = Path(temporary)
        application = ReviewApplication(output_dir=temp / "packet", ledger_path=temp / "decisions.jsonl")
        server = make_server(application)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield application, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            with application.guard:
                pass  # Finish a pending request before removing its temporary files.
            server.server_close()
            thread.join(5)


def run(output, browser_path=None):
    output = Path(output).resolve()
    if not output.is_relative_to((review.ROOT / "build").resolve()):
        raise ValueError("smoke_output_must_be_under_build")
    output.mkdir(parents=True, exist_ok=True)
    inputs = review.read_inputs()
    before = {name: entry["sha256"] for name, entry in inputs.items()}
    report = {"schema": "keum.editorial-workbench-smoke.v1", "status": "running",
              "checks": {}, "page_errors": [], "failed_requests": [], "decisions_appended": 0,
              "human_reviews_created": 0, "canonical_records_changed": 0}
    try:
        from playwright.sync_api import sync_playwright, expect
        with smoke_application(output) as (application, base):
            with sync_playwright() as playwright:
                options = {"headless": True}
                if browser_path:
                    options["executable_path"] = browser_path
                browser = playwright.chromium.launch(**options)
                report["browser_version"] = browser.version
                page = browser.new_page(viewport={"width": 1440, "height": 1100}, accept_downloads=True)
                page.on("pageerror", lambda error: report["page_errors"].append(str(error)))
                page.on("requestfailed", lambda request: report["failed_requests"].append(request.url))
                page.on("dialog", lambda dialog: dialog.accept())
                page.goto(base, wait_until="networkidle")
                page.locator("#prepare").click()
                expect(page.locator("#counts")).to_contain_text("заданий:", timeout=30000)
                packet = application.state()["packet"]
                report["packet_summary"] = packet["summary"]
                assert page.locator(".task").count() == packet["summary"]["total_tasks"]
                assert page.locator("#human").input_value() == ""
                assert page.locator("#independence").input_value() == ""
                assert page.locator("#outcome").input_value() == ""
                assert page.locator("#append").is_disabled()
                report["checks"]["dynamic_packet_and_blank_attestations"] = "passed"
                with page.expect_download() as downloaded:
                    page.locator("#packet-export").click()
                packet_path = output / "packet-smoke.json"
                downloaded.value.save_as(packet_path)
                review.check_packet(packet_path.read_bytes(), inputs)
                with page.expect_download() as downloaded:
                    page.locator("#draft-export").click()
                draft_path = output / "blank-draft-smoke.json"
                downloaded.value.save_as(draft_path)
                draft = review.parse(draft_path.read_bytes())
                assert draft["reviewer"]["human_self_attested"] is None
                assert all(row["decision"] is None for row in draft["decisions"])
                report["checks"]["exact_packet_and_unapproved_draft_exports"] = "passed"
                page.locator("#old-packet").set_input_files(str(packet_path))
                expect(page.locator("#artifact")).to_contain_text("keum.editorial-packet-diff.v1", timeout=30000)
                report["checks"]["packet_diff_without_approval_transfer"] = "passed"
                page.locator("#reviewer-id").fill("synthetic-browser-draft")
                page.locator("#reviewer-name").fill("Synthetic browser fixture; no real reviewer")
                page.locator("#outcome").select_option("defer")
                page.locator("#rationale").fill("Synthetic incomplete draft for UI validation only.")
                page.locator("#validate").click()
                expect(page.locator("#message")).to_contain_text("Действие остановлено:", timeout=30000)
                assert page.locator("#append").is_disabled()
                assert not application.ledger_path.exists()
                report["checks"]["incomplete_human_attestation_blocks_append"] = "passed"
                page.locator("#draft-file").set_input_files(str(draft_path))
                expect(page.locator("#message")).to_contain_text("Черновик загружен", timeout=30000)
                assert page.locator("#human").input_value() == ""
                assert page.locator("#outcome").input_value() == ""
                page.screenshot(path=str(output / "editorial-workbench.png"), full_page=True)
                report["checks"]["draft_reload_keeps_approval_empty"] = "passed"
                browser.close()
            assert not application.ledger_path.exists()
        assert not report["page_errors"] and not report["failed_requests"]
        assert before == {name: entry["sha256"] for name, entry in review.read_inputs().items()}
        report["checks"]["canonical_inputs_unchanged"] = "passed"
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = type(exc).__name__ + ": " + str(exc)
    finally:
        (output / "report.json").write_bytes(review.encoded(report))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=review.ROOT / "build/editorial-ui-smoke")
    parser.add_argument("--browser", help="Explicit local Chromium executable; otherwise use Playwright's installed browser")
    args = parser.parse_args(argv)
    report = run(args.output, args.browser)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())

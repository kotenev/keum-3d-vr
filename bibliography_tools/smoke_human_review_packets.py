"""Exercise the local review UI with a clearly synthetic fixture, never a real ledger."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import human_review_packets as human
from .test_human_review_packets import HumanReviewTest, SNAPSHOT


VIEWPORTS = ((320, 844), (390, 844), (1280, 900))
DETAILS_STATES = ((False, "collapsed"), (True, "expanded"))


def _report():
    return {"schema": "keum.human-review-ui-smoke.v1", "status": "failed", "stage": "not_started",
            "completed_checks": [], "page_errors": [], "unexpected_network_requests": [],
            "layout_checks": [],
            "decision_export_uses_only_synthetic_fixture": True,
            "actual_human_reviews_created": 0, "real_ledger_written": False}


def _error(error):
    return {"type": type(error).__name__, "message": str(error)}


def check_layouts(page, report, scope):
    """Retain measured layouts, including failures, without filling review fields."""
    failures = []
    for width, height in VIEWPORTS:
        report["stage"] = f"{scope}_resize_{width}"
        page.set_viewport_size({"width": width, "height": height})
        for opened, state in DETAILS_STATES:
            stage = f"{scope}_layout_{width}_{state}"
            report["stage"] = stage
            page.locator("details").evaluate_all(
                "(elements, opened) => elements.forEach(element => { element.open = opened; })", opened)
            measured = page.evaluate("""() => {
                const root = document.documentElement, body = document.body;
                const limit = root.clientWidth;
                const offenders = [];
                let offenderCount = 0;
                for (const element of body.querySelectorAll('*:not(script):not(style)')) {
                    const rect = element.getBoundingClientRect();
                    if (!element.getClientRects().length || (!rect.width && !rect.height)) continue;
                    const outside = rect.left < -1 || rect.right > limit + 1;
                    const internal = element.clientWidth > 0 && element.scrollWidth > element.clientWidth + 1;
                    if (!outside && !internal) continue;
                    offenderCount++;
                    if (offenders.length === 12) continue;
                    offenders.push({
                        element: element.tagName.toLowerCase(), id: element.id.slice(0, 100),
                        classes: [...element.classList].slice(0, 3).map(value => value.slice(0, 80)),
                        text_excerpt: (element.innerText || element.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 160),
                        left: Math.round(rect.left * 100) / 100,
                        right: Math.round(rect.right * 100) / 100,
                        width: Math.round(rect.width * 100) / 100,
                        client_width: element.clientWidth, scroll_width: element.scrollWidth,
                        outside_viewport: outside, internal_overflow: internal
                    });
                }
                return {
                    viewport: {inner_width: innerWidth, inner_height: innerHeight},
                    document: {client_width: root.clientWidth, scroll_width: root.scrollWidth,
                               body_client_width: body.clientWidth, body_scroll_width: body.scrollWidth},
                    details: {total: document.querySelectorAll('details').length,
                              open: document.querySelectorAll('details[open]').length},
                    offender_count: offenderCount, offenders
                };
            }""")
            measured.update(scope=scope, requested_viewport={"width": width, "height": height}, details_state=state)
            measured["passed"] = measured["document"]["scroll_width"] <= measured["document"]["client_width"]
            report["layout_checks"].append(measured)
            if measured["passed"]:
                report["completed_checks"].append(stage)
            else:
                failures.append((stage, measured))
    # Finish the matrix before rejecting overflow so a single retained report
    # identifies whether it affects narrow, wide or expanded-details layouts.
    if failures:
        report["stage"] = failures[0][0]
        summary = "; ".join(
            f"{item['requested_viewport']['width']}px/{item['details_state']}: "
            f"scroll={item['document']['scroll_width']}, client={item['document']['client_width']}"
            for _, item in failures)
        raise ValueError(f"{scope}_layout_overflows: {summary}")
    report["stage"] = f"{scope}_restore_interaction_layout"
    page.locator("details").evaluate_all("elements => elements.forEach(element => { element.open = false; })")
    page.set_viewport_size({"width": 390, "height": 844})


def run(executable=None, packet_dir=None, *, diagnostics=None):
    report = diagnostics if diagnostics is not None else _report()
    report["browser_runtime"] = {
        "kind": "explicit_executable" if executable else "playwright_managed",
        "requested_executable_path": str(executable) if executable else None,
        "executable_path": None, "playwright_reported_executable_path": None,
        "browser_version": None, "launch_succeeded": False}
    fixture = None
    primary_failure = False
    try:
        report["stage"] = "load_playwright"
        from playwright.sync_api import sync_playwright

        report["stage"] = "prepare_synthetic_fixture"
        fixture = HumanReviewTest(methodName="test_package_is_reproducible_complete_and_has_no_fabricated_reviewer")
        fixture.setUp()
        bundle = fixture.root / "browser-bundle"
        human.prepare(fixture.inputs, SNAPSHOT, bundle)
        errors, blocked_requests = report["page_errors"], report["unexpected_network_requests"]
        real_packet_result = None
        report["stage"] = "start_playwright"
        with sync_playwright() as playwright:
            options = {"headless": True}
            if executable:
                options["executable_path"] = str(Path(executable).resolve())
            report["browser_runtime"]["executable_path"] = options.get("executable_path")
            # Playwright may select its headless shell internally. Its public
            # browser-type path is a hint, not an observed spawned-process path.
            report["browser_runtime"]["playwright_reported_executable_path"] = playwright.chromium.executable_path
            report["stage"] = "launch_chromium"
            browser = playwright.chromium.launch(**options)
            report["browser_runtime"]["launch_succeeded"] = True
            report["stage"] = "observe_browser_runtime"
            report["browser_runtime"]["browser_version"] = browser.version
            report["stage"] = "create_browser_context"
            context = browser.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True)

            def route(request):
                if request.request.url.startswith("file:"):
                    request.continue_()
                else:
                    blocked_requests.append(request.request.url)
                    request.abort()

            context.route("**/*", route)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            if packet_dir is not None:
                report["stage"] = "validate_real_packet"
                real_dir = Path(packet_dir).resolve()
                raw = (real_dir / "packet.json").read_bytes()
                packet = human.editorial.parse(raw)
                human.check_packet(raw, human.editorial.read_inputs())
                report["completed_checks"].append("real_packet_current_inputs")
                manifest = human.editorial.parse((real_dir / "manifest.json").read_bytes())
                for entry in manifest["files"]:
                    relative = Path(entry["path"])
                    target = (real_dir / relative).resolve()
                    if relative.is_absolute() or not target.is_relative_to(real_dir):
                        raise ValueError("unsafe_real_packet_manifest_path")
                    content = target.read_bytes()
                    if human.sha(content) != entry["sha256"] or len(content) != entry["bytes"]:
                        raise ValueError("real_packet_file_hash_or_size_mismatch")
                report["completed_checks"].append("real_packet_manifest")
                template = human.editorial.parse((real_dir / "decisions-template.json").read_bytes())
                if template != human.decision_template(packet, human.sha(raw)):
                    raise ValueError("real_packet_decisions_are_not_blank")
                report["completed_checks"].append("real_packet_blank_template")
                real_items = [item for item in packet["editorial_packet"]["items"] if item["kind"] == "passage_attribution"]
                expected = len(real_items)
                if expected == 0:
                    raise ValueError("real_packet_has_no_passage_cards")
                report["stage"] = "render_real_packet"
                page.goto((real_dir / "index.html").as_uri())
                if page.locator(".card").count() != expected:
                    raise ValueError("real_packet_card_count_differs_from_json")
                report["completed_checks"].append("real_packet_card_count")
                check_layouts(page, report, "real_packet")
                report["stage"] = "real_packet_blank_identity_and_decisions"
                if any(page.locator("#" + name).input_value() for name in ("reviewer-id", "reviewer-name", "independence")):
                    raise ValueError("real_packet_reviewer_identity_was_prefilled")
                if not page.locator(".card select").evaluate_all("elements => elements.every(element => element.value === '')"):
                    raise ValueError("real_packet_has_prefilled_decision")
                report["completed_checks"].append("real_packet_blank_identity_and_decisions")
                report["stage"] = "real_packet_search"
                page.locator("#search").fill("unfindable-real-packet-query-fixture")
                if page.locator(".card:visible").count() != 0:
                    raise ValueError("real_packet_search_does_not_filter")
                page.locator("#search").fill(real_items[0]["item_id"])
                if page.locator(".card:visible").count() < 1:
                    raise ValueError("real_packet_search_cannot_find_existing_item")
                page.locator("#search").fill("")
                report["completed_checks"].append("real_packet_search")
                real_packet_result = {"packet_sha256": human.sha(raw), "expected_passage_cards": expected,
                                      "rendered_passage_cards": page.locator(".card").count(),
                                      "blank_identity_and_decisions_verified": True, "mobile_width": 390,
                                      "desktop_width": 1280, "search_filter_passed": True,
                                      "checked_viewport_widths": [width for width, _ in VIEWPORTS],
                                      "checked_details_states": [state for _, state in DETAILS_STATES],
                                      "decisions_exported": 0, "readonly": True}
                report["real_packet_readonly_check"] = real_packet_result
                page.set_viewport_size({"width": 390, "height": 844})
            report["stage"] = "render_synthetic_packet"
            page.goto((bundle / "index.html").as_uri())
            if page.locator(".card").count() != 1:
                raise ValueError("synthetic_review_card_not_rendered")
            report["completed_checks"].append("synthetic_card_count")
            check_layouts(page, report, "synthetic")
            report["stage"] = "synthetic_empty_attestation"
            page.locator("#export").click()
            if "три явных подтверждения" not in page.locator("#message").inner_text():
                raise ValueError("empty_attestation_not_blocked")
            report["completed_checks"].append("synthetic_empty_attestation_blocked")
            report["stage"] = "synthetic_decision_export"
            page.locator("#reviewer-id").fill("fixture-person")
            page.locator("#reviewer-name").fill("Synthetic Test Reviewer")
            page.locator("#independence").fill("Synthetic UI test only; no real person or source review claimed.")
            for name in ("human", "independent", "not-ai"):
                page.locator("#" + name).check()
            card = page.locator(".card")
            card.locator("select").select_option("accept_as_scoped")
            card.locator("textarea").fill("Synthetic UI integration verifies only the test fixture.")
            for checkbox in card.locator("input[type=checkbox]").all():
                checkbox.check()
            with page.expect_download() as waiting:
                page.locator("#export").click()
            output = fixture.root / "browser-submission.json"
            waiting.value.save_as(output)
            document = json.loads(output.read_bytes())
            reviewer, decisions = human.validate_submission(document, fixture.packet, human.sha(fixture.raw))
            if len(decisions) != 1 or reviewer["display_name"] != "Synthetic Test Reviewer":
                raise ValueError("browser_export_does_not_pass_import_validation")
            report["completed_checks"].append("synthetic_export_validated")
            report["stage"] = "synthetic_search"
            page.locator("#search").fill("unfindable-synthetic-query")
            if page.locator(".card:visible").count() != 0:
                raise ValueError("review_search_does_not_filter")
            page.locator("#search").fill("")
            report["completed_checks"].append("synthetic_search")
            report["stage"] = "browser_errors_and_network"
            if errors or blocked_requests:
                raise ValueError("review_ui_error_or_unexpected_network_request")
            report["completed_checks"].append("no_page_errors_or_unexpected_network_requests")
            report["stage"] = "close_browser"
            browser.close()
            report["stage"] = "stop_playwright"
        report.update(real_packet_readonly_check=real_packet_result,
                      mobile_width=390, desktop_width=1280, synthetic_cards_rendered=1,
                      checked_viewport_widths=[width for width, _ in VIEWPORTS],
                      checked_details_states=[state for _, state in DETAILS_STATES],
                      synthetic_exported_decisions_validated=len(decisions), empty_attestation_blocked=True,
                      search_filter_passed=True)
    except Exception as error:
        primary_failure = True
        report["failure"] = _error(error)
        raise
    finally:
        if fixture is not None:
            try:
                if not primary_failure:
                    report["stage"] = "cleanup_synthetic_fixture"
                if not fixture.doCleanups():
                    raise RuntimeError("synthetic_fixture_cleanup_failed")
            except Exception as error:
                report.setdefault("cleanup_errors", []).append(_error(error))
                if not primary_failure:
                    raise
    report.update(status="passed", stage="complete")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", "--executable-path", dest="executable",
                        help="Use an explicit Chromium executable; omitted uses the installed Playwright browser")
    parser.add_argument("--packet-dir", type=Path, help="Also inspect a real bundle read-only; never enter a reviewer or export decisions there")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("output already exists; choose a fresh report path")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    diagnostics = _report()
    try:
        result = run(args.executable, args.packet_dir, diagnostics=diagnostics)
    except Exception as error:
        result = diagnostics
        result["status"] = "failed"
        result.setdefault("failure", _error(error))
    # Exclusive creation preserves any earlier report, including a failure, even
    # if another process created the destination after the initial existence check.
    try:
        with args.output.open("xb") as stream:
            stream.write(human.encoded(result))
    except OSError as error:
        result["status"] = "failed"
        result["report_write_error"] = _error(error)
        print(json.dumps(result, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

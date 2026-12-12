"""Offline responsive dashboard smoke test."""
from pathlib import Path
import argparse
from playwright.sync_api import sync_playwright


def run(browser):
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        page = app.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
        page.goto(Path("mkdocs/assets/concavity-2026-12-12.html").resolve().as_uri())
        assert page.locator("#count").inner_text().startswith("2620 из 3215")
        assert page.locator("#dots circle").count() == 3215
        assert page.locator(".num").all_inner_texts() == ["13,54","12,18","10,08","10,05","7,76"]
        for width in (1280, 390):
            page.set_viewport_size(dict(width=width, height=920))
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            height = page.evaluate("document.documentElement.scrollHeight")
            page.set_viewport_size(dict(width=width, height=height))
            page.screenshot(path=f"build/geometry-{width}.png")
        page.select_option("#station", "bon")
        assert page.locator("#count").inner_text().startswith("324 из 366")
        page.locator("#radius").press("End")
        assert page.locator("#count").inner_text().startswith("0 из 366")
        page.click("#reset")
        assert page.locator("#count").inner_text().startswith("324 из 366")
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    run(parser.parse_args().browser)

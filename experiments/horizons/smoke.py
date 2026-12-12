"""Offline responsive map, comparison and time series controls."""
import argparse
from playwright.sync_api import sync_playwright
from .view import OUTPUT


def smoke(browser):
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        page = app.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
        page.goto(OUTPUT.resolve().as_uri())
        for width in (1280, 390):
            page.set_viewport_size(dict(width=width, height=920))
            page.select_option("#kind", index=1)
            page.select_option("#mode", index=2)
            page.select_option("#month", index=0)
            page.locator("#year").press("End")
            assert "300-" in page.inner_text("#value")
            page.screenshot(path=f"build/horizons-{width}.png", full_page=True)
            selected = page.inner_text("#cell")
            page.locator("#map").press("ArrowLeft")
            assert selected != page.inner_text("#cell")
            for kind in range(3):
                page.select_option("#kind", index=kind)
                for mode in range(4):
                    page.select_option("#mode", index=mode)
                    page.select_option("#month", index=kind*4+mode)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert "NaN" not in page.inner_text("main")
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    smoke(parser.parse_args().browser)

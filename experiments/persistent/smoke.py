"""Check the self-contained display, series selector and keyboard access."""
import argparse
from playwright.sync_api import sync_playwright
from .view import OUTPUT
from .audit import CASES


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
            page.screenshot(path=f"build/persistent-{width}.png", full_page=True)
            for name in CASES:
                page.select_option("#run", name)
                assert name in page.inner_text("#regime")
            for kind in (0, 1):
                page.select_option("#kind", index=kind)
                for field in range(5):
                    page.select_option("#field", index=field)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert "NaN" not in page.inner_text("main")
            page.locator("#year").press("End")
            assert "300-" in page.inner_text("#point")
            page.locator("canvas").click(position=dict(x=64, y=85))
            assert "1-й год" in page.inner_text("#point")
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    smoke(parser.parse_args().browser)

"""Browser regression for the offline step viewer."""
import argparse
from playwright.sync_api import sync_playwright
from .view import OUTPUT, NAMES


def check(browser):
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        page = app.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
        page.goto(OUTPUT.resolve().as_uri())
        for width in (1280, 390):
            page.set_viewport_size(dict(width=width, height=920))
            page.select_option("#gas", "O3")
            page.select_option("#kind", index=0)
            page.select_option("#span", "14400")
            page.locator('[data-step="4800"]').click()
            assert "108,591" in page.inner_text("#values")
            page.screenshot(path=f"build/trajectory-{width}.png", full_page=True)
            for i, name in enumerate(NAMES):
                page.select_option("#gas", name)
                page.select_option("#kind", index=i % 2)
                page.select_option("#span", index=i % 3)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not any(v in page.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
            page.locator("#step").press("End")
            assert "14400" in page.inner_text("#point")
            page.locator("#step").press("Home")
            assert "Шаг 0 " in page.inner_text("#point")
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    check(parser.parse_args().browser)

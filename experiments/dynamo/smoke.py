"""Offline responsive dashboard tests."""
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
            page.select_option("#kind", index=0)
            page.select_option("#field", index=1)
            page.select_option("#n", "12")
            page.screenshot(path=f"build/dynamo-{width}.png", full_page=True)
            selected = page.inner_text("#position")
            page.locator("#map button").last.click()
            assert selected != page.inner_text("#position")
            for kind in (0, 1):
                page.select_option("#kind", index=kind)
                for n in (4, 6, 8, 10, 12):
                    page.select_option("#n", str(n))
                    assert page.locator("#map button").count() == 2*n*n
                for field in range(6):
                    page.select_option("#field", index=field)
                    page.select_option("#step", index=field % 3)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert "NaN" not in page.inner_text("main")
            page.locator("#year").press("End")
            assert "300-" in page.inner_text("#change")
            page.locator("#freq").press("Home")
            assert "59,4" in page.inner_text("#delay")
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    smoke(parser.parse_args().browser)

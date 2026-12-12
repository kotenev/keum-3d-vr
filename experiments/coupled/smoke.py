"""Offline viewer controls and responsive layout."""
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
            page.select_option("#case", "inverse")
            page.select_option("#field", index=0)
            assert page.inner_text("#sec") == "60 с"
            assert page.locator("#map button").count() == 32
            assert page.locator("#chart rect").count() == 39
            page.screenshot(path=f"build/coupled-{width}.png", full_page=True)
            selected = page.inner_text("#pos")
            page.locator("#map button").first.click()
            assert selected != page.inner_text("#pos")
            for key in ("fine", "outside", "inside", "isolated", "outside_fine", "outside_half", "inverse_8", "outside_8", "half"):
                page.select_option("#case", key)
                assert page.locator("#map button").count() == (72 if key.endswith("fine") else 128 if key.endswith("_8") else 32)
                for k in range(6):
                    page.select_option("#field", index=k)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert "NaN" not in page.inner_text("main")
            page.locator("#time").press("Home")
            assert page.inner_text("#sec") == "10 с"
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    smoke(parser.parse_args().browser)

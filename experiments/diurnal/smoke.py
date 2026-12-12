"""Check map selection, area means, slider endpoints and offline rendering."""
import argparse
from playwright.sync_api import sync_playwright
from experiments.persistent import read
from . import ROOT
from .view import CASES, OUTPUT


def check(browser):
    pairs = read("summary.json", ROOT)["pairs"]
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        page = app.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
        page.goto(OUTPUT.resolve().as_uri())
        for width in (1280, 390):
            page.set_viewport_size(dict(width=width, height=920))
            for i, key in enumerate(CASES):
                page.select_option("#run", index=i)
                page.select_option("#field", index=0)
                page.select_option("#kind", index=0)
                page.locator("#step").press("End")
                mean = float(page.inner_text("#value").replace(",", "."))
                assert abs(mean-pairs[key]["difference_DU"]) < 1.e-6
                if i == 0:
                    page.screenshot(path=f"build/diurnal-{width}.png", full_page=True)
                page.select_option("#field", index=i)
                page.select_option("#kind", index=i % 3)
                page.locator("#step").press("Home")
                page.locator("#grid").hover()
                assert page.inner_text("#cell")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not any(v in page.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    check(parser.parse_args().browser)

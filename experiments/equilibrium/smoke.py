"""Test controls and reported numbers in a network-disabled browser."""

import argparse

from playwright.sync_api import sync_playwright

from experiments.persistent import read

from . import ROOT, view


def check(browser):
    scores = read("comparison.json", ROOT)
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        errors = []
        for width in (390, 1280):
            p = app.new_page(viewport={"width": width, "height": 920}, offline=True)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
            p.goto(view.OUTPUT.resolve().as_uri())
            p.screenshot(path=f"build/equilibrium-{width}.png", full_page=True)
            for k in ("inverse", "outside"):
                p.select_option("#kind", k)
                for key, j in (("Home", 0), ("End", 11)):
                    p.locator("#month").press(key)
                    for selector, values in (
                        ("#obs", scores["reference"]["mean"]),
                        ("#model", scores[k + "_limited"]["monthly"]),
                        ("#old", scores[k + "_original"]["monthly"]),
                    ):
                        v = float(p.inner_text(selector).replace(",", "."))
                        assert abs(v - values[j]) < 0.0051
                for path in ("joint", "time", "vertical", "horizontal", "spectral", "angles"):
                    p.select_option("#path", path)
                    if path not in ("spectral", "angles"):
                        for hours in ("24", "3"):
                            p.select_option("#hours", hours)
                            assert p.locator("#results tr").count() == (
                                3 + int(hours == "3") if path == "joint" else 2
                            )
                    else:
                        assert p.is_disabled("#hours")
                    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
                for a in ("0", "30", "60"):
                    p.select_option("#angle", a)
                    assert p.locator("#memory tr").count() == 6
                    assert not any(v in p.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
            p.close()
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser")
    check(cli.parse_args().browser)

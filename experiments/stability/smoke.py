"""Check the self-contained reader in a browser with networking disabled."""

import argparse
import csv

from playwright.sync_api import sync_playwright

from experiments.persistent import read
from experiments.seasonal.mesh import KINDS

from . import ROOT, budget, view


def check(browser):
    scores = read("profiles.json", ROOT)["scores"]
    with budget.CSV.open() as f:
        rows = list(csv.DictReader(f))
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        errors = []
        for width in (390, 1280):
            p = app.new_page(viewport={"width": width, "height": 920}, offline=True)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
            p.goto(view.OUTPUT.resolve().as_uri())
            p.screenshot(path=f"build/stability-{width}.png", full_page=True)
            for k in KINDS:
                p.select_option("#kind", k)
                for key, d in (("Home", "731"), ("End", "1095")):
                    p.locator("#day").press(key)
                    assert p.inner_text("#when") == d
                    row = next(r for r in rows if r["day"] == d and r["kind"] == k)
                    val = float(p.inner_text("#levels tr:last-child td:first-of-type").replace(",", "."))
                    assert abs(val - float(row["limited_end"])) < 0.00051
                for d in ("858", "986", "1095", "pooled"):
                    p.select_option("#date", d)
                    val = float(p.inner_text("#result").strip("%").replace(",", "."))
                    assert abs(val - scores[d][k]["result"] * 100) < 0.0051
                for axis in ("without", "mixed", "time", "vertical", "horizontal", "joint"):
                    p.select_option("#axis", axis)
                    assert p.locator("#gaps tr").count() == (3 if axis in ("without", "mixed") else 2)
                    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
                for t in ("32", "48", "64"):
                    p.select_option("#threshold", t)
                    assert p.locator("#optical tr").count() == 9
                assert not any(v in p.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
            p.close()
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser")
    check(cli.parse_args().browser)

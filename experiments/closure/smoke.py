"""Check the offline reader at phone and desktop widths."""

import argparse
import csv

from playwright.sync_api import sync_playwright

from experiments.persistent import read
from experiments.seasonal.mesh import KINDS

from . import ROOT
from .balance import CSV
from .view import OUTPUT


def check(browser):
    with CSV.open() as f:
        rows = list(csv.DictReader(f))
    grid = read("resolution.json", ROOT)["distances"]
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        errors = []
        for width in (390, 1280):
            p = app.new_page(viewport={"width": width, "height": 920}, offline=True)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
            p.goto(OUTPUT.resolve().as_uri())
            p.screenshot(path=f"build/closure-{width}.png", full_page=True)
            for k in KINDS:
                p.select_option("#kind", k)
                for key, d in (("Home", "731"), ("End", "821")):
                    p.locator("#day").press(key)
                    assert p.inner_text("#when") == d
                    for j, case in enumerate(("control", "uptake")):
                        val = next(
                            float(r["ozone"])
                            for r in rows
                            if (r["day"], r["kind"], r["case"], r["dt"]) == (d, k, case, "900")
                        )
                        actual = float(
                            p.inner_text(f"#terms tr:first-child td:nth-child({j + 2})").replace(
                                ",", "."
                            )
                        )
                        assert abs(actual - val) < 0.00051
                assert p.locator("#grid tr").count() == len(grid[k]["vertical"])
                assert (
                    abs(
                        float(p.inner_text("#grid tr:last-child td:nth-child(3)").replace(",", "."))
                        - grid[k]["vertical"][-1]["toa_l1"]
                    )
                    < 0.00051
                )
                assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert not any(v in p.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
            p.close()
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser")
    check(cli.parse_args().browser)

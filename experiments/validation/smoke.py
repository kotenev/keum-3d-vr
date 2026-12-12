"""Exercise the local resolution viewer and match values to the original archive."""

import argparse
import csv

from playwright.sync_api import sync_playwright

from experiments.persistent import read

from . import ROOT
from .annual import CSV
from .view import OUTPUT


def check(browser):
    runs = read("resolution.json", ROOT)["rows"]
    sonde = read("sondes.json", ROOT)
    layers = read("layers.json", ROOT)
    lab = read("laboratory.json", ROOT)
    with CSV.open() as f:
        records = list(csv.DictReader(f))
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        errors = []
        for width in (390, 1280):
            p = app.new_page(viewport={"width": width, "height": 920})
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
            p.goto(OUTPUT.resolve().as_uri())
            assert not errors, errors

            def number(selector, p=p):
                return float(p.inner_text(selector).split()[0].replace(",", "."))

            p.screenshot(path=f"build/validation-{width}.png", full_page=True)
            for axis in ("h", "v4", "v8"):
                p.select_option("#axis", axis)
                for key in ("end_DU", "cloud", "precip"):
                    p.select_option("#metric", key)
                    levels = [4, 8, 12, 16] if axis == "h" else [20, 40, 80]
                    values = p.locator("#grid tr").evaluate_all(
                        "rows=>rows.map(r=>Array.from(r.cells).slice(1).map(c=>c.textContent))"
                    )
                    assert len(values) == len(levels)
                    for level, items in zip(levels, values, strict=True):
                        n, z = (level, 20) if axis == "h" else (int(axis[1]), level)
                        for dt, item in zip((900, 450, 225), items, strict=True):
                            row = next(
                                r
                                for r in runs
                                if (r["hours"], r["n"], r["layers"], r["dt"]) == (24, n, z, dt)
                            )
                            assert abs(float(item.replace(",", ".")) - row[key]) < 5.1e-7
            for j, field in enumerate(
                ("inverse_daily_mean_DU", "outside_daily_mean_DU", "delta_mean_DU")
            ):
                p.select_option("#trend", index=j)
                for i, key in ((0, "Home"), (364, "End")):
                    p.locator("#pair").press(key)
                    for year in (0, 1):
                        assert (
                            abs(number(f"#y{year + 1}") - float(records[i + 365 * year][field])) < 5.1e-6
                        )
            for site, r in sonde["by_site"].items():
                p.select_option("#site", site)
                assert abs(number("#inv") - 100 * r["inverse_loss"]) < 0.0051
                assert abs(number("#ext") - 100 * r["outside_loss"]) < 0.0051
            for day in ("91", "256", "456", "621"):
                p.select_option("#when", day)
                assert p.locator("#layers tr").count() == 8
                assert (
                    abs(number("#layers tr:first-child td:last-child") - layers[day]["outside"][-1])
                    < 0.0051
                )
            for i, key in enumerate(("Home", "End")):
                p.locator("#flight").press(key)
                assert abs(number("#air") - sonde["air_ppm"][i * 2]) < 0.0051
                p.locator("#level").press(key)
                assert abs(number("#red") - lab["targets"][-i]["red_kPa"]) < 0.00051
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not any(v in p.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
            p.close()
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser")
    check(cli.parse_args().browser)

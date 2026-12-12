"""Offline desktop and narrow-window checks of the local dashboard."""

import argparse

from playwright.sync_api import sync_playwright

from experiments.persistent import read

from . import ROOT, view


def check(browser):
    scores = read("scores.json", ROOT)
    late = read("transfer.json", ROOT)
    balance = read("balance.json", ROOT)
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        errors = []
        for width in (390, 1280):
            p = app.new_page(viewport={"width": width, "height": 920}, offline=True)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
            p.goto(view.OUTPUT.resolve().as_uri())
            p.screenshot(path=f"build/contrast-{width}.png", full_page=True)

            def match(page, key, x):
                value = float(page.inner_text("#" + key).replace(",", "."))
                assert abs(value - x) <= 0.000501, (key, value, x)

            for mode in ("full", "cross", "half"):
                p.select_option("#mode", mode)
                p.locator("#day").press("Home")
                match(p, "when", 1096)
                p.locator("#day").press("End")
                match(p, "when", 1186)
                match(p, "inv", balance[mode + "_inverse"]["end"])
                match(p, "out", balance[mode + "_outside"]["end"])
            for sample in ("early", "bilinear", "cell"):
                p.select_option("#sample", sample)
                assert p.is_visible("#validation") == (sample != "early")
                for part in ("total", "state", "light"):
                    p.select_option("#part", part)
                    match(
                        p,
                        "mean",
                        (scores if sample == "early" else late[sample])["contrasts"][part]["stations"]
                        * 100,
                    )
                    assert p.locator("#sites tr").count() == 5
                    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for key, expected in [
                ("direct", read("disk.json", ROOT)["expected"]),
                ("rate", read("timing.json", ROOT)["rate_prediction"]),
            ]:
                p.select_option("#method", key)
                p.locator("#q").press("Home")
                match(p, "pred", 0.0)
                p.locator("#q").press("End")
                match(p, "pred", expected)
            assert not any(v in p.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
            p.close()
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser")
    check(cli.parse_args().browser)

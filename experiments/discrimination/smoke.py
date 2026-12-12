"""Check the archived interactive reader in desktop and mobile layouts."""
import argparse
from playwright.sync_api import sync_playwright
from experiments.persistent import read
from . import ROOT
from .view import OUTPUT


def check(browser):
    changes = read("flip.json", ROOT)
    summaries = read("ozone.json", ROOT)
    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=browser)
        errors = []
        for width in (1280, 390):
            page = app.new_page(viewport=dict(width=width, height=920))
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
            page.goto(OUTPUT.resolve().as_uri())
            assert not errors, errors
            def number(selector):
                return float(page.inner_text(selector).split()[0].replace(",", "."))
            page.screenshot(path=f"build/discrimination-{width}.png", full_page=True)
            window = read("window.json", ROOT)
            for i, dt in enumerate(("900","450","225"), 1):
                cells = page.locator(f"#window tr:nth-child({i}) td")
                assert cells.count() == 4
                for j, value in enumerate(window[dt]["end"], 1):
                    assert abs(float(cells.nth(j).inner_text().replace(",", "."))-value) < 5.1e-6
            page.click("#next")
            assert number("#which") == 92
            page.click("#prev")
            assert number("#which") == 91
            for duration in ("456", "365"):
                page.select_option("#duration", duration)
                rows = summaries if duration == "365" else summaries["extended"]
                for index, key in enumerate(("end", "daily_mean")):
                    page.select_option("#mode", index=index)
                    page.locator("#day").press("End")
                    assert abs(number("#mean")-rows[key]["mean"]) < 1e-6
                    assert abs(number("#delta")-rows[key]["last"]) < 1e-6
            for d in (90,91,92,129,257,457):
                page.select_option("#branch", str(d))
                for i, dt in enumerate((900,450,225)):
                    page.select_option("#dt", str(dt))
                    if d < 100:
                        expected = changes[f"{d}-{dt}"]["end"]
                    else:
                        case = {129:("base","half","quarter"), 257:("late","late_half","late_quarter"),
                                457:("annual","annual_half","annual_quarter")}[d][i]
                        expected = {k:v[0] for k,v in summaries["switches"][case]["daily"].items()}
                    for item in ("light","total","state"):
                        assert abs(number("#"+item)-expected[item]) < 1.e-6
            for d in ("129", "257"):
                page.select_option("#factor", d)
                for key, i in (("Home", 0), ("End", 24)):
                    page.locator("#hour").press(key)
                    expected = sum(x["hourly"][i] for x in summaries["factorial"][d].values())
                    assert abs(number("#shapley tr:last-child td:last-child")-expected) < 1.e-7
            for i in range(5):
                page.locator("#allow").press("Home" if i == 0 else "ArrowRight")
                counts = read("joint.json", ROOT)["constraints"][str(i/2)]
                assert number("#conflicts tr:last-child td:last-child") == counts["horizon_conflicts"]
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not any(v in page.inner_text("main") for v in ("NaN", "undefined", "Infinity"))
            page.close()
        assert not errors, errors
        app.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser")
    check(cli.parse_args().browser)

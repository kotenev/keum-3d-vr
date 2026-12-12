"""Offline desktop and mobile checks of solar planning and image rectification."""

import csv
import os
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from . import sun

PAGE = sun.ASSETS / "bench.html"


def check():
    with sync_playwright() as runtime, tempfile.TemporaryDirectory() as tmp:
        browser = runtime.chromium.launch(executable_path=os.getenv("BENCH_BROWSER"))
        for width in (390, 1280):
            page = browser.new_page(viewport={"width": width, "height": 920}, offline=True)
            errors = []
            page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            page.goto(PAGE.resolve().as_uri())
            page.locator("#example").click()
            assert "16,72" in page.locator("#out").inner_text()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=f"build/bench-{width}.png", full_page=True)
            with sun.PLAN.open() as f:
                for row in list(csv.DictReader(f))[::7]:
                    actual = page.evaluate(
                        """t=>{const z=zenith(Date.parse(t),55.7558,37.6173);
                        return modelQ.map(q=>1000*Math.tan(sight(z,q)*rad))}""",
                        row["plan_utc"],
                    )
                    assert (
                        max(
                            abs(x - float(row[k + "_center_mm"]))
                            for x, k in zip(actual, ("outside", "inverse"))
                        )
                        < 1.0e-6
                    )
            # Synthetic projective image. Corners are deliberately skewed.
            values = page.evaluate("""()=>{
                const map=([x,y])=>[(3*x+y*.2+22)/(1+x*.001),(y*2+125)/(1+x*.001)];
                const a=rectify([[0,-40],[180,-40],[180,40],[0,40]].map(map));
                return a(map([120,-8]));
            }""")
            assert abs(values[0] - 120) + abs(values[1] + 8) < 1.0e-7
            for key, value in {
                "code": "trial",
                "cal": "test",
                "dh": 0.5,
                "dr": 1,
                "clock": 1,
                "level": 1,
                "sky": 2,
                "offset": 600,
            }.items():
                page.fill("#" + key, str(value))
            image = Path(tmp) / "synthetic.png"
            page.evaluate("""()=>{
                const v=document.createElement("canvas");
                v.width=1000;v.height=500;v.id="synthetic";
                document.body.appendChild(v);
                const g=v.getContext("2d");g.fillStyle="gray";g.fillRect(50,50,900,400);
                g.fillStyle="white";g.fillRect(180,240,65,20);
            }""")
            page.locator("#synthetic").screenshot(path=image)
            page.locator("#photo").set_input_files(image)
            canvas = page.locator("#image")
            canvas.wait_for()
            for x, y in [(50, 50), (950, 50), (950, 450), (50, 450), (500, 250), (180, 250), (245, 250)]:
                canvas.evaluate(
                    """(c,xy)=>{const r=c.getBoundingClientRect();
                    c.dispatchEvent(new MouseEvent('click',{clientX:Math.round(r.x+r.width*xy[0]/1000),
                    clientY:Math.round(r.y+r.height*xy[1]/500)}))}""",
                    [x, y],
                )
            assert page.is_enabled("#use"), page.inner_text("#prompt")
            page.click("#use")
            page.click("#compare")
            assert "Внешняя · совместима" in page.inner_text(
                "#out"
            ) and "Инверсия · вне интервала" in page.inner_text("#out")
            with page.expect_download() as downloaded:
                page.click("#save")
            output = Path(tmp) / "test.csv"
            downloaded.value.save_as(output)
            info = sun.analyze(output)["observations"]["trial"]
            assert info["outside"]["compatible"] and not info["inverse"]["compatible"]
            page.fill("#far", "700")
            page.click("#compare")
            assert page.is_disabled("#save") and not errors, errors
            page.close()
            print(width, "OK")
        browser.close()


if __name__ == "__main__":
    check()

"""Verify the standalone field viewer at phone and desktop sizes."""
from playwright.sync_api import sync_playwright
from .view import OUTPUT
import argparse


def smoke(chrome):
    errors=[]
    with sync_playwright() as pw:
        app=pw.chromium.launch(executable_path=chrome)
        page=app.new_page()
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
        page.goto(OUTPUT.resolve().as_uri())
        assert page.inner_text("#hour")=="48 ч"
        for width in (1280,390):
            page.set_viewport_size(dict(width=width,height=950))
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.set_viewport_size(dict(width=width,height=page.evaluate("document.documentElement.scrollHeight")))
            page.screenshot(path=f"build/continuum-{width}.png")
        def pixels(canvas):
            return page.locator(canvas).evaluate("c=>c.toDataURL()")
        initial=pixels("#earth")
        for scheme in ("interior","inverse"):
            page.select_option("#geo",scheme)
            assert pixels("#earth")!=initial
        page.select_option("#field","wind")
        page.locator("#time").press("Home")
        assert page.inner_text("#hour")=="0 ч"
        for name in ("half_dt","step24","horizontal32","horizontal48"):
            page.select_option("#cells",name)
            for var in ("w","condensate"):
                page.select_option("#local",var)
                page.locator("#step").press("Home")
                first=pixels("#box")
                page.locator("#step").press("End")
                assert first!=pixels("#box")
        assert not errors,errors
        app.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser")
    smoke(parser.parse_args().browser)

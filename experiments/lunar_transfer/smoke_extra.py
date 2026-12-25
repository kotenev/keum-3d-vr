"""Optional acceptance check for the packaged HTML using Playwright and Chromium."""
import csv
import shutil
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright


def smoke(path, snapshots=None):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which('chromium'), headless=True)
        for width in (1340,390):
            errors=[]
            page=browser.new_page(viewport={'width':width,'height':920},offline=True)
            page.set_default_timeout(4500)
            page.on('pageerror',lambda e: errors.append(str(e)))
            page.goto(path.resolve().as_uri())
            read=lambda s:page.locator('#'+s).inner_text()
            print(width,read('id'),read('stats'),errors,flush=True)
            if snapshots:
                page.screenshot(path=str(snapshots/f'orbit-{width}.png'),full_page=True)
            assert not errors and read('id')=='EDC-1030930-1'
            assert '0,139' in read('stats') and '622' in read('stats')
            assert '12,83' in read('transfer')
            page.select_option('#model','de440_target_m')
            assert '0,128' in read('stats')
            page.select_option('#target','Lunokhod 1')
            assert '151' in read('stats') and '0,126' in read('stats')
            page.select_option('#model','de421_m')
            page.click('#first')
            assert read('id')=='NP-3258'
            assert page.evaluate('document.documentElement.scrollWidth')<=width
            assert page.locator('#pair option').count()==32
            assert '0,247' in read('comparison')
            page.click('#next')
            assert read('id')!='NP-3258'
            page.click('#prev')
            assert read('id')=='NP-3258'
            page.click('#pulse')
            page.wait_for_function('document.getElementById("scrub").value=="1000"')
            page.click('[data-mode=old]')
            assert page.locator('#pulse').is_disabled()
            page.click('[data-mode=keum]')
            page.press('#orbit','ArrowLeft')
            page.click('#reset')
            page.click('#readout summary')
            if snapshots:
                page.screenshot(path=str(snapshots/f'keum-{width}.png'),full_page=True)
            for s,n in [('early',2766),('apollo',4296),('flagged',21),('clean',4989),('extra',622),('extra_flagged',93),('edc',71),('late',1530)]:
                page.select_option('#subset',s)
                assert int(page.locator('#event').get_attribute('max'))+1==n
                if s=='edc':
                    page.select_option('#station','MATM')
                    assert page.locator('#event').get_attribute('max')=='1'
                page.select_option('#target',index=1)
                page.click('#chart')
                assert read('id') and 'NaN' not in page.locator('body').inner_text()
            page.select_option('#subset','apollo')
            for item in page.locator('#model option').all():
                page.select_option('#model',item.get_attribute('value'))
                page.click('#worst')
                assert 'NaN' not in read('stats')
            page.select_option('#model','de421_m')
            page.click('#worst')
            assert read('id')=='NP-3495'
            with page.expect_download() as dl:
                page.click('#export')
            with dl.value.path().open(encoding='utf-8-sig',newline='') as f:
                rows=list(csv.DictReader(f))
            assert len(rows)==len(set(r['uid'] for r in rows))==4296
            page.click('#second')
            assert read('id')=='NP-3733'
            page.click('#first')
            assert read('id')=='NP-3258'
            page.select_option('#pair',index=31)
            page.click('#second')
            assert read('id')!='NP-3733'
            assert not errors,errors
            print('OK',width,'offline, controls, graph, filters, models, CSV, pairs')
            page.close()
        browser.close()


if __name__=='__main__':
    smoke(Path(sys.argv[1]),Path(sys.argv[2]) if len(sys.argv)>2 else None)

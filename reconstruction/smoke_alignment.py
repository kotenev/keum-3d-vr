"""Exercise fit/OCR UI on labelled synthetic fixtures, never human approvals."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reconstruction.ocr_candidates import extract_ocr
from reconstruction.smoke_workbench import CANONICAL, digest, local_server, require
from reconstruction.validate_reviews import verify


def run(output, browser_path=None):
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT / 'build'), 'Smoke output must stay under build/')
    output.mkdir(parents=True, exist_ok=True)
    before = {str(path.relative_to(ROOT)): digest(path) for path in CANONICAL}
    report = {'schema': 'keum.alignment-ocr-smoke.v1', 'status': 'running', 'checks': {},
              'page_errors': [], 'request_failures': [], 'dialogs': [],
              'fixtures': 'Synthetic pixels and point correspondences only; not expert review or publication evidence.',
              'human_reviews_created': 0, 'manual_verified_records_created': 0}
    try:
        from playwright.sync_api import sync_playwright, expect

        source = output / 'synthetic-source.png'
        model = output / 'synthetic-model.svg'
        image = np.full((400, 500, 3), 255, np.uint8)
        cv2.putText(image, 'KEUM TEST 123', (40, 350), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 2)
        for x, y in ((70, 65), (270, 65), (70, 265), (120, 115), (220, 115), (170, 215)):
            cv2.circle(image, (x, y), 5, (0, 0, 0), 2)
        cv2.imwrite(str(source), image)
        model.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="500" height="400" viewBox="0 0 500 400">'
                         '<path d="M50 50L250 50L50 250Z" fill="none" stroke="blue"/>'
                         '<circle cx="100" cy="100" r="5"/><circle cx="200" cy="100" r="5"/>'
                         '<circle cx="150" cy="200" r="5"/></svg>', encoding='utf-8')
        source_sha, model_sha = digest(source), digest(model)
        manifest = {'records': [{'image_id': 1, 'original_size': [500, 400], 'sha256': source_sha}]}
        links = {'records': [{'concept_id': 1, 'link_status': 'unresolved'}]}
        ocr = extract_ocr(source, expected_sha256=source_sha, image_size=[500, 400], output_dir=output / 'ocr', psm=11)
        require(bool(ocr['words']), 'Actual Tesseract produced no candidate words for the synthetic label')
        report['ocr_word_count'] = len(ocr['words'])
        report['tesseract_version'] = ocr['engine']['version']
        report['source_sha256'] = source_sha
        report['model_sha256'] = model_sha
        with local_server() as base, sync_playwright() as playwright:
            options = {'headless': True}
            if browser_path:
                options['executable_path'] = browser_path
            browser = playwright.chromium.launch(**options)
            report['browser_version'] = browser.version
            context = browser.new_context(viewport={'width': 1440, 'height': 1100}, accept_downloads=True)
            page = context.new_page()
            page.on('pageerror', lambda error: report['page_errors'].append(str(error)))
            page.on('requestfailed', lambda request: report['request_failures'].append(request.url))
            page.on('dialog', lambda dialog: (report['dialogs'].append(dialog.message), dialog.accept()))
            page.goto(base + '/reconstruction/manual_workbench.html', wait_until='load')
            page.locator('#image').set_input_files(str(source))
            expect(page.locator('#bindings')).to_contain_text(source_sha)
            page.locator('#modelFile').set_input_files(str(model))
            expect(page.locator('#bindings')).to_contain_text(model_sha)
            page.locator('#imageId').fill('1'); page.locator('#conceptId').fill('1')

            def click_points(mode, values):
                page.locator('#mode').select_option(mode)
                for x, y in values:
                    box = page.locator('#draw').bounding_box()
                    require(box is not None, 'Source image overlay has no geometry')
                    page.locator('#draw').click(position={'x': box['width'] * x / 500, 'y': box['height'] * y / 400})

            calibration_model = [[50, 50], [250, 50], [50, 250]]
            calibration_reference = [[70, 65], [270, 65], [70, 265]]
            click_points('calibration_model', calibration_model)
            click_points('calibration_reference', calibration_reference)
            page.locator('#fitAlignment').click()
            expect(page.locator('#fitStatus')).to_contain_text('similarity')
            require(page.locator('#status').input_value() == 'draft', 'Fit promoted a review')
            matrix = json.loads(page.locator('#fitDiagnostics').inner_text())['matrix']
            require(abs(matrix[0][2] - 20) < .1 and abs(matrix[1][2] - 15) < .1, 'UI did not recover the synthetic translation')
            page.locator('#fitKind').select_option('affine')
            expect(page.locator('#fitStatus')).to_contain_text('не рассчитана')
            page.locator('#fitAlignment').click()
            expect(page.locator('#fitStatus')).to_contain_text('affine')
            report['checks']['similarity_and_affine_fit_stay_draft'] = 'passed'

            validation_reference = [[120, 115], [220, 115], [170, 215]]
            click_points('reference', validation_reference)
            # The model overlay is transformed; inverse mapping must export its
            # original coordinates, not fit the held-out points a second time.
            click_points('model', validation_reference)
            measured = json.loads(page.locator('#log').inner_text())
            require(measured['rmse_px'] < .2 and measured['coordinate_sets_disjoint'], 'Transformed held-out points failed')
            with page.expect_download() as downloaded:
                page.locator('#export').click()
            review_path = output / 'synthetic-fit-draft.json'
            downloaded.value.save_as(review_path)
            record = json.loads(review_path.read_text())
            result = verify(record, manifest, links, source_root=output, model_root=output)
            require(result['alignment_replay']['matrix_replayed'] and not result['manual_declaration_accepted'], 'Backend did not replay the draft safely')
            require(record['reviewer'] == '' and record['reviewed_at'] is None and all(check['status'] == 'pending' for check in record['checks'].values()), 'Smoke created an attestation')
            require(record['points']['model'][0] != record['points']['reference'][0], 'Model clicks lost their inverse mapping')
            report['draft_validation'] = result
            report['checks']['inverse_click_mapping_and_backend_residuals'] = 'passed'

            page.locator('#ocrFile').set_input_files(str(output / 'ocr/ocr-candidates.json'))
            expect(page.locator('#ocrStatus')).to_contain_text('загрузите ocr.tsv')
            require(page.locator('[data-ocr]').count() == 0, 'Unbound OCR JSON was drawn')
            page.locator('#ocrTsv').set_input_files(str(output / 'ocr/ocr.tsv'))
            expect(page.locator('#ocrStatus')).to_contain_text('Текст не проверен')
            require(page.locator('[data-ocr]').count() == len(ocr['words']), 'OCR word boxes were lost')
            require(page.locator('#check_text_labels').input_value() == 'pending', 'OCR promoted text verification')
            page.screenshot(path=str(output / 'alignment-ocr-workbench.png'), full_page=True)
            report['checks']['exact_tsv_ocr_overlay_without_approval'] = 'passed'

            altered = json.loads((output / 'ocr/ocr-candidates.json').read_text())
            altered['words'][0]['text'] += '-fabricated'
            altered_path = output / 'tampered-ocr.json'
            altered_path.write_text(json.dumps(altered))
            with page.expect_event('dialog') as blocked:
                page.locator('#ocrFile').set_input_files(str(altered_path))
            require('не воспроизводится' in blocked.value.message, 'Tampered OCR content was accepted despite bound TSV')
            require(page.locator('[data-ocr]').count() == 0, 'Rejected OCR remained visible')
            report['checks']['tampered_ocr_fails_closed'] = 'passed'

            click_points('reference', [calibration_reference[0]])
            click_points('model', [calibration_reference[0]])
            with page.expect_event('dialog') as blocked:
                page.locator('#export').click()
            require('пересекаются' in blocked.value.message, 'Calibration points were accepted as held-out checks')
            page.locator('#undo').click(); page.locator('#undo').click()
            report['checks']['calibration_validation_overlap_blocked'] = 'passed'

            page.locator('#clearFit').click()
            with page.expect_download() as downloaded:
                page.locator('#export').click()
            pending_path = output / 'synthetic-pending-calibration.json'
            downloaded.value.save_as(pending_path)
            pending_record = json.loads(pending_path.read_text())
            require('alignment_draft' in pending_record and 'alignment' not in pending_record, 'Pending calibration was silently lost')
            require(verify(pending_record, manifest, links, source_root=output, model_root=output)['calibration_draft_present'], 'Backend lost incomplete draft calibration')
            with page.expect_event('dialog'):
                page.locator('#review').set_input_files(str(pending_path))
            require(page.locator('#status').input_value() == 'draft' and not page.locator('#validationOnly').is_checked(), 'Import transferred an attestation')
            page.locator('#fitAlignment').click()
            expect(page.locator('#fitStatus')).to_contain_text('affine')
            report['checks']['pending_calibration_export_import_and_refit'] = 'passed'

            page.locator('#clear').click()
            click_points('calibration_model', [[50, 50], [100, 100], [150, 150]])
            click_points('calibration_reference', [[70, 65], [120, 115], [170, 165]])
            with page.expect_event('dialog') as blocked:
                page.locator('#fitAlignment').click()
            require('коллинеарна' in blocked.value.message, 'Degenerate affine fit was accepted')
            require(page.locator('#status').input_value() == 'draft', 'Failed fit promoted review status')
            report['checks']['degenerate_affine_ui_blocked'] = 'passed'
            require(not report['page_errors'] and not report['request_failures'], 'Browser errors were observed')
            context.close(); browser.close()
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = {'type': type(exc).__name__, 'message': str(exc)}
    after = {str(path.relative_to(ROOT)): digest(path) for path in CANONICAL}
    report['canonical_records_changed'] = [name for name, value in before.items() if after.get(name) != value]
    if report['canonical_records_changed']:
        report['status'] = 'failed'
    report['canonical_sha256'] = before
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'checks': report['checks'], 'error': report.get('error'),
                      'report': str((output / 'report.json').relative_to(ROOT))}, ensure_ascii=False))
    return 0 if report['status'] == 'passed' else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/alignment-ocr-smoke')
    parser.add_argument('--browser')
    args = parser.parse_args(argv)
    return run(args.output, args.browser)


if __name__ == '__main__':
    raise SystemExit(main())

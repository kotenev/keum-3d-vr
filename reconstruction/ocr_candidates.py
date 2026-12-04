"""Optional Tesseract TSV extraction with exact bytes and unverified word boxes.

This module never edits geometry, transcriptions, page evidence or review status.
It deliberately retains the original TSV so candidate parsing is replayable.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess

FIELDS = ('level', 'page_num', 'block_num', 'par_num', 'line_num', 'word_num',
          'left', 'top', 'width', 'height', 'conf', 'text')
PSM = {1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13}


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def parse_tsv(raw, image_size):
    """Keep level-5 words in original-image pixels; reject malformed output.

    Non-word structural rows are counted, not presented as recognized labels.
    No confidence threshold discards inconvenient words; -1 remains unscored.
    """
    if (not isinstance(image_size, list) or len(image_size) != 2
            or any(type(value) is not int or value <= 0 for value in image_size)):
        raise ValueError('OCR requires original image dimensions')
    try:
        source = io.StringIO(raw.decode('utf-8-sig'), newline='')
    except UnicodeError as exc:
        raise ValueError('Tesseract TSV is not UTF-8') from exc
    rows = csv.DictReader(source, delimiter='\t', quoting=csv.QUOTE_NONE)
    if rows.fieldnames != list(FIELDS):
        raise ValueError('Tesseract TSV header is invalid')
    words = []
    structural_rows = blank_word_rows = 0
    seen = set()
    for line_number, row in enumerate(rows, 2):
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f'Tesseract TSV row {line_number} has the wrong column count')
        try:
            values = {key: int(row[key]) for key in FIELDS[:10]}
            confidence = float(row['conf'])
        except ValueError as exc:
            raise ValueError(f'Tesseract TSV row {line_number} has invalid numeric fields') from exc
        if (values['level'] not in range(1, 6) or any(values[key] < 0 for key in FIELDS[1:10])
                or not math.isfinite(confidence) or not -1 <= confidence <= 100):
            raise ValueError(f'Tesseract TSV row {line_number} is outside supported ranges')
        if values['level'] != 5:
            structural_rows += 1
            continue
        text = row['text']
        if not text.strip():
            blank_word_rows += 1
            continue
        left, top, width, height = (values[key] for key in ('left', 'top', 'width', 'height'))
        if (values['page_num'] != 1 or width <= 0 or height <= 0
                or left + width > image_size[0] or top + height > image_size[1]):
            raise ValueError(f'Tesseract word at row {line_number} is outside the single source image')
        locator = [values[key] for key in FIELDS[1:6]]
        if tuple(locator) in seen:
            raise ValueError('Tesseract TSV contains duplicate word locators')
        seen.add(tuple(locator))
        words.append({'text': text, 'bbox_xywh': [left, top, width, height],
                      'confidence': confidence, 'tsv_line': line_number,
                      'locator': dict(zip(FIELDS[1:6], locator)),
                      'status': 'unverified-ocr-candidate', 'transcription_verified': False})
    return {'words': words, 'structural_rows': structural_rows, 'blank_word_rows': blank_word_rows}


def extract_ocr(source, *, expected_sha256, image_size, output_dir,
                language='eng', psm=11, timeout=60, executable='tesseract', tessdata_dir=None):
    source, output_dir = Path(source), Path(output_dir)
    if not isinstance(language, str) or not re.fullmatch(r'[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*', language):
        raise ValueError('OCR language must be an explicit Tesseract language or + separated list')
    if type(psm) is not int or psm not in PSM:
        raise ValueError('OCR page segmentation mode must perform text recognition (1 or 3–13)')
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('OCR timeout must be a positive finite number')
    resolved = shutil.which(str(executable))
    if resolved is None:
        raise ValueError('requested Tesseract executable is unavailable')
    if sha256(source.read_bytes()) != expected_sha256:
        raise ValueError('source bytes changed before OCR')

    def invoke(arguments):
        try:
            result = subprocess.run([resolved, *arguments], capture_output=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Tesseract timed out; no transcription is verified') from exc
        except OSError as exc:
            raise ValueError('Tesseract could not start') from exc
        if result.returncode:
            detail = result.stderr.decode('utf-8', errors='replace').strip()[:1000]
            raise ValueError(f'Tesseract exited {result.returncode}: {detail}')
        return result

    version_raw = invoke(['--version']).stdout
    version = version_raw.decode('utf-8', errors='replace').splitlines()
    if not version or not version[0].lower().startswith('tesseract '):
        raise ValueError('unexpected Tesseract version response')
    tessdata_options = ['--tessdata-dir', str(Path(tessdata_dir).resolve())] if tessdata_dir else []
    language_raw = invoke(['--list-langs', *tessdata_options]).stdout
    language_lines = language_raw.decode('utf-8', errors='replace').splitlines()
    installed = [line.strip() for line in language_lines[1:] if line.strip()]
    required_languages = sorted(set(language.split('+')) | ({'osd'} if psm in (1, 12) else set()))
    if any(item not in installed for item in required_languages):
        raise ValueError('requested OCR language is not installed')
    directory_match = re.fullmatch(r'List of available languages in "(.+)" \(\d+\):', language_lines[0] if language_lines else '')
    if not directory_match:
        raise ValueError('Tesseract did not identify its language-model directory')
    language_root = Path(directory_match.group(1)).resolve()
    model_paths = {name: language_root / (name + '.traineddata') for name in required_languages}
    if any(not path.is_file() for path in model_paths.values()):
        raise ValueError('Tesseract language model bytes are unavailable for provenance')
    model_hashes = {name: sha256(path.read_bytes()) for name, path in model_paths.items()}
    binary_hash = sha256(Path(resolved).read_bytes())
    result = invoke([str(source.resolve()), 'stdout', '-l', language, '--psm', str(psm), *tessdata_options, 'tsv'])
    if sha256(source.read_bytes()) != expected_sha256:
        raise ValueError('source bytes changed during OCR')
    if binary_hash != sha256(Path(resolved).read_bytes()) or model_hashes != {name: sha256(path.read_bytes()) for name, path in model_paths.items()}:
        raise ValueError('Tesseract binary or language models changed during OCR')
    parsed = parse_tsv(result.stdout, image_size)
    record = {
        'schema': 'keum.ocr-candidates.v1', 'status': 'unverified-ocr-candidates',
        'source_filename': source.name, 'source_sha256': expected_sha256,
        'image_size': image_size, 'coordinate_system': 'source-image-pixels',
        'engine': {'name': 'tesseract', 'version': version[0], 'version_details': version,
                   'binary_sha256': binary_hash, 'language_models_sha256': model_hashes,
                   'language': language, 'psm': psm, 'timeout_seconds': timeout},
        'tsv_path': 'ocr.tsv', 'tsv_sha256': sha256(result.stdout),
        'parser_sha256': sha256(Path(__file__).read_bytes()), **parsed,
        'stderr': result.stderr.decode('utf-8', errors='replace').strip(),
        'transcription_verified': False, 'manual_review': False, 'scientific_claim_verified': False,
        'limitations': ['Word boxes and text are engine candidates only.',
                        'Confidence is an engine score, not a calibrated probability.',
                        'OCR does not establish source interpretation, exact labels or page evidence.'],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / 'ocr.tsv').write_bytes(result.stdout)
    (output_dir / 'ocr-candidates.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return record

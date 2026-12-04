# KEUM 49-source reconstruction — candidate extraction and QA

This module runs **automated geometric candidate extraction** for 49 source images. It does **not** recover a semantically correct vector original automatically, and its edge F1 score must not be reported as source-fidelity accuracy.

## Setup and execution

```bash
python3 -m pip install -r reconstruction/requirements.txt
python3 -m unittest discover -s reconstruction -p 'test_*.py'
python3 reconstruction/pipeline.py --sources /path/to/49/images --output build/reconstruction
```

Use a source folder containing **only** the 49 intended image files in their original order. For this particular source corpus, files `65782.jpg` through `65830.jpg` were processed in ascending order. Original raster images are not committed to GitHub because redistribution rights are not established.

## Output

Each `image_NN/` directory contains `candidates.json`, `candidates.svg`, `overlay.jpg`, `edges.png`, and `audit.json`. The root contains `manifest.json`, `QA_REPORT.md`, and `extraction-audit.json`. Source/output hashes, runtime versions and detector configuration bind the audit to actual files. A failed or partial run never reports a completed audit.

`--max-lines`, `--max-circles` and `--max-polygons` keep defaults 140/50/60. Zero disables emission of that type. Per-image audits record eligible detections before caps, emitted/dropped counts and actual truncation separately from merely reaching a cap. These are detector counts, not counts of meaningful source objects. Default geometry and the historical 850px manifest remain byte compatible.

Optional `--ocr --ocr-language eng --ocr-psm 11` uses local Tesseract on the original image, writing separate `ocr.tsv` and `ocr-candidates.json`. It records word text, original-pixel boxes, confidence, TSV locators, source/output hashes, Tesseract version/binary hash and traineddata hashes. Choose installed languages explicitly, optionally with `--tessdata-dir`. Missing engine/language, malformed output and timeout are reported as failures. OCR never creates a verified transcription, edits geometry or approves content.

Open `reconstruction/review.html` locally to inspect candidates over an image. Click a candidate and press Delete to reject it; export a JSON draft. The tool does not automatically promote a candidate to `verified`.

## QA metrics

Edge F1 is computed between Canny edges and the rasterized extracted candidate primitives, within a 3-pixel tolerance. This is **in-sample extraction overlap**, not ground-truth vector accuracy or semantic/topological equivalence. For source-fidelity measurement, manually annotate matching reference and model control points, then run `concept_engine/fidelity.py`.

## Review gate

A reconstruction becomes `verified` only after: (1) source provenance confirmed; (2) manual topology and text labels checked; (3) geometric alignment and scale normalized; (4) independent metrics computed; (5) reviewer and date recorded. All 49 remain `unverified` at this stage.

The current `manual_workbench.html` exports scoped `manual-review.v2` declarations. Optional similarity/affine fitting uses explicit calibration pairs, while separate validation pairs measure residuals after transformation. `validate_reviews.py` recomputes the matrix, rejects degenerate fits, matrix tampering and reused coordinates, and preserves every existing source/model byte, scope, timestamp and human-declaration guard. It does not establish reviewer identity or scientific truth. Pending calibration can be exported as a draft and resumed; fitting never promotes status.

Load both OCR JSON and its exact TSV to display source-bound word boxes. The UI replays TSV rows and keeps text-label review pending. No source pixels or OCR text are uploaded.

```bash
python reconstruction/smoke_workbench.py --output build/ui-smoke
python reconstruction/smoke_alignment.py --output build/alignment-ocr-smoke
```

Browser smokes require Playwright/Chromium; the second also requires Tesseract with English data. `--browser /path/to/chromium` supports an explicitly installed executable. Fit/OCR smoke uses labelled synthetic fixtures, creates only drafts and verifies canonical files remain unchanged.

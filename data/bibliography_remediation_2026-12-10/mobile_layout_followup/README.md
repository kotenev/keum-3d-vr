# Mobile review interface follow-up — 2026-12-10

The first published bibliography revision, `c89ba4691887725f5fe1be611577f6983117b36b`, failed its real-browser check at 390 px in [run 48606063514](https://github.com/kotenev/keum-3d-vr/actions/runs/48606063514). The browser launched successfully; the failure was `real_packet_layout_overflows`, after 70 bibliography tests, package reproduction and generated-document checks passed. The online source check was skipped after that failure.

`initial-ui-smoke.json` and `initial-job.log` preserve the original failure. `provenance.json` records its run, job, artifact and checksums; the downloaded original ZIP was checked against GitHub's SHA-256 before extraction.

The HTML generator now wraps long source identifiers and edition hashes and allows grid, toolbar and form controls to fit narrow containers. The change does not hide horizontal overflow. The current review bundle was regenerated from unchanged canonical source attributions with a new dated snapshot and the current code fingerprints; the documentation copy is byte-identical to its HTML. Previous bundles remain available at the original commit.

The browser check measures both the real 126-card packet and a synthetic export fixture at 320, 390 and 1280 px, with source details collapsed and expanded. Reports preserve viewport and document widths, details state and a bounded list of overflowing elements. All six layout states are recorded before a layout failure is reported. The synthetic export and validation are performed once; the real packet remains read-only, with reviewer identities and decisions blank.

Local verification and test results are recorded separately from live CI. Chromium installation in the local environment was denied, so local unit tests do not establish browser success. The required Playwright browser checks and online source checks remain enforced by the GitHub workflow; their actual results belong to the exact published head and run.

This fix creates no human reviews, does not alter source attributions or metadata decisions, and does not change model-selection contracts or scientific statuses.

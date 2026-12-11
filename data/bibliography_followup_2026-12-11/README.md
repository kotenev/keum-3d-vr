# Bibliography follow-up — 2026-12-11

This separate, dated stage reduces **734 pending findings to 587** by replaying **147 AI-assisted bibliographic decisions**: 143 contributor/byline displays, one complete Oxford title, and three IOP chapter-container distinctions. It preserves all original observations, finding IDs, DOI manifestations, canonical records, scientific statuses, and the previous dated batch.

The authoritative status of this stage is `latest-status.json`; the full report is `after.json.gz`. Remaining findings are **520 contributor variants, 66 DOI identity reviews, and one Brill digital-unit type contradiction**. No work/person identities are merged, no independent-work count is inferred, and no human reviews are added.

## Files and provenance

| File | Purpose |
| --- | --- |
| `remediation-ledger.json` | SHA-256 bindings to the previous report and both new decision registries |
| `active-resolutions.json` | 144 exact field decisions, including mandatory selected contributor roles |
| `container-resolutions.json` | Three pairwise distinctions among IOP chapter manifestations |
| `publisher-evidence.json` | 147 necessary bibliographic extractions, source URLs and response hashes |
| `supplemental-publisher-evidence.json` | 31 explicitly labelled publisher metadata excerpts; no fresh raw HTML verification is claimed for them |
| `container-evidence.json` | Exact book titles, parent DOI identities, chapter numbers, pages and literal edition label |
| `initial-primary-validation.json` | Initial raw validation of 116 HTML extractions and the three chapter pagination records, plus pinned validation of 31 retrieved metadata excerpts |
| `conflict-reviews.json` | Specific rationale, selected value, role and provenance for each field decision |
| `rejected-candidates.json` | Five automatic exports requiring contributor-role review; four subsequently resolved from explicit source display, one remains pending |
| `acquisition-receipts.json.gz` | All 568 target DOI attempts: 118 candidates and 450 blocked or ambiguous results |
| `parent-acquisition-receipts.json` | Three additional IOP parent pages: generic extraction rejected missing DOI tags; separate review checked exact visible DOI lines |
| `after.json.gz`, `audit.json` | Exact replay output and complete stage audit |
| `remaining-review-queue.json.gz`, `remaining-review-queue.csv` | All 734 baseline pending IDs, including the 147 newly resolved rows and actionable blockers for the remaining 587 |
| `latest-status.json` | Current counts and scope of this stage, independent of frozen earlier status artifacts |
| `manifest.json` | Hashes of all published artifacts in this directory |

Publisher HTML and complete articles are **not distributed**. Raw response bytes were retained only in the ignored build cache for initial checking. Public files contain bibliographic fields, short typed locators, source hashes and retrieval receipts. Ephemeral session codes are omitted from public source URLs; their full original URL is represented only by a hash. Date-labelled batch paths use Moscow's local date; exact retrieval/review times are recorded in UTC.

## Specific scope decisions

The complete title *The Western Esoteric Traditions: A Historical Introduction* comes from [Oxford's exact book record](https://academic.oup.com/book/9553?login=false).

The two Aestimatio reviews explicitly distinguish reviewed-book contributors from [Indra Kagis McEwen](https://jps.library.utoronto.ca/index.php/aestimatio/article/view/25864) and [Jole Shackelford](https://jps.library.utoronto.ca/index.php/aestimatio/article/view/25946), the review authors. IntechOpen's [Vortex Dynamics and Optical Vortices](https://www.intechopen.com/books/5370) and [Electromagnetic Radiation](https://www.intechopen.com/books/1543) explicitly label their participants as editors; `selected_qualifier: editor` survives replay. Names and apparent publisher spelling errors remain literal source-specific displays, without person-authority reconciliation.

Three identically titled *Polarization optics* chapters have explicit parent DOI relations and different publisher containers: [2015 Physics of the Lorentz Group](https://iopscience.iop.org/book/mono/978-1-6817-4254-0) chapter 9, pages 9-1–9-10; [2019 Mathematical Devices for Optical Sciences](https://iopscience.iop.org/book/mono/978-0-7503-1614-9) chapter 10, pages 10-1–10-15; and [2021 Physics of the Lorentz Group (Second Edition)](https://iopscience.iop.org/book/mono/978-0-7503-3607-9) chapter 12, pages 12-1–12-17. All DOIs remain separate. Possible chapter reuse and independent underlying work counts remain unassessed. Absent edition labels remain unknown.

The Brill DOI `10.1163/1873-8338_dgwe_dgwe_164` remains unresolved: HTTP 403 prevents confirmation of the exact digital unit's type. A printed dictionary entry is not used as a substitute. The author/introduction roles for `10.4324/9780203220054` also remain open until the exact edition bridge is established.

## Offline verification

From the repository root:

```bash
python -m bibliography_tools.primary_metadata_followup verify
python -m unittest bibliography_tools.test_primary_metadata_followup bibliography_tools.test_primary_container_followup -v
```

Replay checks the exact field assertion fingerprints, selected roles, publisher metadata and container locators, deposited parent relationships, artifact bindings, complete baseline queue, and saved outputs. It reports `raw_sources_revalidated_during_replay: false`. Initial raw validation and later offline replay are separate facts.

The generic acquisition command produces unapproved candidates only and requires a new output directory. Network failure, absent typed metadata, truncated bylines, conflicting contributor tags, and mismatched identity remain explicit failures. They do not produce editorial decisions or scientific approval.

# Fresh checkout verification

The verification snapshot contains all seven completed ozone tasks and the final data and storage index. Its tree and local commit are recorded in run-summary.json; final documentation and verification logs were added after this data snapshot.

All twelve large payload destinations were absent before restoration. The restore command recreated all twelve from the recorded parts, checked the seven canonical payloads, and reproduced the recovery provenance audit. The fixed-grid, continuous-profile, execution-integrity and figure verifiers then passed. No physical solver was executed and no tracked snapshot file changed.

These are local reproducibility checks. The archived false scalar-convergence flag remains false; source and field checks do not change it. Remote CI checks are associated separately with the eventual published commit.

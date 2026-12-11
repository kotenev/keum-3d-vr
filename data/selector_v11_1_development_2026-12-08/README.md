# v11.1 development evidence

`parent-v11.json` is the immutable declaration of the actual v11 parent:
source commit `2c006819d2adb93c87b1c84e4ff1c40c4566c1c9`, all five live reports,
215 completed raw calls, raw exact 209/215 and pipeline exact 215/216.
The original false abstention on `isolated-ai-20261204-050` remains in those reports.
All 292 referenced files are SHA-256 bound. No original gold or gate was changed.

`independent-ai-policy-review/` preserves initial failing probes and the final
20/20 no-inference review. The reviewer did not edit the implementation. Its
recorded test-file hash predates the additional archived-050 regression test;
the two production files have exactly the reviewed final hashes. This is AI
assistance, not independent human validation, a new holdout evaluation or a
fresh-model quality result.

Counterfactual replays are emitted to new output locations. The source v10
report remains 209/216 and the source v11 report remains 215/216 even when the
current policy produces 216/216 on their preserved raw responses.

The running paired-block experiment remains pinned to v10/v11 and is outside
this parent declaration. It cannot be relabelled as a v11.1 controlled experiment.
The original single-host plan, the proposed and clarified holdouts, all AI
reviews and the unfilled human review packets are preserved under their original
identities. The implementer has seen the holdout questions before this follow-up;
neither proposed holdout has been evaluated.

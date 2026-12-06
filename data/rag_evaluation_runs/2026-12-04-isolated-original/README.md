# Original isolated AI-authored RAG failure

`artifact.zip` is the exact, unmodified 91,323-byte GitHub Actions artifact
15863780441 from failed run 47375147256, head
`38368f319fe13aa6e53a0437b939e44410e0de07`. The evaluator ran the separate frozen
baseline `d92edece77c63a5357c6870c2aa746f3d123d116`.

SHA-256: `9e3f2e79f9e7e28c3edb3d88abe96c5ba05aa84d83172652f87244e4efa516b6`.
All 17 ZIP members pass CRC; exact member hashes are in `artifact-audit.json`.
The archive contains complete raw model responses, original questions, seal,
intake, runtime metadata, container inspection and logs.

Recomputed result: 41/60 raw and pipeline exact matches; 16/40 false abstentions;
20/20 correct abstentions; 29/40 positive cases with complete visible context.
Three original quality gates failed. The failure is preserved.

Run `python -m validation.rag_regression audit-original`. Its integrity success
does not change the historical quality failure. Original per-case scores and
IDs are checked exactly. Derived float aggregates allow `1e-14` absolute
roundoff because the archived Python 3.11 `sum` differs by one ULP from newer
Python accumulation. Later reports use `math.fsum`.

The new implementation has inspected these cases. Later runs are exposed
regressions, not another blind test or independent human validation.

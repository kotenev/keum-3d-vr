# XR evidence intake example

`emulator-review-packet/` is a deterministic replay of two original diagnostic
downloads from GitHub Actions run 47668524948. Its source bytes are fixed to
commit `552de37a0c26fb2d666c5a82ea12a2b01dc13461`.

These are **IWER emulation captures**, not a physical headset qualification.
All 18 manual scenario results remain `not_recorded`; device/operator fields
remain empty. No operator declaration or independent approval has been made.

The original captures are retained without modification in
`data/ci_validation_2026-12-06/offline-webxr/`. Their SHA-256 values are:

- Atlas: `305eed9ac9112bdce67c900c94e8f1fac81423ea907890f315f352f437316abc`.
- Knowledge: `6279eaa8165939db6f0497285aaa17b045b8848e18f796fc073ee03e411e801a`.

Reproduce the packet in a new directory:

```bash
python -m web_support.xr_evidence packet \
  --capture data/ci_validation_2026-12-06/offline-webxr/atlas-diagnostics.json \
  --capture data/ci_validation_2026-12-06/offline-webxr/knowledge-diagnostics.json \
  --source-commit 552de37a0c26fb2d666c5a82ea12a2b01dc13461 \
  --output build/xr-example
```

The resulting six files must match the recorded packet byte-for-byte. The
separate evidence-audit workflow performs this comparison. The operator template
is illustrative only: a real hardware test needs fresh captures from the actual
device and an operator's factual observations. Even a complete operator record
is not automatically promoted to independent hardware approval.

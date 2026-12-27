"""Verify the optical study against the immutable 468-source composition."""
import json

from completion_tools import failure_followup_transition as prior, snapshots


DELTA = snapshots.CONCAVE_ARCHIVE + "/changes.json"
DELTA_SHA256 = "a4babb30b6d03abdba625e240f7af00f212d03dee63af26da919326237f98344"
PRIOR_SHA256 = "eb6c62253643992d3d95204226c3775871514c38a208ff046f0fca5fb436c58a"


def read_exact(root, name, expected):
    raw = snapshots.safe_file(root, name).read_bytes()
    if snapshots.sha256(raw) != expected:
        raise ValueError("Optical study archive changed: " + name)
    return raw


def delta(root):
    return json.loads(read_exact(root, DELTA, DELTA_SHA256))


def _check_optical(root, current):
    """Validate both generations, without extending the previous allowlist."""
    manifest = json.loads(read_exact(root, prior.FOLLOWUP_SCOPE, PRIOR_SHA256))
    previous = manifest["files_sha256"]
    changes = delta(root)
    expected = previous.copy()
    bindings = dict(manifest["original_inputs_sha256"])
    bindings.update({prior.FOLLOWUP_SCOPE: PRIOR_SHA256, DELTA: DELTA_SHA256})
    for name, row in changes["replaced"].items():
        if expected[name] != row["before"]:
            raise ValueError("Unexpected baseline for " + name)
        expected[name] = row["after"]
    for name, digest in changes["added"].items():
        if name in expected:
            raise ValueError("Source already in baseline: " + name)
        expected[name] = digest
    # This module contains the digest of the change list. Its own bytes are
    # covered by the successor freeze rather than a self-referential digest.
    module = "completion_tools/concave_transition.py"
    if module not in current or current != {**expected, module: current[module]}:
        raise ValueError("Optical study source inventory or bytes changed")
    for name in set(changes["replaced"]) | set(snapshots.CONCAVE_FILES):
        archive = snapshots.CONCAVE_ARCHIVE + "/files/" + name
        digest = previous.get(name) or changes["shared"][name]["before"]
        read_exact(root, archive, digest)
        bindings[archive] = digest
    for name, row in changes["shared"].items():
        read_exact(root, name, row["after"])
        bindings[name] = row["after"]
    return previous, bindings


OPTICAL_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-13-concave.json"
OPTICAL_SHA256 = "bc06989c3f6ba7df19df6cebe3ad79a24ce76a59cd124a29109fddd48c950502"
REVIEW_ARCHIVE = "data/completion_2026-12-10/snapshots/metadata-2026-12-27"
REVIEW_DELTA_SHA256 = "baa995a4d9442c87729d7c6fba46cf0af2e2e274a20aacf5b463610e1b692267"
METADATA_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-27-metadata.json"
METADATA_SHA256 = "4e3721f3bb8636c937e267b030bf143b9c2b1f668b8eee7d6645afe448485624"
SOURCE_ARCHIVE = "data/completion_2026-12-10/snapshots/sources-2026-12-27"
SOURCE_DELTA_SHA256 = "b6357485b6f4d5d759bcccd1e4e6d51646ee8690cfe808d9037736f1c73b7455"


def check(root, current):
    """Check the frozen optical tree first, then the metadata and source-check deltas."""
    optical = json.loads(read_exact(root, OPTICAL_SCOPE, OPTICAL_SHA256))
    expected = dict(optical["files_sha256"])
    previous, bindings = _check_optical(root, expected)
    if bindings != optical["original_inputs_sha256"]:
        raise ValueError("Optical study input bindings changed")
    metadata = json.loads(read_exact(root, METADATA_SCOPE, METADATA_SHA256))
    intermediate = dict(metadata["files_sha256"])
    bindings[OPTICAL_SCOPE] = OPTICAL_SHA256
    _apply_delta(root, expected, intermediate, bindings, REVIEW_ARCHIVE, REVIEW_DELTA_SHA256)
    if bindings != metadata["original_inputs_sha256"]:
        raise ValueError("Metadata review input bindings changed")
    bindings[METADATA_SCOPE] = METADATA_SHA256
    _apply_delta(root, intermediate, current, bindings, SOURCE_ARCHIVE, SOURCE_DELTA_SHA256)
    return previous, bindings


def _apply_delta(root, expected, current, bindings, archive, checksum):
    path = archive + "/changes.json"
    changes = json.loads(read_exact(root, path, checksum))
    bindings[path] = checksum
    # The successor composition pins the wrapper itself to avoid a digest cycle.
    module = "completion_tools/concave_transition.py"
    for name in [module, *changes["replaced"]]:
        saved = archive + "/files/" + name
        read_exact(root, saved, expected[name])
        bindings[saved] = expected[name]
    for name, row in changes["replaced"].items():
        if expected[name] != row["before"]:
            raise ValueError("Wrong composition predecessor: " + name)
        expected[name] = row["after"]
    for name, checksum in changes["added"].items():
        if name in expected:
            raise ValueError("Duplicate source: " + name)
        expected[name] = checksum
    if module not in current or current != {**expected, module: current[module]}:
        raise ValueError("Composed source inventory or bytes changed")
    for name, checksum in changes["inputs"].items():
        if name in bindings:
            raise ValueError("Existing evidence cannot be replaced: " + name)
        read_exact(root, name, checksum)
        bindings[name] = checksum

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


def check(root, current):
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

"""Verify the frozen PR19 files plus the sole subsequent diagnostic workflow."""
import hashlib
import json
from pathlib import Path

from completion_tools import scope

SCOPE_HASH = "eb6c62253643992d3d95204226c3775871514c38a208ff046f0fca5fb436c58a"
WORKFLOW = ".github/workflows/materialize-research-archive.yml"
WORKFLOW_HASH = "f2a638978579211d587ee99b5f28b859f0b49651b62109ad50888daa19b7b4d0"


def verify(root=scope.ROOT):
    raw = (Path(root)/scope.EXTENSION).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCOPE_HASH:
        raise ValueError("Unexpected PR19 inventory")
    manifest = json.loads(raw)
    expected = manifest["files_sha256"]
    if scope.source_files(root) != {**expected, WORKFLOW: WORKFLOW_HASH}:
        raise ValueError("Source additions or bytes differ from PR20")
    inputs = manifest["original_inputs_sha256"]
    for path, digest in inputs.items():
        if scope.file_sha(root, path) != digest:
            raise ValueError("Original input changed: " + path)
    return dict(verified_pr19_sources=len(expected), verified_pr19_inputs=len(inputs),
                explicit_addition=WORKFLOW, sha256=WORKFLOW_HASH, historical_inventory_changed=False)


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))

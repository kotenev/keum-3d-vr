"""Reconstruct pinned published trees without changing the current workspace.

Each inventory is verified against the original Git tree object, independently
of its JSON formatting and SHA-256 metadata. Shared files are copied from the
workspace; differing files are retained as explicit historical bytes. No Git
installation or network is needed for reconstruction or historical execution.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("data/completion_2026-12-10")
PINNED = {
    "main": {"commit": "1326d6b53d502896314cee0c8a1098d1976ac707",
             "tree": "82d74d4f27b6aa985def6f1cb572d2f50ec3d1b3"},
    "selector": {"commit": "5a5f6669fe5ba3d8bc3863e3b6b0cf1716715359",
                 "tree": "a8a466297a249f16a8ab294445ce05328e5c1175"},
}
INVENTORY_SHA256 = {
    "main": "d86db5c646fc0f5878fba7d702a85d692d61b940a501fdda780e9e00b58641a2",
    "selector": "409d2e1e2eec1cfac7289d8f9f5d885dfef49bd8da639c103abbc34c98219dd5",
}
# These files were originally shared with the live tree. The published
# inventories remain byte-exact after the explicitly scoped HTTP repairs;
# read their original bytes from the append-only PR18 archive instead.
LATER_RETAINED_FILES = {
    name: "data/research_followup_2026-12-11/baseline/source/" + name
    for name in (
        "bibliography_tools/pipeline.py",
        "bibliography_tools/test_pipeline.py",
        "concept_engine/audit_online_bibliography.py",
        "concept_engine/discover_bibliography.py",
        "concept_engine/reconcile_sources.py",
    )
}
CONCAVE_ARCHIVE = "data/completion_2026-12-10/snapshots/concave-2026-12-13"
# These paths used to be byte-identical to the live checkout. An inventory's
# own retained copy still takes precedence (notably selector's demos/index.html).
CONCAVE_FILES = {
    name: CONCAVE_ARCHIVE + "/files/" + name for name in (
        "concave_earth.js", "index.html", "src.js", "demos/index.html",
        "demos/concave-lab.mjs", "demos/concave-physics.mjs", "labs/concave/test_physics.py",
        "mkdocs/demos/concave-lab.html", "mkdocs/models/concave-astronomy.md",
        "mkdocs/models/concave-earth.md", "mkdocs/models/concave-laboratory.md",
    )
}


def require(condition, message):
    if not condition:
        raise ValueError("Pinned snapshot: " + message)


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def git_hash(kind, raw):
    return hashlib.sha1(kind.encode() + b" " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def safe_name(name):
    require(isinstance(name, str) and name and "\\" not in name and "\0" not in name,
            "invalid relative name")
    path = PurePosixPath(name)
    require(not path.is_absolute() and path.as_posix() == name and
            all(part not in {".", "..", ".git"} for part in path.parts), "unsafe relative name")
    return path


def safe_file(root, name):
    root = Path(root).resolve()
    relative = safe_name(name)
    path = root.joinpath(*relative.parts)
    require(all(not parent.is_symlink() for parent in (path, *path.parents) if parent != root.parent),
            "symlink is outside the regular-file snapshot contract")
    require(path.is_file() and path.resolve().is_relative_to(root), "missing regular file: " + name)
    return path


def tree_hash(entries):
    """Git's directory-first comparison uses the slash as part of the name."""
    tree = {}
    for row in entries:
        name, mode, blob = row["path"], row["mode"], row["blob"]
        parts = safe_name(name).parts
        require(mode in {"100644", "100755"}, "unsupported historical file mode")
        require(isinstance(blob, str) and len(blob) == 40 and all(c in "0123456789abcdef" for c in blob),
                "invalid blob identity")
        node = tree
        for part in parts[:-1]:
            require(part not in node or isinstance(node[part], dict), "file/directory collision")
            node = node.setdefault(part, {})
        require(parts[-1] not in node, "duplicate historical path")
        node[parts[-1]] = (mode, blob)

    def digest(node):
        body = bytearray()
        names = sorted(node, key=lambda n: (n + ("/" if isinstance(node[n], dict) else "")).encode())
        for name in names:
            value = node[name]
            mode, identity = ("40000", digest(value)) if isinstance(value, dict) else value
            body.extend(mode.encode() + b" " + name.encode() + b"\0" + bytes.fromhex(identity))
        return git_hash("tree", bytes(body))

    return digest(tree)


def inventory_path(scope):
    require(scope in PINNED, "unknown source checkpoint")
    return PACKAGE / "snapshots" / scope / "inventory.json"


def inventory(scope, root=ROOT):
    path = safe_file(root, inventory_path(scope).as_posix())
    require(sha256(path.read_bytes()) == INVENTORY_SHA256[scope], "published inventory bytes changed")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    require(manifest.get("schema") == "keum.pinned-git-tree.v1" and
            manifest.get("source") == PINNED[scope] and manifest.get("scope") == scope,
            "historical source identity changed")
    entries = manifest.get("files")
    require(isinstance(entries, list) and entries, "missing historical inventory")
    require([row["path"] for row in entries] == sorted(row["path"] for row in entries),
            "historical inventory is not uniquely sorted")
    require(tree_hash(entries) == PINNED[scope]["tree"], "inventory does not reproduce the pinned Git tree")
    for row in entries:
        require(set(row) == {"path", "mode", "blob", "sha256", "size", "retained"}, "unknown file metadata")
        require(type(row["size"]) is int and row["size"] >= 0 and type(row["retained"]) is bool,
                "invalid file size or retention flag")
        require(isinstance(row["sha256"], str) and len(row["sha256"]) == 64 and
                all(c in "0123456789abcdef" for c in row["sha256"]), "invalid SHA-256")
    return manifest


def original_bytes(scope, row, root=ROOT):
    name = row["path"]
    if row["retained"]:
        name = (PACKAGE / "snapshots" / scope / "files" / name).as_posix()
    elif name in LATER_RETAINED_FILES:
        name = LATER_RETAINED_FILES[name]
    elif name in CONCAVE_FILES:
        name = CONCAVE_FILES[name]
    raw = safe_file(root, name).read_bytes()
    require(len(raw) == row["size"] and sha256(raw) == row["sha256"] and
            git_hash("blob", raw) == row["blob"], "historical file bytes changed: " + row["path"])
    return raw


@contextmanager
def reconstruct(scope, root=ROOT):
    manifest = inventory(scope, root)
    with tempfile.TemporaryDirectory(prefix="keum-pinned-" + scope + "-") as temporary:
        target = Path(temporary)
        for row in manifest["files"]:
            raw = original_bytes(scope, row, root)
            path = target / row["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            path.chmod(0o755 if row["mode"] == "100755" else 0o644)
        # All files have separate inodes; tests may mutate fixtures safely.
        yield target, manifest


def run_historical(scope, commands, root=ROOT, output=None):
    """Execute explicitly enumerated original commands, preserving every exit."""
    require(commands and all(isinstance(c, list) and c for c in commands), "empty historical execution")
    rows = []
    with reconstruct(scope, root) as (snapshot, manifest):
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        env["PYTHONNOUSERSITE"] = "1"
        for command in commands:
            process = subprocess.run([sys.executable, *command], cwd=snapshot, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            row = {"command": ["python", *command], "returncode": process.returncode,
                   "log": process.stdout, "log_sha256": sha256(process.stdout.encode())}
            rows.append(row)
            print(process.stdout, end="", file=sys.stderr)
        report = {"schema": "keum.historical-source-execution.v1", "scope": scope,
                  "source": PINNED[scope], "file_count": len(manifest["files"]),
                  "status": "passed" if all(row["returncode"] == 0 for row in rows) else "failed",
                  "current_workspace_execution": False, "new_model_inference": False,
                  "independent_human_validation": False, "commands": rows}
    if output is not None:
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    return report


def create(scope, root=ROOT):
    """One-time preparation from the published commit; never replaces evidence."""
    root = Path(root).resolve()
    target = root / inventory_path(scope)
    require(not target.exists(), "refuse to overwrite a published snapshot inventory")
    commit = PINNED[scope]["commit"]
    found_tree = subprocess.check_output(["git", "rev-parse", commit + "^{tree}"], cwd=root, text=True).strip()
    require(found_tree == PINNED[scope]["tree"], "checkout object differs from declared source")
    listing = subprocess.check_output(["git", "ls-tree", "-rz", commit], cwd=root)
    entries = []
    process = subprocess.Popen(["git", "cat-file", "--batch"], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        for record in listing.split(b"\0"):
            if not record:
                continue
            spec, path = record.split(b"\t", 1)
            mode, kind, identity = spec.decode().split()
            name = path.decode()
            safe_name(name)
            require(kind == "blob" and mode in {"100644", "100755"}, "unsupported source entry")
            process.stdin.write(identity.encode() + b"\n")
            process.stdin.flush()
            header = process.stdout.readline().decode().split()
            require(len(header) == 3 and header[:2] == [identity, "blob"], "cat-file identity mismatch")
            raw = process.stdout.read(int(header[2]))
            require(process.stdout.read(1) == b"\n", "cat-file boundary mismatch")
            live = root / name
            # Retain all workflow/source files which may need composition, as
            # well as every other differing file. Shared bulk evidence is copied
            # only when reconstructing, never duplicated in the repository.
            retain = (name.startswith(".github/workflows/") or
                      not live.is_file() or live.is_symlink() or live.read_bytes() != raw)
            if retain:
                saved = root / PACKAGE / "snapshots" / scope / "files" / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                with saved.open("xb") as handle:
                    handle.write(raw)
            entries.append({"path": name, "mode": mode, "blob": identity,
                            "sha256": sha256(raw), "size": len(raw), "retained": retain})
    finally:
        process.stdin.close()
        process.wait()
    entries.sort(key=lambda row: row["path"])
    require(tree_hash(entries) == PINNED[scope]["tree"], "generated inventory tree mismatch")
    manifest = {"schema": "keum.pinned-git-tree.v1", "scope": scope, "source": PINNED[scope], "files": entries}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return {"scope": scope, "files": len(entries), "retained_files": sum(row["retained"] for row in entries),
            "source": PINNED[scope], "inventory_sha256": sha256(target.read_bytes())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=tuple(PINNED))
    parser.add_argument("--create", action="store_true")
    args = parser.parse_args(argv)
    result = create(args.scope) if args.create else inventory(args.scope)
    print(json.dumps({key: value for key, value in result.items() if key != "files"}, ensure_ascii=False))


if __name__ == "__main__":
    main()

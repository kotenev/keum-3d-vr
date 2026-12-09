"""Restore exact, already-reviewed Git objects from checked multipart transport.

This publisher creates only the named feature branch. It never writes main,
rewrites history, changes numerical data, or modifies a validation contract.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


REPOSITORY = "kotenev/keum-3d-vr"
BASE_COMMIT = "b7b77e10789cea19f4f576da17ea2cf267935ad1"
DESTINATION_BRANCH = "evidence/atmosphere-vertical-final-20261209"
TRANSPORT_REF = "refs/heads/ops/atmosphere-vertical-byte-transfer-20261209"
EXPECTED_COMMITS = (
    "90b9f5819502068efae41169f80706fbd4b52a4e",
)


def require(value, message):
    if not value:
        raise ValueError(message)


def git(*args, data=None, env=None):
    return subprocess.check_output(["git", *args], input=data, env=env).decode().strip()


def object_sha(kind, raw):
    return hashlib.sha1(f"{kind} {len(raw)}\0".encode() + raw).hexdigest()


def relative_path(path):
    require(isinstance(path, str) and path and not path.startswith("/")
            and not any(c in path for c in "\0\r\n\t\\")
            and all(part not in ("", ".", "..") and part.lower() != ".git"
                    for part in path.split("/")), "Unsafe relative path")
    return path


def remote_head(ref):
    process = subprocess.run(["git", "ls-remote", "--exit-code", "origin", ref],
                             check=False, capture_output=True, text=True)
    if process.returncode == 2:
        return None
    process.check_returncode()
    rows = process.stdout.strip().splitlines()
    require(len(rows) == 1, "Ambiguous remote destination")
    fields = rows[0].split()
    require(len(fields) == 2 and fields[1] == ref
            and re.fullmatch(r"[a-f0-9]{40}", fields[0]), "Invalid remote destination")
    return fields[0]


def write_receipt(root, receipt):
    output = root / "build/github-byte-transfer"
    require(output.resolve().is_relative_to(root), "Unsafe receipt directory")
    output.mkdir(parents=True, exist_ok=True)
    temporary = output / "receipt.json.tmp"
    require(not temporary.is_symlink(), "Unsafe receipt temporary file")
    temporary.write_text(json.dumps(receipt, indent=2) + "\n")
    temporary.replace(output / "receipt.json")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true",
                        help="Restore and verify objects locally; never contact a remote or update any ref.")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    require(Path(git("rev-parse", "--show-toplevel")).resolve() == root,
            "Run from the checkout root")
    manifest_path = root / "ci-transfer/manifest.json"
    require(manifest_path.resolve().is_relative_to(root / "ci-transfer"), "Unsafe manifest path")
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    repository = os.environ.get("GITHUB_REPOSITORY")
    require(repository == REPOSITORY or (args.verify_only and repository is None), "Wrong repository")
    if not args.verify_only:
        require(os.environ.get("GITHUB_REF") == TRANSPORT_REF, "Wrong transport branch")
    require(manifest["schema"] == "keum.exact-git-object-transport.v1", "Wrong schema")
    require(manifest["base_commit"] == BASE_COMMIT, "Wrong base")
    branch = manifest["destination_branch"]
    require(branch == DESTINATION_BRANCH, "Wrong publication branch")
    require(tuple(commit["commit_sha"] for commit in manifest["commits"]) == EXPECTED_COMMITS,
            "Wrong source commit sequence")
    require(git("rev-parse", manifest["base_commit"] + "^{tree}") == manifest["base_tree"], "Base tree differs")
    restored = []
    seen_parts = set()
    seen_restored = set()
    for item in manifest["multipart_blobs"]:
        relative_path(item["original_path"])
        require(item["git_blob_sha"] not in seen_restored, "Duplicate multipart blob")
        seen_restored.add(item["git_blob_sha"])
        require(item["parts"], "Missing multipart content")
        parts = []
        for part in item["parts"]:
            name = relative_path(part["path"])
            require(name.startswith("ci-transfer/parts/") and name not in seen_parts,
                    "Invalid or repeated part path")
            seen_parts.add(name)
            path = root / name
            require(path.resolve().is_relative_to(root / "ci-transfer/parts"), "Unsafe part path")
            raw = path.read_bytes()
            require(len(raw) == part["bytes"] and hashlib.sha256(raw).hexdigest() == part["sha256"], "Part changed")
            require(object_sha("blob", raw) == part["git_blob_sha"], "Part Git blob differs")
            parts.append(raw)
        raw = b"".join(parts)
        require(len(raw) == item["bytes"] and hashlib.sha256(raw).hexdigest() == item["sha256"], "Restored bytes differ")
        actual = git("hash-object", "-w", "--stdin", data=raw)
        require(actual == item["git_blob_sha"], "Restored Git blob differs")
        restored.append({"path": item["original_path"], "bytes": len(raw),
                         "sha256": item["sha256"], "git_blob_sha": actual})
    commits = []
    verified_blobs = set()
    parent = manifest["base_commit"]
    for commit in manifest["commits"]:
        with tempfile.TemporaryDirectory() as temp:
            environment = dict(os.environ, GIT_INDEX_FILE=str(Path(temp) / "index"))
            git("read-tree", manifest["base_commit"], env=environment)
            rows = []
            seen_paths = set()
            for entry in commit["entries"]:
                path, sha, mode = entry["path"], entry["sha"], entry["mode"]
                relative_path(path)
                require(path not in seen_paths and not path.startswith("ci-transfer/")
                        and path != "ci-transfer", "Duplicate or unsafe publication path")
                seen_paths.add(path)
                require(re.fullmatch(r"[a-f0-9]{40}", sha) and mode in ("100644", "100755")
                        and entry["type"] == "blob", "Invalid blob entry")
                if sha not in verified_blobs:
                    require(git("cat-file", "-t", sha) == "blob", "Missing publication blob")
                    raw_blob = subprocess.check_output(["git", "cat-file", "blob", sha])
                    require(object_sha("blob", raw_blob) == sha, "Publication blob bytes changed")
                    verified_blobs.add(sha)
                rows.append(f"{mode} {sha}\t{path}\n")
            git("update-index", "--index-info", data="".join(rows).encode(), env=environment)
            tree = git("write-tree", env=environment)
            require(tree == commit["tree_sha"], "Publication tree differs from the checked local tree")
        raw = base64.b64decode(commit["raw_commit_base64"], validate=True)
        header = raw.split(b"\n\n", 1)[0].decode()
        require(header.splitlines()[0] == "tree " + tree, "Commit points to a different tree")
        require([line for line in header.splitlines() if line.startswith("parent ")] == ["parent " + parent], "Commit parent differs")
        sha = git("hash-object", "-t", "commit", "-w", "--stdin", data=raw)
        require(sha == commit["commit_sha"], "Exact original commit identity was not restored")
        commits.append({"commit_sha": sha, "tree_sha": tree})
        parent = sha
    require(parent == EXPECTED_COMMITS[-1], "Wrong final checked head")
    receipt = {"status": "verified_only" if args.verify_only else "verified_before_publication",
               "repository": REPOSITORY,
               "branch": branch, "commits": commits, "multipart_restored": restored,
               "verified_publication_blob_count": len(verified_blobs),
               "remote_head_sha": None, "publication_attempted": False,
               "verify_only": args.verify_only, "main_updated": False,
               "numerical_calculations_executed": 0,
               "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest()}
    write_receipt(root, receipt)
    if not args.verify_only:
        ref = "refs/heads/" + branch
        existing = remote_head(ref)
        require(existing in (None, parent), "Destination already exists at an unexpected commit")
        if existing is None:
            receipt["publication_attempted"] = True
            write_receipt(root, receipt)
            # The empty expected value requires the destination still to be
            # absent, including if another writer creates it after ls-remote.
            git("push", "--porcelain", "--force-with-lease=" + ref + ":",
                "origin", parent + ":" + ref)
        remote = remote_head(ref)
        require(remote == parent, "Published branch did not retain the exact head")
        receipt.update(status="verified_and_published", remote_head_sha=remote,
                       already_published=existing == parent)
        write_receipt(root, receipt)
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()

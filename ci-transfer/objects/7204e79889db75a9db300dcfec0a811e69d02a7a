"""Verify all legacy gallery fields against the published, byte-pinned baseline.

This command is offline and performs no atmospheric calculations. Relative file
arguments are resolved from this repository's root, independently of the caller's
working directory. Reports are created exclusively and never overwritten.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE_REF = "ab597a231c5328d0b066acbc2384be1a51f0c34a"
BASELINE_TREE = "e7ea03fa32965d53587980b84f759785bf5c9610"
BASELINE_GALLERY_BLOB = "d82f5baf0d77abb8f8b7064a1c518942a88d9bb7"
BASELINE_GALLERY_SHA256 = "03115516824b6e63f87556e6b6f5f63b9684cfb9628184dadaa5d8efcdb94ffd"
GALLERY_PATH = "demos/atmosphere-gallery.json"
PUBLIC_BASELINE_URL = "https://github.com/kotenev/keum-3d-vr/commit/" + BASELINE_REF
EXCLUDED_KEYS = frozenset(("source_binding", "elapsed_wall_s", "wall_seconds"))


class VerificationError(ValueError):
    pass


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _resolve(path):
    path = Path(path)
    return path if path.is_absolute() else ROOT/path


def _git(*arguments):
    # Do not let a partial clone silently fetch a missing blob. No shell is
    # involved, and revision expressions are resolved before constructing a
    # show argument from a verified hexadecimal commit identity.
    environment = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "-C", str(ROOT), *arguments],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=False, env=environment)


def _object_id(expression):
    result = _git("rev-parse", "--verify", "--end-of-options", expression)
    value = result.stdout.decode("ascii", errors="replace").strip()
    if result.returncode or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise VerificationError(
            "The baseline Git object is unavailable locally: " + expression
            + ". A shallow or partial clone may omit it. Fetch the baseline explicitly "
              "or supply --baseline-gallery PATH. This verifier never fetches.")
    return value


def read_baseline(*, baseline_ref=BASELINE_REF, baseline_gallery=None):
    proof = {"public_baseline_commit": BASELINE_REF, "public_baseline_url": PUBLIC_BASELINE_URL,
             "expected_tree_sha1": BASELINE_TREE,
             "expected_gallery_blob_sha1": BASELINE_GALLERY_BLOB,
             "expected_gallery_sha256": BASELINE_GALLERY_SHA256}
    if baseline_gallery is not None:
        path = _resolve(baseline_gallery)
        raw = path.read_bytes()
        proof.update(method="saved_file_matching_pinned_public_baseline",
                     supplied_file=str(path), commit_object_checked=False)
    else:
        commit = _object_id(str(baseline_ref) + "^{commit}")
        tree = _object_id(commit + "^{tree}")
        blob = _object_id(commit + ":" + GALLERY_PATH)
        if tree != BASELINE_TREE or blob != BASELINE_GALLERY_BLOB:
            raise VerificationError("The selected Git ref does not have the published baseline tree and gallery blob")
        fetched = _git("show", "--no-ext-diff", "--no-textconv", commit + ":" + GALLERY_PATH)
        if fetched.returncode:
            raise VerificationError(
                "The baseline gallery blob is unavailable locally. Supply it explicitly "
                "with --baseline-gallery PATH; no automatic fetch was attempted.")
        raw = fetched.stdout
        proof.update(method="local_git_object", requested_ref=str(baseline_ref),
                     resolved_commit=commit, tree_sha1=tree, gallery_blob_sha1=blob,
                     commit_object_checked=True)
    if sha256(raw) != BASELINE_GALLERY_SHA256:
        raise VerificationError("Baseline gallery SHA-256 does not match the published baseline")
    # Check the Git object hash independently even when the bytes came from a
    # saved file and the commit itself is absent from a shallow checkout.
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    if blob != BASELINE_GALLERY_BLOB:
        raise VerificationError("Baseline gallery bytes do not match the published Git blob")
    proof.update(gallery_sha256=sha256(raw), gallery_blob_sha1=blob,
                 gallery_bytes=len(raw), matches_pinned_public_baseline=True)
    return raw, proof


def _json(raw, label):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise VerificationError(label + " contains a duplicate JSON key: " + key)
            result[key] = value
        return result

    def number(text):
        value = float(text)
        if not math.isfinite(value):
            raise VerificationError(label + " contains a nonfinite number")
        return value

    def constant(text):
        raise VerificationError(label + " contains a nonstandard JSON constant: " + text)

    result = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                        parse_float=number, parse_constant=constant)
    if not isinstance(result, dict) or result.get("schema") != "keum.atmosphere-gallery.v2":
        raise VerificationError(label + " must be an atmosphere-gallery.v2 object")
    return result


def compare_galleries(original, recomputed):
    counts = {"numerical_scalars": 0, "other_scalars": 0, "differences": 0}
    examples, exclusions = [], []

    def note(path, **details):
        counts["differences"] += 1
        if len(examples) < 100:
            examples.append({"path": path, **details})

    def preview(value):
        if isinstance(value, dict):
            return {"type": "object", "keys": sorted(value)[:20], "key_count": len(value)}
        if isinstance(value, list):
            return {"type": "array", "length": len(value)}
        return value if not isinstance(value, str) or len(value) <= 500 else value[:500] + "…"

    def encoded(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode()

    def visit(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b)):
                child = path + "/" + key.replace("~", "~0").replace("/", "~1")
                if key not in a or key not in b:
                    note(child, missing="original" if key not in a else "recomputed")
                elif key in EXCLUDED_KEYS:
                    row = {"path": child, "field": key,
                           "original_value_sha256": sha256(encoded(a[key])),
                           "recomputed_value_sha256": sha256(encoded(b[key]))}
                    if key == "source_binding":
                        row.update(original_declared_sha256=a[key].get("sha256") if isinstance(a[key], dict) else None,
                                   recomputed_declared_sha256=b[key].get("sha256") if isinstance(b[key], dict) else None)
                    else:
                        row.update(original_value=a[key], recomputed_value=b[key])
                    exclusions.append(row)
                else:
                    visit(a[key], b[key], child)
            return
        if isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                note(path, original_length=len(a), recomputed_length=len(b))
            for index, (left, right) in enumerate(zip(a, b)):
                visit(left, right, path + "/" + str(index))
            return
        numerical = (isinstance(a, (int, float)) and not isinstance(a, bool)
                     and isinstance(b, (int, float)) and not isinstance(b, bool))
        counts["numerical_scalars" if numerical else "other_scalars"] += 1
        if a != b or (not numerical and type(a) is not type(b)):
            note(path, original=preview(a), recomputed=preview(b))

    visit(original, recomputed, "")
    return {"compared_subtrees": [""], "comparison_scope": "Complete gallery JSON object",
            "counts": counts, "difference_examples": examples,
            "difference_example_limit": 100,
            "excluded_paths": [row["path"] for row in exclusions],
            "excluded_values": exclusions,
            "exact_scalar_values_equal": counts["differences"] == 0}


def verify(*, gallery=GALLERY_PATH, output, baseline_ref=BASELINE_REF, baseline_gallery=None):
    target = _resolve(output)
    if target.exists():
        raise FileExistsError("Choose a new report path; existing reports are never overwritten: " + str(target))
    original_raw, proof = read_baseline(baseline_ref=baseline_ref, baseline_gallery=baseline_gallery)
    gallery_path = _resolve(gallery)
    current_raw = gallery_path.read_bytes()
    compared = compare_galleries(_json(original_raw, "Baseline"), _json(current_raw, "Recomputed gallery"))
    report = {"schema": "keum.vertical-legacy-gallery-verification.v1",
              "status": "verified" if compared["exact_scalar_values_equal"] else "different",
              "baseline_source": proof,
              "original_gallery_sha256": sha256(original_raw),
              "recomputed_gallery_sha256": sha256(current_raw),
              "recomputed_gallery_file": str(gallery_path),
              "verifier_sha256": sha256(Path(__file__).read_bytes()),
              "excluded_field_names": sorted(EXCLUDED_KEYS),
              "runtime_compared": True, "source_unchanged_fields_compared": True,
              "numerical_calculations_executed": 0,
              "interpretation": "Equality of recomputed legacy fields on the preserved parameters; not observational accuracy or conservative-policy convergence.",
              **compared}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--baseline-ref", default=BASELINE_REF,
                        help="Local Git ref with the pinned public baseline tree; never fetched automatically")
    source.add_argument("--baseline-gallery", type=Path,
                        help="Saved baseline JSON, checked against the pinned public SHA-256 and Git blob")
    parser.add_argument("--gallery", type=Path, default=Path(GALLERY_PATH))
    parser.add_argument("--output", type=Path, required=True, help="New report path; exclusive creation")
    args = parser.parse_args(argv)
    try:
        report = verify(gallery=args.gallery, output=args.output,
                        baseline_ref=args.baseline_ref, baseline_gallery=args.baseline_gallery)
    except (OSError, ValueError) as error:
        parser.exit(2, "Verification failed: " + str(error) + "\n")
    print(json.dumps({"status": report["status"], "counts": report["counts"],
                      "baseline_commit": report["baseline_source"]["public_baseline_commit"]}))
    return 0 if report["exact_scalar_values_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

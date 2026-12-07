"""Bind registered claims to Lean proofs and run the actual kernel checks.

A successful source-only audit is explicitly not a proof run. Complete and
partial coverage concern the exact registered mathematical statements; no
catalogue status or empirical result is promoted here.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "formalization/coverage.json"
SCHEMA = "keum.formal.coverage.v1"
REPORT_SCHEMA = "keum.formal.verification.v1"
ALLOWED_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
FORBIDDEN = re.compile(r"\b(?:sorry|admit|axiom|unsafe|native_decide|implemented_by|extern)\b")
DECLARATION = re.compile(r"(?m)^\s*(?:theorem|lemma)\s+([A-Za-z_][A-Za-z0-9_']*)\b")
STATUSES = {"complete_registered_statement", "partial_registered_statement"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def read_json(path):
    def unique(pairs):
        output = {}
        for key, value in pairs:
            require(key not in output, f"Duplicate JSON key: {key}")
            output[key] = value
        return output
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


def bound(root, path, digest):
    require(isinstance(path, str) and path and "\\" not in path, "Invalid bound path")
    relative = Path(path)
    require(not relative.is_absolute() and ".." not in relative.parts, "Path traversal is forbidden")
    target = (root / relative).resolve()
    require(target.is_relative_to(root.resolve()) and target.is_file(), f"Missing or escaped file: {path}")
    raw = target.read_bytes()
    require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest), "Invalid SHA-256")
    require(sha(raw) == digest, f"Exact-byte mismatch: {path}")
    return raw


def strip_lean_comments_and_strings(source):
    """Preserve newlines while discarding nested comments and string contents."""
    out, i, depth = [], 0, 0
    while i < len(source):
        if depth:
            if source.startswith("/-", i):
                depth += 1
                out.extend("  ")
                i += 2
            elif source.startswith("-/", i):
                depth -= 1
                out.extend("  ")
                i += 2
            else:
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
        elif source.startswith("/-", i):
            depth = 1
            out.extend("  ")
            i += 2
        elif source.startswith("--", i):
            stop = source.find("\n", i)
            if stop == -1:
                out.append(" " * (len(source) - i))
                i = len(source)
            else:
                out.append(" " * (stop - i))
                i = stop
        elif source[i] == '"':
            out.append(" ")
            i += 1
            closed = False
            while i < len(source):
                if source[i] == "\\":
                    out.extend("  ")
                    i += 2
                elif source[i] == '"':
                    out.append(" ")
                    i += 1
                    closed = True
                    break
                else:
                    out.append("\n" if source[i] == "\n" else " ")
                    i += 1
            require(closed, "Unclosed Lean string")
        else:
            out.append(source[i])
            i += 1
    require(depth == 0, "Unclosed Lean block comment")
    return "".join(out)


def validate_manifest(root=ROOT, manifest=None):
    root = Path(root)
    m = read_json(root / MANIFEST) if manifest is None else manifest
    require(m.get("schema") == SCHEMA, "Unsupported formal coverage schema")
    require(m.get("canonical_records_changed") is False, "Formal proofs cannot mutate canonical scientific status")
    require(m.get("empirical_validation") is False, "Formal proofs cannot claim empirical validation")
    require(m.get("mapping_review_method") == "AI_assisted_statement_to_theorem_review",
            "Mapping provenance must stay explicit")
    require(set(m.get("allowed_foundational_axioms", [])) == ALLOWED_AXIOMS, "Axiom allowlist changed")
    required_paths = {"formalization/lean-toolchain", "formalization/lakefile.toml", "formalization/lake-manifest.json",
                      "formalization/KEUM.lean"}
    bindings = m.get("files_sha256")
    require(isinstance(bindings, dict) and required_paths <= bindings.keys(), "Missing build/input bindings")
    raw_files = {path: bound(root, path, digest) for path, digest in bindings.items()}
    require(raw_files["formalization/lean-toolchain"].decode().strip() == m.get("toolchain"), "Toolchain mismatch")
    require(m.get("toolchain") == "leanprover/lean4:v4.28.0", "Unexpected Lean toolchain")
    lake_manifest = json.loads(raw_files["formalization/lake-manifest.json"])
    dependency = next((p for p in lake_manifest["packages"] if p["name"] == "mathlib"), None)
    require(dependency is not None and dependency.get("rev") == m.get("mathlib_commit"), "Mathlib revision mismatch")
    require(dependency.get("url") == "https://github.com/leanprover-community/mathlib4.git", "Unexpected Mathlib origin")
    lean_paths = {"formalization/KEUM.lean"} | {
        p.relative_to(root).as_posix() for p in (root / "formalization/KEUM").rglob("*.lean")}
    require(lean_paths <= bindings.keys(), "Unbound Lean source file")
    declarations = {}
    for path in sorted(lean_paths):
        clean = strip_lean_comments_and_strings(raw_files[path].decode("utf-8"))
        require(FORBIDDEN.search(clean) is None, f"Forbidden proof escape in {path}")
        for name in DECLARATION.findall(clean):
            qualified = "KEUM." + name
            require(qualified not in declarations, f"Duplicate theorem declaration: {qualified}")
            declarations[qualified] = path
    declared = m.get("declarations")
    require(isinstance(declared, dict) and declared == declarations, "Theorem inventory mismatch")
    require(declarations, "No theorem declarations")
    research = read_json(root / "data/research_registry_2026-12-03.json")
    registered = {}
    for binding in research["evidence_files"]:
        raw = bound(root, binding["path"], binding["sha256"])
        for row in json.loads(raw).get("hypotheses", []):
            if row.get("kind") in {"mathematical_theorem", "mathematical_counterexample"}:
                registered[row["id"]] = row
    claims = m.get("claims")
    require(isinstance(claims, list) and len(claims) == len(registered), "Registered claim coverage is incomplete")
    require(len({c.get("id") for c in claims}) == len(claims), "Duplicate claim mapping")
    require({c.get("id") for c in claims} == registered.keys(), "Unknown or missing mathematical claim")
    mapped = set()
    for claim in claims:
        original = registered[claim["id"]]
        require(claim.get("registered_statement_sha256") == sha(canonical(original)),
                f"Registered statement drift: {claim['id']}")
        require(claim.get("registered_statement") == original["statement"], "Registered statement text changed")
        require(claim.get("coverage") in STATUSES, "Unknown claim coverage status")
        require(isinstance(claim.get("proved_scope"), str) and claim["proved_scope"].strip(), "Missing proved scope")
        theorems = claim.get("theorems")
        require(isinstance(theorems, list) and theorems and len(set(theorems)) == len(theorems), "Invalid theorem mapping")
        require(set(theorems) <= declarations.keys(), "Mapping names an undeclared theorem")
        mapped.update(theorems)
        obligations = claim.get("remaining_obligations")
        require(isinstance(obligations, list) and all(isinstance(t, str) and t.strip() for t in obligations),
                "Invalid remaining obligations")
        require(bool(obligations) == (claim["coverage"] == "partial_registered_statement"),
                "Coverage status contradicts remaining obligations")
    require(mapped == declarations.keys(), "Unmapped theorem declarations")
    # The only empirical constants in the proof project are these two captured
    # codebook rows; their exact bytes must agree with the historical source.
    tables = read_json(root / "data/research_genetic_code_tables_2026-12-03.json")
    source = raw_files["formalization/KEUM/Algebra.lean"].decode()
    for identifier, table_id in (("standardAAs", "1"), ("mitochondrialAAs", "2")):
        match = re.search(r'def ' + identifier + r' : String := "([^"]+)"', source)
        require(match is not None and match[1] == tables["tables"][table_id]["AAs"], "Codebook source mismatch")
    return {"status": "source_bindings_validated", "kernel_checked": False,
            "schema": REPORT_SCHEMA, "theorem_count": len(declarations),
            "coverage_counts": dict(Counter(c["coverage"] for c in claims)),
            "registered_claim_count": len(claims), "canonical_records_changed": False,
            "empirical_validation": False, "mapping_review_method": m["mapping_review_method"],
            "coverage_manifest_sha256": sha(canonical(m)), "files_sha256": bindings,
            "toolchain": m["toolchain"], "mathlib_commit": m["mathlib_commit"]}


def parse_axioms(raw, expected):
    results = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError("Lean audit output is not JSON") from exc
        require(msg.get("severity") not in {"error", "warning"}, "Lean reported a warning or error")
        match = re.fullmatch(r"'([^']+)' depends on axioms: \[(.*?)\]", msg.get("data", ""), re.S)
        if not match:
            continue
        name = match[1]
        require(name in expected and name not in results, "Unknown or duplicate axiom audit declaration")
        axioms = {s.strip() for s in match[2].split(",") if s.strip()}
        require(axioms <= ALLOWED_AXIOMS, f"Unapproved transitive axiom in {name}: {sorted(axioms - ALLOWED_AXIOMS)}")
        results[name] = sorted(axioms)
    require(results.keys() == set(expected), "Incomplete transitive axiom audit")
    return results


def run_kernel(root=ROOT, lake="lake", output=None):
    root = Path(root).resolve()
    m = read_json(root / MANIFEST)
    report = validate_manifest(root, m)
    executable = shutil.which(lake)
    require(executable is not None, "Lake is not installed; source validation is not a kernel check")
    project = root / "formalization"
    started = datetime.now(timezone.utc).isoformat()
    commands = []
    def run(args):
        result = subprocess.run([executable, *args], cwd=project, text=True, capture_output=True, timeout=1200)
        commands.append({"arguments": ["lake", *args], "returncode": result.returncode,
                         "stdout_sha256": sha(result.stdout.encode()), "stderr_sha256": sha(result.stderr.encode())})
        require(result.returncode == 0, f"Lean command failed: {' '.join(args)}\n{result.stdout}\n{result.stderr}")
        return result.stdout
    version = run(["env", "lean", "--version"]).strip()
    require("version 4.28.0," in version and "7e01a1bf5c70fc6167d49c345d3bf80596e9a79b" in version,
            "Observed Lean version/commit differs from the pinned release")
    build = run(["build"])
    require(not re.search(r"\bwarning:|declaration uses 'sorry'", build), "Lean build emitted proof warnings")
    with tempfile.TemporaryDirectory(prefix="keum-axioms-") as temp:
        audit = Path(temp) / "Audit.lean"
        audit.write_text("import KEUM\n" + "\n".join("#print axioms " + d for d in sorted(m["declarations"])) + "\n")
        audited = run(["env", "lean", "--json", str(audit)])
    axioms = parse_axioms(audited, m["declarations"])
    # Recheck source bindings after compilation: a concurrent source mutation
    # cannot be represented by the pre-run hashes in a successful report.
    validate_manifest(root, m)
    report.update({"status": "kernel_checked", "kernel_checked": True,
                   "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
                   "observed_lean_version": version, "transitive_axioms": axioms,
                   "commands": commands,
                   "scope": "Lean kernel proofs of listed declarations; claim mapping is AI-assisted; partial obligations remain explicit; no physical or empirical validation."})
    if output is not None:
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        output.with_suffix(".build.log").write_text(build)
        output.with_suffix(".axioms.jsonl").write_text(audited)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-only", action="store_true", help="Validate bindings without claiming a kernel run")
    parser.add_argument("--lake", default="lake")
    parser.add_argument("--output", type=Path, default=ROOT / "build/formal-proofs/report.json")
    args = parser.parse_args(argv)
    try:
        if args.source_only:
            report = validate_manifest()
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        else:
            report = run_kernel(lake=args.lake, output=args.output)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        blocked = {"schema": REPORT_SCHEMA, "status": "blocked", "kernel_checked": False,
                   "error": str(exc)}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(blocked, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(blocked, ensure_ascii=False))
        return 2
    print(json.dumps({k: report[k] for k in ("schema", "status", "kernel_checked", "theorem_count",
        "registered_claim_count", "coverage_counts", "canonical_records_changed", "empirical_validation")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Package the complete retained 12-point study without running a solver.

The ZIP contains the exact frozen sources, split new results, six old inputs,
digest-bound presentation and successful verification records.  It deliberately
does not contain the rest of the repository or its earlier unrelated studies.
Only the standard library is used; packaging is not a new scientific audit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_RELATIVE = "data/atmosphere_time_height_2026-12-09"
PREVIOUS_RELATIVE = "data/atmosphere_vertical_followup_2026-12-09"
ARCHIVE_NAME = "KEUM_time_height_12_points.zip"
MANIFEST_MEMBER = "PACKAGE_MANIFEST.json"
README_MEMBER = "README_REPRODUCE.md"
RECEIPT_NAME = "package-manifest.json"
SCHEMA = "keum.time-height-package.v1"
RECEIPT_SCHEMA = "keum.time-height-package-receipt.v1"
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
EXTRA_SOURCES = (
    "research_tools/independent_time_height_audit.py",
    "research_tools/document_time_height.py",
    "research_tools/package_time_height.py",
    "research_tools/requirements-presentation.txt",
    "research_tools/__init__.py", "labs/__init__.py", "labs/concave/__init__.py",
)
EXPECTED_POINTS = {f"r{r}_dt{dt}" for r in (1, 2) for dt in ("5", "2p5")} | {
    f"r{r}_dt{dt}" for r in (4, 8) for dt in ("20", "10", "5", "2p5")}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def safe_relative(value):
    require(isinstance(value, str) and value, "Missing package member path")
    path = PurePosixPath(value)
    require(path.as_posix() == value and not path.is_absolute()
            and ".." not in path.parts and "\\" not in value and ":" not in value,
            "Unsafe package member path: " + value)
    return path


def safe_file(root, relative):
    path = Path(root).absolute().joinpath(*safe_relative(relative).parts)
    require(not any(p.is_symlink() for p in (path, *path.parents)), "Package symlink rejected: " + relative)
    require(path.is_file() and path.resolve().is_relative_to(Path(root).resolve()),
            "Missing or escaping package input: " + relative)
    return path


def file_metadata(path):
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while raw := stream.read(1024 * 1024):
            digest.update(raw)
            size += len(raw)
    return {"bytes": size, "sha256": digest.hexdigest()}


def read_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("Nonfinite JSON constant: " + value)

    return json.loads(path.read_bytes(), object_pairs_hook=pairs, parse_constant=reject_constant)


def digest_identity(value, key, label):
    require(isinstance(value.get(key), str) and SHA256.fullmatch(value[key])
            and value[key] == canonical({k: v for k, v in value.items() if k != key}),
            label + " digest differs")


def check_verification(value, plan, report, *, independent=False):
    expected_schema = "keum.independent-time-height-audit.v1" if independent else "keum.atmosphere-time-height.v1"
    require(value.get("schema") == expected_schema and value.get("status") == "verified"
            and value.get("verification_passed") is True
            and value.get("plan_sha256") == plan["plan_sha256"]
            and value.get("report_sha256") == report["report_sha256"]
            and value.get("new_solver_calls") == 0 and value.get("archived_code_executed") is False
            and value.get("verified_new_results") == value.get("verified_reused_results") == 6,
            "Completed verification of this exact report is required")
    if independent:
        digest_identity(value, "verification_sha256", "Independent audit")
        require(value.get("verified_raw_metrics") == 60 and value.get("verified_parameter_sequences") == 20,
                "Independent audit does not cover all raw metrics and sequences")


def readme(campaign):
    return f"""# KEUM: complete 12-point time and height study

This package preserves the six new results and six earlier inputs used in the
retained study, their original receipts, frozen numerical and analysis sources,
the Russian report, figures, tables and verification records. New results remain
in their original ordered gzip parts. No result bytes are reconstructed or
replaced by the package builder. Packaging performed zero solver calls.

The package verifies retained evidence and reported arithmetic. Successful file
or arithmetic checks do not establish atmospheric convergence, observational
validation or a rigorous error bound. See the included report for all negative
scientific outcomes and limitations. Recovery notes are retained in the campaign.

## Independent offline audit using only Python's standard library

Extract the entire ZIP into a new directory, then run these commands from its
root. Python 3.12 is the declared execution family. The `-I -S` flags disable
user/site packages and environment-based module paths. No NumPy, SciPy, pip,
network request or atmospheric solver is needed by this independent auditor.

```bash
python -I -S research_tools/independent_time_height_audit.py \\
  --directory {campaign} \\
  --output build/offline-audit.json
```

The output is created exclusively. For another audit choose a fresh output name.
The audit checks all 12 results, 60 raw metrics and 20 parameter sequences and
verifies source, plan, receipt, part and complete result hashes. It never imports
or executes the archived numerical implementations.

## Full retained-result verifier

The full verifier requires NumPy and SciPy from
`labs/concave/advanced/requirements.txt` already installed. An environment can be
prepared with the following command while installation sources are available:

```bash
python -m pip install -r labs/concave/advanced/requirements.txt
```

Then verify offline with the physical solver explicitly blocked:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python - <<'PY'
import json
from pathlib import Path
from unittest.mock import patch
from research_tools.atmosphere_time_height import verify
with patch('labs.concave.advanced.coupled.run_experiment',
           side_effect=AssertionError('A retained-result check must not run a solver')):
    result = verify(Path('{campaign}'))
print(json.dumps(result, indent=2))
PY
```

The optional presentation dependency is declared in
`research_tools/requirements-presentation.txt`. It is not needed for either audit.
The existing figures and report are included without requiring regeneration.

## Integrity and scope

`{MANIFEST_MEMBER}` gives the SHA-256, byte count and role of every other ZIP
member, including this README. It excludes itself to avoid a circular digest.
The separately delivered `{RECEIPT_NAME}` binds the complete ZIP and the internal
manifest. All retained source/data members have their original bytes; ZIP entry
order, timestamps and permissions are normalized. The source-binding inventory
also preserves the bundled reference-data licenses and notices. No new license
terms are assigned by this package.

The package is sufficient for the two verification commands above. Preparing a
new physical campaign or rechecking unrelated historical studies requires their
separate original inputs in the full repository. Those operations are outside
this package and are not necessary to verify the retained 12 points.
""".encode()


def collect(directory, *, repository_root=ROOT, verification=None, audit=None):
    """Resolve and hash the exact dependency closure; never modify its inputs."""
    root, directory = Path(repository_root).absolute(), Path(directory).absolute()
    require(directory.is_relative_to(root), "Campaign must be inside the repository root")
    campaign = directory.relative_to(root).as_posix()
    safe_relative(campaign)
    sources, inventory = {}, {}

    def add(relative, role, expected=None):
        require(relative not in (MANIFEST_MEMBER, README_MEMBER), "Reserved package member path")
        path = safe_file(root, relative)
        metadata = file_metadata(path)
        if expected is not None:
            require(isinstance(expected, str) and SHA256.fullmatch(expected)
                    and metadata["sha256"] == expected, "Input digest differs: " + relative)
        if relative in inventory:
            require({k: inventory[relative][k] for k in ("bytes", "sha256")} == metadata,
                    "Input changed during package selection: " + relative)
        else:
            sources[relative] = path
            inventory[relative] = {**metadata, "role": role}
        return path

    def campaign_json(relative):
        return read_json(safe_file(directory, relative))

    plan, report = campaign_json("plan.json"), campaign_json("report.json")
    digest_identity(plan, "plan_sha256", "Plan")
    digest_identity(report, "report_sha256", "Report")
    require(plan.get("schema") == report.get("schema") == "keum.atmosphere-time-height.v1"
            and report.get("status") == "completed" and report.get("plan_sha256") == plan["plan_sha256"]
            and report.get("synthetic_fixture") is not True,
            "A completed retained campaign report is required")
    require(set(plan.get("tasks", {})) == EXPECTED_POINTS
            and len(plan.get("new_tasks", [])) == len(set(plan.get("new_tasks", []))) == 6
            and len(plan.get("reused_inputs", {})) == 6
            and set(plan["new_tasks"]).isdisjoint(plan["reused_inputs"])
            and set(plan["new_tasks"]) | set(plan["reused_inputs"]) == EXPECTED_POINTS
            and (report.get("new_coupled_runs"), report.get("reused_coupled_runs"),
                 report.get("total_parameter_points")) == (6, 6, 12), "Incomplete 12-point campaign inventory")
    verification = Path(verification).absolute() if verification else directory / "verification.json"
    audit = Path(audit).absolute() if audit else directory / "validation/independent-audit.json"
    for path in (verification, audit):
        require(path.is_relative_to(directory), "Verification records must be retained inside the campaign")
        safe_file(directory, path.relative_to(directory).as_posix())
    checked, independent = read_json(verification), read_json(audit)
    check_verification(checked, plan, report)
    check_verification(independent, plan, report, independent=True)

    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        require(not path.is_symlink(), "Campaign symlink rejected: " + relative.as_posix())
        require(not any(part in {"build", "dist", "__pycache__"} for part in relative.parts)
                and path.suffix not in {".pyc", ".pyo"}, "Build output in retained campaign: " + relative.as_posix())
        if path.is_file():
            require("locks" not in relative.parts and path.suffix not in {".lock", ".lck"},
                    "Active campaign lock: " + relative.as_posix())
            add(path.relative_to(root).as_posix(), "retained-campaign")
        else:
            require(path.is_dir(), "Non-regular campaign input: " + relative.as_posix())

    previous_name = plan.get("previous_evidence_relative_path")
    require(previous_name == PREVIOUS_RELATIVE, "Unexpected previous evidence path")
    previous = root / previous_name
    expected_old = {"plan.json", "report.json"}
    for provenance in plan["reused_inputs"].values():
        expected_old.update((provenance["receipt"], provenance["result"]))
    require(len(expected_old) == 14 and set(plan.get("previous_input_sha256", {})) == expected_old,
            "Previous input inventory must contain exactly the six reused results and their provenance")
    for relative, digest in plan["previous_input_sha256"].items():
        add(previous_name + "/" + safe_relative(relative).as_posix(), "reused-input", digest)

    binding = plan["source_binding"]
    require(binding["sha256"] == canonical(binding["files_sha256"])
            and report.get("source_binding_sha256") == binding["sha256"], "Physics binding digest differs")
    for relative, digest in binding["files_sha256"].items():
        add(relative, "frozen-physics", digest)
    for relative, digest in plan["analysis_sources"].items():
        add(relative, "frozen-analysis", digest)
        add(campaign + "/executed-analysis-sources/" + relative, "archived-analysis", digest)
    for relative in EXTRA_SOURCES:
        add(relative, "verification-and-presentation")
    if (root / "LICENSE").exists() or (root / "LICENSE").is_symlink():
        add("LICENSE", "existing-license")

    # Bind recorded audit success to the actual bytes being packaged now.
    namespaces = {"campaign": directory, "previous": previous, "implementation": root,
                  "executed-analysis": directory / "executed-analysis-sources"}
    require(isinstance(independent.get("input_files_sha256"), dict) and independent["input_files_sha256"],
            "Independent audit input manifest is missing")
    for label, digest in independent["input_files_sha256"].items():
        namespace, separator, relative = label.partition("/")
        require(separator and namespace in namespaces, "Unknown independent audit input namespace")
        path = safe_file(namespaces[namespace], relative)
        add(path.relative_to(root).as_posix(), "independently-audited-input", digest)

    expected_parts = set()
    require({p.name for p in (directory / "receipts").iterdir()} == {n + ".json" for n in plan["new_tasks"]},
            "New receipt inventory is incomplete or contains unrelated points")
    for name in plan["new_tasks"]:
        receipt = campaign_json("receipts/" + name + ".json")
        require(receipt.get("task") == name and receipt.get("status") == "completed"
                and receipt.get("origin") == "new_execution" and receipt.get("plan_sha256") == plan["plan_sha256"]
                and receipt.get("source_binding_sha256") == binding["sha256"], "Incomplete new point: " + name)
        parts = receipt.get("parts")
        require(isinstance(parts, list) and parts, "Missing result parts: " + name)
        digest, total = hashlib.sha256(), 0
        for index, part in enumerate(parts, 1):
            relative = f"results/{name}.json.gz.part{index:03d}"
            require(part.get("path") == relative, "Result parts are missing, reordered or renamed: " + name)
            require(campaign + "/" + relative in inventory, "Missing result part: " + relative)
            metadata = inventory[campaign + "/" + relative]
            require(type(part.get("bytes")) is int and metadata["bytes"] == part["bytes"]
                    and metadata["sha256"] == part.get("sha256")
                    and 0 < part["bytes"] <= plan["result_part_bytes"]
                    and (index == len(parts) or part["bytes"] == plan["result_part_bytes"]),
                    "Result part hash or size differs: " + relative)
            with safe_file(directory, relative).open("rb") as stream:
                while raw := stream.read(1024 * 1024):
                    digest.update(raw)
                    total += len(raw)
            expected_parts.add(relative)
        require(total == receipt.get("compressed_bytes") and digest.hexdigest() == receipt.get("compressed_sha256"),
                "Complete compressed result digest differs: " + name)
    actual_parts = {p.relative_to(directory).as_posix() for p in (directory / "results").iterdir()}
    require(actual_parts == expected_parts, "Unlisted or missing result parts")

    document = campaign_json("figures/document-receipt.json")
    require(document.get("schema") == "keum.atmosphere-time-height-documentation.v1"
            and document.get("report_sha256") == report["report_sha256"]
            and document.get("plan_sha256") == plan["plan_sha256"]
            and document.get("input_report_path") == campaign + "/report.json"
            and document.get("input_report_bytes_sha256") == inventory[campaign + "/report.json"]["sha256"]
            and document.get("generator_sha256") == inventory["research_tools/document_time_height.py"]["sha256"]
            and document.get("new_solver_calls") == 0 and document.get("scientific_analysis_recomputed") is False
            and document.get("synthetic_fixture") is not True, "Documentation receipt differs from retained report or generator")
    outputs = document.get("output_sha256")
    require(isinstance(outputs, dict) and outputs and any(name.endswith(".md") for name in outputs),
            "Documentation receipt must include the generated report")
    for relative, digest in outputs.items():
        add(relative, "digest-bound-presentation", digest)

    generated = {README_MEMBER: readme(campaign)}
    inventory[README_MEMBER] = {"bytes": len(generated[README_MEMBER]), "sha256": sha(generated[README_MEMBER]),
                                "role": "generated-reproduction-instructions"}
    manifest = {"schema": SCHEMA, "campaign_relative_path": campaign,
                "plan_sha256": plan["plan_sha256"], "report_sha256": report["report_sha256"],
                "independent_verification_sha256": independent["verification_sha256"],
                "source_binding_sha256": binding["sha256"], "parameter_points": 12,
                "new_result_count": 6, "reused_result_count": 6, "new_solver_calls": 0,
                "manifest_self_hash_excluded": True, "files": dict(sorted(inventory.items())),
                "scope": "Exact retained evidence and its verification dependencies; no new scientific acceptance claim."}
    generated[MANIFEST_MEMBER] = encoded(manifest)
    return sources, generated, manifest


def package(directory, output=None, *, repository_root=ROOT, verification=None, audit=None):
    root, directory = Path(repository_root).absolute(), Path(directory).absolute()
    output = Path(output).absolute() if output is not None else root / "build/time-height-delivery"
    require(not output.is_relative_to(directory), "Package output must be outside the retained campaign")
    require(not output.is_relative_to(root) or output.is_relative_to(root / "build"),
            "In-repository package output must be under build/")
    require(not any(p.is_symlink() for p in (output, *output.parents)), "Package output symlink rejected")
    archive_path, receipt_path = output / ARCHIVE_NAME, output / RECEIPT_NAME
    require(not archive_path.exists() and not receipt_path.exists(), "Package output already exists; choose a fresh output directory")
    sources, generated, manifest = collect(directory, repository_root=root, verification=verification, audit=audit)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".time-height-package-", dir=output) as staging:
        staging_zip = Path(staging) / ARCHIVE_NAME
        with zipfile.ZipFile(staging_zip, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name in sorted(set(sources) | set(generated)):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system, info.external_attr = 3, 0o100644 << 16
                info.compress_type = zipfile.ZIP_STORED if ".gz" in name or name.endswith((".zip", ".png")) else zipfile.ZIP_DEFLATED
                if name in generated:
                    archive.writestr(info, generated[name], compress_type=info.compress_type, compresslevel=9)
                else:
                    expected = manifest["files"][name]
                    path = safe_file(root, name)
                    digest, total = hashlib.sha256(), 0
                    with path.open("rb") as source, archive.open(info, "w") as target:
                        while raw := source.read(1024 * 1024):
                            target.write(raw)
                            digest.update(raw)
                            total += len(raw)
                    require(total == expected["bytes"] and digest.hexdigest() == expected["sha256"],
                            "Input changed while writing package: " + name)
        with zipfile.ZipFile(staging_zip) as archive:
            require(set(archive.namelist()) == set(manifest["files"]) | {MANIFEST_MEMBER}
                    and len(archive.namelist()) == len(set(archive.namelist())) and archive.testzip() is None,
                    "Complete ZIP inventory or CRC check failed")
            require(archive.read(MANIFEST_MEMBER) == generated[MANIFEST_MEMBER], "Internal manifest bytes differ")
            for name, metadata in manifest["files"].items():
                digest, total = hashlib.sha256(), 0
                with archive.open(name) as stream:
                    while raw := stream.read(1024 * 1024):
                        digest.update(raw)
                        total += len(raw)
                require(total == metadata["bytes"] and digest.hexdigest() == metadata["sha256"],
                        "Archived member differs: " + name)
        receipt = {"schema": RECEIPT_SCHEMA, "archive": {"path": ARCHIVE_NAME, **file_metadata(staging_zip)},
                   "manifest_member": MANIFEST_MEMBER, "manifest_sha256": sha(generated[MANIFEST_MEMBER]),
                   "file_count": len(manifest["files"]), "plan_sha256": manifest["plan_sha256"],
                   "report_sha256": manifest["report_sha256"], "parameter_points": 12,
                   "new_solver_calls": 0, "all_member_bytes_verified": True,
                   "retained_inputs_modified": False, "deterministic_zip_metadata": True}
        staging_receipt = Path(staging) / RECEIPT_NAME
        staging_receipt.write_bytes(encoded(receipt))
        # Hard-link publication is exclusive and atomic for each already checked file.
        # An interrupted publication cannot replace a previous successful delivery.
        os.link(staging_zip, archive_path)
        os.link(staging_receipt, receipt_path)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / CAMPAIGN_RELATIVE)
    parser.add_argument("--output", type=Path, default=ROOT / "build/time-height-delivery")
    parser.add_argument("--verification", type=Path, help="Retained full verification JSON inside the campaign")
    parser.add_argument("--audit", type=Path, help="Retained independent audit JSON inside the campaign")
    args = parser.parse_args(argv)
    print(json.dumps(package(args.directory, args.output, verification=args.verification, audit=args.audit), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

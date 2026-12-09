"""Explicit read-only reanalysis of an archived vertical-followup execution.

Archived Python files are checked as bytes, never imported or executed. A
different current receipt reader is allowed, but the executed physics and
convergence algorithms must still match. No execution/resume fallback exists.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re

from . import atmosphere_vertical_followup as base
from . import atmosphere_convergence as convergence
from . import atmosphere_spectral_diagnostics as spectral

SCHEMA = "keum.atmosphere-vertical-followup-verification.v1"
ARCHIVED_SOURCES = (
    "research_tools/atmosphere_vertical_followup.py",
    "research_tools/atmosphere_convergence.py",
    "research_tools/atmosphere_spectral_diagnostics.py",
)
HISTORICAL_INPUTS = ("parameters.json", "plan.json", "convergence.json",
                     "archive-manifest.json", "archive-parts.json")
LEVELS = (1, 2, 4, 8)
PARITY_EXCLUSIONS = ["/source_binding", "/diagnostics/elapsed_wall_s"]
LIMITATIONS = [
    "The original four-level failure remains a separate historical result.",
    "Temperature and pressure are still prescribed at layer centers; conservative number-density projection does not close thermodynamics.",
    "Spectral and angular discretization are fixed for this height experiment; the control runs do not establish full multidimensional convergence.",
    "These short initial-value experiments do not establish climatological equilibrium or observational accuracy.",
]
_SHA = re.compile(r"[a-f0-9]{64}\Z")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_file(root, name):
    """Reject noncanonical relative paths, symlinks, and root escapes."""
    root = Path(root).absolute()
    relative = PurePosixPath(name)
    require(isinstance(name, str) and name and relative.as_posix() == name
            and not relative.is_absolute() and ".." not in relative.parts
            and "\\" not in name, "Unsafe evidence path: " + str(name))
    require(root.is_dir() and not any(p.is_symlink() for p in (root, *root.parents)),
            "Evidence root is missing or uses a symlink")
    candidate = root
    for part in relative.parts:
        candidate = candidate / part
        require(not candidate.is_symlink(), "Symlink evidence path: " + name)
    require(candidate.resolve().is_relative_to(root.resolve()) and candidate.is_file(),
            "Evidence file is missing or escapes its root: " + name)
    return candidate


class Inputs:
    def __init__(self):
        self.paths = {}
        self.hashes = {}

    def read(self, root, name, namespace):
        path = safe_file(root, name)
        label = namespace + "/" + name
        raw = path.read_bytes()
        digest = base.sha(raw)
        if label in self.hashes:
            require(self.hashes[label] == digest, "Evidence changed during reanalysis: " + label)
        self.paths[label] = (Path(root), name)
        self.hashes[label] = digest
        return raw

    def json(self, root, name, namespace):
        return spectral.strict_json(self.read(root, name, namespace))

    def verify_unchanged(self):
        for label, (root, name) in self.paths.items():
            require(base.sha(safe_file(root, name).read_bytes()) == self.hashes[label],
                    "Evidence changed during reanalysis: " + label)


def current_analysis_sources():
    modules = (Path(__file__), Path(base.__file__), Path(convergence.__file__),
               Path(spectral.__file__), Path(convergence.observation_io.__file__))
    return {path.relative_to(base.ROOT).as_posix(): base.sha(path.read_bytes())
            for path in modules}


def expected_tasks(parameters):
    legacy = base.Experiment.from_dict(parameters).to_dict()
    require(legacy == parameters, "Historical parameters are not normalized")
    tasks = {"legacy_r1": legacy}
    for level in LEVELS:
        tasks[f"conservative_r{level}"] = base.Experiment.from_dict({
            **legacy, "vertical_refinement": level,
            "vertical_profile_policy": "conservative"}).to_dict()
    for level in (4, 8):
        for dt in (20, 10, 5):
            tasks[f"tight_r{level}_dt{dt}"] = base.Experiment.from_dict({
                **tasks[f"conservative_r{level}"], "chemistry_rtol": 1e-7,
                "coupling_step_s": dt}).to_dict()
    return tasks


def read_archived_plan(directory, inputs, current_sources):
    """Validate the frozen plan without calling the execution-plan reader."""
    plan = inputs.json(directory, "plan.json", "followup")
    require(isinstance(plan, dict) and plan.get("schema") == base.SCHEMA
            and plan.get("plan_sha256") == base.canonical({
                k: v for k, v in plan.items() if k != "plan_sha256"}),
            "Frozen plan identity or digest changed")
    require(plan.get("historical_results_replaced") is False,
            "Historical results cannot be replaced by reanalysis")
    policy = plan["policy"]
    expected_policy = {
        "height_levels": list(LEVELS), "conditional_height_policy": dict(convergence.POLICY),
        "coarse_relative_sensitivity_tolerance": .05,
        "comparison": "abs(fine-coarse)/max(abs(fine),abs(coarse)); zero if both zero",
        "noise_comparison": "Absolute changes from ODE tolerance/time-step controls divided by the conservative r4/r8 difference; no new acceptance threshold",
        "legacy_parity_exclusions": PARITY_EXCLUSIONS,
        "observational_validation": False, "asymptotic_convergence_established": False,
    }
    require(base.canonical(policy) == base.canonical(expected_policy), "Frozen diagnostic policy changed")
    hashes = plan["historical_input_sha256"]
    require(isinstance(hashes, dict) and set(hashes) == set(HISTORICAL_INPUTS),
            "Historical input inventory differs from the declared whitelist")
    historical = {}
    for name in HISTORICAL_INPUTS:
        raw = inputs.read(base.HISTORICAL, name, "historical")
        require(base.sha(raw) == hashes[name], "Historical input changed: " + name)
        historical[name] = spectral.strict_json(raw)
    tasks = expected_tasks(historical["parameters.json"])
    require(base.canonical(plan["tasks"]) == base.canonical(tasks),
            "Frozen plan must contain exactly the eleven declared tasks and parameters")
    require(plan["task_sha256"] == {name: base.canonical(value) for name, value in tasks.items()},
            "Frozen task hashes changed")
    executed = plan["analysis_sources"]
    require(isinstance(executed, dict) and set(executed) == set(ARCHIVED_SOURCES)
            and all(isinstance(v, str) and _SHA.fullmatch(v) for v in executed.values()),
            "Archived analysis-source inventory differs from the declared whitelist")
    archive = Path(directory) / "executed-analysis-sources"
    for name, digest in executed.items():
        raw = inputs.read(archive, name, "executed-analysis-sources")
        require(base.sha(raw) == digest, "Archived analysis source changed: " + name)
    actual_files = set()
    for path in archive.rglob("*"):
        require(not path.is_symlink(), "Symlink in archived analysis sources")
        if path.is_file():
            actual_files.add(path.relative_to(archive).as_posix())
    require(actual_files == set(ARCHIVED_SOURCES), "Unexpected file in archived analysis sources")
    for name in ARCHIVED_SOURCES[1:]:
        require(current_sources.get(name) == executed[name],
                "Current convergence/parser algorithm differs from the executed source: " + name)
    base.artifacts.validate_binding(plan["source_binding"], expected_binding=base.coupled.source_binding())
    parts = historical["archive-parts.json"]
    manifest = historical["archive-manifest.json"]
    require(parts.get("schema") == "keum.archive-parts.v1"
            and manifest.get("schema") == "keum.v22-height-study-archive.v1"
            and isinstance(parts.get("parts"), list) and parts["parts"],
            "Historical archive schemas or parts are incomplete")
    names = [row.get("path") for row in parts["parts"]]
    require(names == [f"study.zip.part{i:03d}" for i in range(1, len(names) + 1)],
            "Historical archive part inventory is not canonical")
    for row in parts["parts"]:
        raw = inputs.read(base.HISTORICAL, row["path"], "historical")
        require(type(row.get("bytes")) is int and len(raw) == row["bytes"]
                and base.sha(raw) == row.get("sha256"), "Historical archive part changed")
    return plan


def change(a, b):
    scale = max(abs(a), abs(b))
    return abs(a - b) / scale if scale else 0.0


def recompute_scientific_fields(summaries):
    """Independently reconstruct the report's numerical comparisons."""
    series = {metric: [summaries[f"conservative_r{r}"]["metrics"][metric] for r in LEVELS]
              for metric in convergence.METRIC_UNITS}
    height = {metric: convergence.analyze_sequence(list(LEVELS), values)
              for metric, values in series.items()}
    sensitivity = {metric: [change(values[0], v) for v in values[1:]]
                   for metric, values in series.items()}
    controls = {}
    for metric, values in series.items():
        spatial = abs(values[-1] - values[-2])
        rows = []
        for level in (4, 8):
            baseline = summaries[f"conservative_r{level}"]["metrics"][metric]
            q20, q10, q5 = [summaries[f"tight_r{level}_dt{dt}"]["metrics"][metric] for dt in (20, 10, 5)]
            shifts = {"chemistry_rtol_1e-5_to_1e-7": abs(q20 - baseline),
                      "coupling_dt20_to10_at_tight_rtol": abs(q10 - q20),
                      "coupling_dt10_to5_at_tight_rtol": abs(q5 - q10),
                      "coupling_dt20_to5_at_tight_rtol": abs(q5 - q20),
                      "combined_baseline_to_dt5_tight_rtol": abs(q5 - baseline)}
            rows.append({"vertical_refinement": level, "values_dt20_dt10_dt5": [q20, q10, q5],
                         "absolute_changes": shifts, "relative_to_r4_r8_spatial_difference": {
                             name: value / spatial if spatial else None for name, value in shifts.items()}})
        controls[metric] = {"r4_r8_spatial_difference": spatial, "controls": rows,
                            "interpretation": "Measured sensitivities, not a rigorous solver-error bound"}
    initial = [summaries[f"conservative_r{r}"]["initial_species_columns_m2"] for r in LEVELS]
    spread = {gas: max(change(initial[0][gas], row[gas]) for row in initial[1:]) for gas in initial[0]}
    return {
        "summaries": summaries, "conservative_height_analysis": height,
        "initial_column_relative_spread": spread, "coarse_relative_sensitivity": sensitivity,
        "coarse_relative_sensitivity_gate_passed": all(v <= .05 for row in sensitivity.values() for v in row),
        "conditional_height_gate_passed": all(row["conditional_convergence_gate_passed"] for row in height.values()),
        "time_and_chemistry_controls": controls,
    }


def verify(directory):
    """Re-read and audit all evidence; return a new report without writing inputs."""
    directory = Path(directory)
    inputs = Inputs()
    current_sources = current_analysis_sources()
    plan = read_archived_plan(directory, inputs, current_sources)
    summaries, receipt_manifest, parity = {}, {}, None
    for name in plan["tasks"]:
        receipt = inputs.json(directory, f"receipts/{name}.json", "followup")
        inputs.read(directory, f"results/{name}.json.gz", "followup")
        require(receipt.get("source_binding_sha256") == plan["source_binding"]["sha256"],
                "Receipt source_binding_sha256 differs from frozen physics: " + name)
        require(isinstance(receipt.get("elapsed_seconds"), (int, float))
                and not isinstance(receipt["elapsed_seconds"], bool)
                and math.isfinite(receipt["elapsed_seconds"]) and receipt["elapsed_seconds"] >= 0,
                "Invalid recorded elapsed time: " + name)
        result, loaded_receipt = base.load_task(directory, plan, name)
        require(base.canonical(loaded_receipt) == base.canonical(receipt), "Receipt changed during load: " + name)
        summaries[name] = base.summarize(result)
        receipt_manifest[name] = {key: receipt[key] for key in (
            "compressed_sha256", "compressed_bytes", "result_sha256", "result_bytes")}
        if name == "legacy_r1":
            old = base.historical_baseline()
            base.artifacts.validate_experiment(old, expected_parameters=plan["tasks"][name])
            old_hash, new_hash = base.physical_digest(old), base.physical_digest(result)
            parity = {"excluded_paths": PARITY_EXCLUSIONS, "historical_sha256": old_hash,
                      "new_sha256": new_hash, "identical": old_hash == new_hash}
            require(parity["identical"], "Legacy physical parity failed")
            del old
        del result
    require(len(summaries) == 11 and parity is not None, "Eleven complete tasks and legacy parity are required")
    scientific = recompute_scientific_fields(summaries)
    expected = {
        "schema": base.SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"], "new_coupled_runs": 11,
        "legacy_parity": parity, **scientific, "historical_results_replaced": False,
        "observational_validation": False, "asymptotic_convergence_established": False,
        "rigorous_error_bound": False, "limitations": LIMITATIONS,
    }
    original = inputs.json(directory, "report.json", "followup")
    require(set(original) == set(expected), "Original report inventory differs from its declared schema")
    for key, value in expected.items():
        require(base.canonical(original[key]) == base.canonical(value),
                "Original report differs from independently recomputed fields: " + key)
    inputs.verify_unchanged()
    require(current_sources == current_analysis_sources(), "Reanalysis sources changed during verification")
    require(base.coupled.source_binding() == plan["source_binding"], "Physics sources changed during verification")
    verification = {
        "schema": SCHEMA, "status": "verified", "verification_passed": True,
        "execution_plan_sha256": plan["plan_sha256"],
        "original_report_sha256": inputs.hashes["followup/report.json"],
        "executed_physics_source_binding_sha256": plan["source_binding"]["sha256"],
        "executed_analysis_sources": plan["analysis_sources"],
        "current_analysis_and_reader_sources": current_sources,
        "input_files_sha256": dict(inputs.hashes), "verified_result_receipts": receipt_manifest,
        "verified_results": len(summaries), "legacy_parity": parity,
        "recomputed_scientific_fields": scientific, "new_solver_calls": 0,
        "archived_code_executed": False, "historical_results_replaced": False,
        "observational_validation": False, "asymptotic_convergence_established": False,
        "rigorous_error_bound": False,
        "scope": "Integrity and numerical reanalysis of the retained experiment; scientific gate outcomes are preserved independently of verification success",
    }
    verification["verification_sha256"] = base.canonical(verification)
    return verification


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--check-only", action="store_true", help="Recheck without creating or replacing any file")
    args = parser.parse_args(argv)
    report = verify(args.directory)
    if not args.check_only:
        base.write_new(args.directory / "verification-reanalysis.json", report)
    print(json.dumps({key: report[key] for key in (
        "status", "verified_results", "new_solver_calls", "verification_sha256")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

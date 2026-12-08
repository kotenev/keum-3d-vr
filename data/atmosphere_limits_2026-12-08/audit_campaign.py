"""Restore and audit the completed campaign without running a physical model.

Run from the corresponding checkout with its declared numerical dependencies:
  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python \
    data/atmosphere_limits_2026-12-08/audit_campaign.py \
    --output build/verify-atmosphere-limits

All archived bytes are retained. The output must be a new directory in build/.
Scientific negative results remain negative; a successful archive audit is not
an assertion of numerical convergence or agreement with observations.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from labs.concave.advanced import artifacts, study
from labs.concave.advanced.coupled import source_binding
from labs.concave.advanced.server import strict_json
from labs.concave.advanced.validate_coupled import metrics
from labs.concave.advanced.viewer import render_viewer
from research_tools.atmosphere_convergence import analyze_study


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return strict_json(Path(path).read_bytes())


def inventory(directory):
    return {p.relative_to(directory).as_posix(): {"sha256": sha(p.read_bytes()), "bytes": p.stat().st_size}
            for p in sorted(Path(directory).rglob("*")) if p.is_file()}


def archive_targets(output, members):
    """Preflight every member before creating even the first output directory."""
    targets = []
    for item in members:
        name = item.filename
        path = PurePosixPath(name)
        require(bool(path.parts) and path.as_posix() == name
                and not path.is_absolute() and ".." not in path.parts
                and "\\" not in name and ":" not in name and not PureWindowsPath(name).drive
                and not item.is_dir() and not stat.S_ISLNK(item.external_attr >> 16),
                "Unsafe archive member: " + name)
        target = (output / name).resolve()
        require(target != output and target.is_relative_to(output), "Unsafe archive member: " + name)
        targets.append((item, target))
    paths = {target for _, target in targets}
    require(len(paths) == len(targets)
            and all(not any(parent in paths for parent in target.parents) for target in paths),
            "Unsafe archive member: colliding file paths")
    return targets


def restore(output):
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT / "build") and not output.exists(),
            "Choose a new directory inside build/")
    manifest = read(HERE / "campaign-manifest.json")
    require(manifest["schema"] == "keum.atmosphere-campaign-archive.v1", "Wrong archive manifest")
    archive = (HERE / manifest["archive"]["path"]).resolve()
    require(archive.parent == HERE, "Archive must be next to this audit")
    raw = archive.read_bytes()
    require(len(raw) == manifest["archive"]["bytes"] and sha(raw) == manifest["archive"]["sha256"],
            "Changed archive bytes")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        require(len(names) == len(set(names)) and set(names) == set(manifest["files"]),
                "Archive member inventory differs")
        require(z.testzip() is None, "ZIP CRC mismatch")
        targets = archive_targets(output, z.infolist())
        for item, target in targets:
            data = z.read(item)
            expected = manifest["files"][item.filename]
            require(len(data) == expected["bytes"] and sha(data) == expected["sha256"],
                    "Changed member: " + item.filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
    require(inventory(output) == manifest["files"], "Restored files differ")
    return manifest


def audit_studies(output, plan, records, result):
    """Bind every derived study back to its exact campaign plan and raw task."""
    convergence = {}
    for case, subplan in plan["study_plans"].items():
        directory = Path(output) / "studies" / case
        require(read(directory / "plan.json") == subplan,
                "Study plan differs from campaign: " + case)
        study.validate_plan(subplan, expected_binding=plan["source_binding"])
        for variant in subplan["variants"]:
            alias = "study:" + case + ":" + variant
            record = records[plan["aliases"][alias]]
            checkpoint = study._checkpoint(subplan, variant, result(alias), record["wall_seconds"])
            require(read(directory / (variant + ".json")) == checkpoint,
                    "Study checkpoint differs from campaign: " + alias)
        recomputed = analyze_study(directory)
        require(recomputed == read(Path(output) / (case + "-height-convergence.json")),
                "Changed convergence analysis: " + case)
        convergence[case] = recomputed
    return convergence


def rebuild_refinement(plan, records, result):
    """Rebuild the frozen runner's short sensitivity report from all raw tasks."""
    variants = plan["refinement_variants"]
    require(len(variants) == 5 and set(variants) == {
        "baseline", "time_step_half", "spectral_step_half", "angular_double", "vertical_double"},
        "Campaign must retain all five short refinement tasks")
    runs = {}
    for name in variants:
        alias = "refinement:" + name
        raw = result(alias)
        record = records[plan["aliases"][alias]]
        runs[name] = {"parameters": raw["parameters"], "metrics": metrics(raw),
            "wall_seconds": record["wall_seconds"],
            "maximum_atom_relative_drift": max(abs(value) for value in raw["diagnostics"]["relative_element_column_drift"].values()),
            "diffuse_relative_balance_error": raw["history"][-1]["diffuse_balance_relative_error"],
            "source_unchanged_during_run": raw["diagnostics"]["source_unchanged_during_run"]}
    for run in runs.values():
        run["relative_change_from_baseline"] = {
            key: (value-runs["baseline"]["metrics"][key])/max(abs(value), abs(runs["baseline"]["metrics"][key]), 1e-30)
            for key, value in run["metrics"].items()}
    return {"schema": "keum.atmosphere-refinement.v1", "source_binding": plan["source_binding"],
        "source_unchanged_during_study": all(run["source_unchanged_during_run"] is True for run in runs.values()),
        "purpose": "Short unscreened reference sensitivity, separate from the screened gallery height sequence",
        "runs": runs, "limitations": ["Single refinements do not establish an error bound or empirical accuracy."]}


def audit_refinement(value, plan, records, result):
    require(value == rebuild_refinement(plan, records, result), "Refinement differs from campaign raw tasks")


def audit_metadata(plan, completion, gallery, screen, mc, result):
    schema = "keum.atmosphere-limits-campaign.v1"
    require(plan.get("schema") == completion.get("schema") == schema,
            "Wrong campaign or completion schema")
    require(completion.get("aliases") == plan["aliases"], "Completion aliases differ from campaign")
    require(gallery.get("schema") == "keum.atmosphere-gallery.v2"
            and gallery.get("mode") == "declared_screened_reference_examples"
            and gallery.get("observational_validation") is False
            and set(gallery["results"]) == set(plan["gallery_cases"]), "Wrong campaign gallery metadata")
    require(screen == {"schema": "keum.upper-screen-comparison.v1", "plan_sha256": plan["plan_sha256"],
            "source_binding": plan["source_binding"], "cases": screen["cases"], "observational_validation": False}
            and screen["observational_validation"] is False
            and set(screen["cases"]) == set(plan["physical_comparisons"]), "Wrong screen comparison metadata")
    require(mc == {"schema": "keum.monte-carlo-resolution-comparison.v1",
            "description": plan["monte_carlo_comparison"], "source_binding": plan["source_binding"],
            "summaries": mc["summaries"]}
            and set(mc["summaries"]) == {"2000", "20000"}, "Wrong Monte Carlo comparison metadata")
    parameters = {}
    for count in ("2000", "20000"):
        value = result("components:" + count)
        parameters[count] = value["parameters"]
        packets = parameters[count].get("n_packets")
        require(type(packets) is int and packets == int(count)
                and value["monte_carlo"]["summary"]["n_packets"] == packets,
                "Wrong Monte Carlo packet count: " + count)
    before, after = parameters["2000"], parameters["20000"]
    require(set(before) == set(after)
            and {key for key in before if before[key] != after[key]} == {"n_packets"},
            "Monte Carlo comparison has other parameter changes")


def audit_resume(output, runner, plan, records):
    before = inventory(output)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Unexpected numerical execution during archive audit")

    # Spawned interpreters import fresh code. Prohibiting pool construction in
    # the parent prevents worker execution before a child can be created.
    guarded = ("ProcessPoolExecutor", "calculate", "run_experiment")
    originals = {name: getattr(runner, name) for name in guarded}
    try:
        for name in guarded:
            setattr(runner, name, forbidden)
        resumed_plan, resumed_records = runner.execute(output, workers=1)
    finally:
        for name, original in originals.items():
            setattr(runner, name, original)
    require(resumed_plan == plan and resumed_records == records and inventory(output) == before,
            "Resume changed archived evidence")


def audit(output, manifest):
    output = Path(output)
    original_inventory = inventory(output)
    plan, completion = read(output / "plan.json"), read(output / "completion.json")
    binding = source_binding()
    require(binding == plan["source_binding"], "Checkout does not match the calculated sources")
    require(plan["plan_sha256"] == study.canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"}),
            "Changed campaign plan")
    require(plan["runner_sha256"] == sha((HERE / "run_campaign.py").read_bytes()), "Changed original runner")
    require(completion["status"] == "completed" and completion["plan_sha256"] == plan["plan_sha256"]
            and completion["source_binding_sha256"] == binding["sha256"], "Wrong completion record")
    require(set(completion["task_records"]) == set(plan["tasks"])
            and completion["tasks_completed"] == len(plan["tasks"]), "Incomplete task coverage")
    values = {}
    for name, task in plan["tasks"].items():
        record = read(output / "records" / (name + ".json"))
        require(record == completion["task_records"][name] and record["task"] == name,
                "Changed task record: " + name)
        path = (output / record["result_path"]).resolve()
        require(path.is_relative_to(output.resolve()), "External result path")
        raw = path.read_bytes()
        require(len(raw) == record["bytes"] and sha(raw) == record["result_sha256"],
                "Changed result: " + name)
        value = strict_json(raw)
        if task["kind"] == "experiment":
            artifacts.validate_experiment(value, expected_binding=binding, expected_parameters=task["parameters"])
            require(metrics(value) == record["metrics"], "Changed recomputed task metrics: " + name)
        else:
            artifacts.validate_components(value, expected_binding=binding)
            require(value["parameters"] == task["parameters"], "Changed component parameters")
        require(task["parameters_sha256"] == study.canonical_sha256({"kind": task["kind"], "parameters": task["parameters"]}),
                "Changed task parameter fingerprint")
        values[name] = value

    def result(alias):
        return values[plan["aliases"][alias]]

    records = completion["task_records"]
    audit_studies(output, plan, records, result)
    gallery = read(output / "gallery.json")
    artifacts.validate_gallery(gallery, expected_binding=binding)
    audit_refinement(gallery["validation"]["coupled"], plan, records, result)
    screen = read(output / "screen-comparison.json")
    mc = read(output / "monte-carlo-comparison.json")
    audit_metadata(plan, completion, gallery, screen, mc, result)
    for case in plan["gallery_cases"]:
        require(gallery["results"][case] == result("gallery:" + case), "Gallery changed a calculated result")
    require(gallery["components"] == result("components:20000"), "Gallery changed the component result")
    html, viewer_manifest = render_viewer(gallery)
    require(html == (output / "atmosphere.html").read_bytes()
            and viewer_manifest == read(output / "viewer-manifest.json"), "Viewer rebuild differs")
    require(sha(html) == completion["html_sha256"]
            and sha((output / "gallery.json").read_bytes()) == completion["gallery_sha256"], "Wrong completion hashes")
    require((ROOT / "demos/atmosphere-gallery.json").read_bytes() == (output / "gallery.json").read_bytes()
            and (ROOT / "mkdocs/labs/atmosphere.html").read_bytes() == html, "Published artifacts differ")

    for case in plan["physical_comparisons"]:
        before, after = result("unscreened:" + case), result("gallery:" + case)
        require(set(before["parameters"]) == set(after["parameters"])
                and before["parameters"]["upper_boundary_screen"] == "none"
                and after["parameters"]["upper_boundary_screen"] == "reference_o2",
                "Wrong screen comparison parameter roles")
        different = {key for key in before["parameters"] if before["parameters"][key] != after["parameters"][key]}
        require(different == {"upper_boundary_screen"}, "Screen comparison has other parameter changes")
        first, second = metrics(before), metrics(after)
        expected = {"unscreened": first, "reference_o2": second,
            "change_relative_to_unscreened": {key: None if first[key] == 0 else (second[key]-first[key])/abs(first[key]) for key in first},
            "only_changed_parameter": "upper_boundary_screen"}
        require(screen["cases"][case] == expected, "Changed screen comparison")
    for count in ("2000", "20000"):
        require(mc["summaries"][count] == result("components:" + count)["monte_carlo"]["summary"],
                "Changed Monte Carlo summary")

    # A completed campaign's normal resume must not calculate or rewrite data.
    require(os.environ.get("OPENBLAS_NUM_THREADS") == os.environ.get("OMP_NUM_THREADS") == "1",
            "Set OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1")
    spec = importlib.util.spec_from_file_location("frozen_campaign_runner", HERE / "run_campaign.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    audit_resume(output, runner, plan, records)
    require(inventory(output) == original_inventory, "Audit changed archived evidence")
    require(source_binding() == binding, "Sources changed during audit")
    return {"status": "verified", "tasks": len(values), "aliases": len(plan["aliases"]),
            "restored_files": len(manifest["files"]), "source_binding_sha256": binding["sha256"],
            "plan_sha256": plan["plan_sha256"], "archive_sha256": manifest["archive"]["sha256"],
            "byte_identical_restore": True, "byte_identical_viewer_rebuild": True,
            "byte_identical_resume": True, "convergence_analysis_reproduced": True,
            "numerical_calculations_executed": 0, "observational_validation": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = restore(args.output)
    result = audit(args.output.resolve(), manifest)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

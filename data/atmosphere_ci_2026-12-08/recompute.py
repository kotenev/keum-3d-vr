"""Recalculate the published gallery after the mobile viewer correction.

Run from the repository root. The baseline is read from the immutable Git object;
no old result is relabelled with a new source hash. Outputs remain under build/.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
BASELINE = "9a832b2bd26c8d7d760ef78cf4af824519aba359"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n")


def calculate(name, parameters, output):
    from labs.concave.advanced.coupled import run_experiment, source_binding
    before = source_binding()
    started = time.monotonic()
    if name == "components":
        from labs.concave.advanced.components import run_components
        result = run_components(**parameters)
        result["source_binding"] = before
    elif name == "convergence":
        from labs.concave.advanced.validate_coupled import run_refinements
        result = run_refinements()
        assert result["source_unchanged_during_study"]
    else:
        result = run_experiment(parameters)
        assert result["status"] == "completed"
        assert result["diagnostics"]["source_unchanged_during_run"]
    assert before == source_binding() == result["source_binding"]
    target = Path(output)/(name+".json")
    write(target, result)
    return {"name": name, "elapsed_wall_s": time.monotonic()-started,
            "result_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "source_binding_sha256": before["sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"build/atmosphere-publication-recompute")
    parser.add_argument("--workers", type=int, default=min(9, os.cpu_count() or 1))
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT/"build") or output.exists():
        raise ValueError("Choose a new output directory under build/")
    output.mkdir(parents=True)
    original_raw = subprocess.check_output(
        ["git", "show", BASELINE+":demos/atmosphere-gallery.json"], cwd=ROOT)
    original = json.loads(original_raw)
    from labs.concave.advanced.coupled import source_binding
    from labs.concave.advanced.viewer import render_viewer
    binding = source_binding()
    tasks = {key: value["parameters"] for key, value in original["results"].items()}
    tasks.update(components=original["components"]["parameters"], convergence={})
    manifest = {"schema": "keum.atmosphere-publication-recompute.v1",
                "baseline_commit": BASELINE,
                "baseline_gallery_sha256": hashlib.sha256(original_raw).hexdigest(),
                "started_at": datetime.now(timezone.utc).isoformat(),
                "source_binding": binding, "inputs": tasks, "completed": [],
                "reason": "Recalculate all seven cases, components and refinement study after mobile CSS and browser diagnostic changes; unchanged numerical implementation and acceptance criteria.",
                "status": "running"}
    write(output/"manifest.json", manifest)
    try:
        with ProcessPoolExecutor(max_workers=args.workers) as executor:
            futures = {executor.submit(calculate, key, value, str(output)): key for key, value in tasks.items()}
            for future in as_completed(futures):
                item = future.result()
                manifest["completed"].append(item)
                write(output/"manifest.json", manifest)
                print(json.dumps(item), flush=True)
        assert binding == source_binding()
        packet = {"schema": original["schema"], "labels": original["labels"],
                  "results": {key: json.loads((output/(key+".json")).read_text()) for key in original["results"]},
                  "mode": original["mode"], "observational_validation": False,
                  "components": json.loads((output/"components.json").read_text()),
                  "validation": {"disort": original["validation"]["disort"],
                                 "coupled": json.loads((output/"convergence.json").read_text())}}
        (output/"gallery.json").write_text(json.dumps(packet, ensure_ascii=False, separators=(",", ":"), allow_nan=False)+"\n")
        raw, viewer = render_viewer(packet)
        (output/"atmosphere.html").write_bytes(raw)
        write(output/"viewer-manifest.json", viewer)
        manifest.update(status="completed", completed_at=datetime.now(timezone.utc).isoformat(),
                        gallery_sha256=hashlib.sha256((output/"gallery.json").read_bytes()).hexdigest(),
                        standalone_sha256=hashlib.sha256(raw).hexdigest(),
                        disort_evidence="Unchanged historical comparison; not rerun by this script")
    except Exception as error:
        manifest.update(status="failed", error={"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        write(output/"manifest.json", manifest)


if __name__ == "__main__":
    main()

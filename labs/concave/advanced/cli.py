"""Command-line entry points; outputs are preserved unless replacement is explicit."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .settings import LABELS, PRESETS
from .artifacts import validate_components, validate_experiment, validate_gallery, validate_refinement

ROOT = Path(__file__).resolve().parents[3]


def write_json(path, value, *, force=False):
    path = Path(path)
    if not path.is_absolute():
        path = ROOT/path
    if not path.resolve().is_relative_to(ROOT/"build"):
        raise ValueError("Generated outputs must be inside build/")
    if any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(ROOT)):
        raise ValueError("Output must not use a symbolic link")
    if path.exists() and not force:
        raise FileExistsError("Output exists; choose a new path or explicitly use --force")
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n"
    with path.open("w" if force else "x", encoding="utf-8") as file:
        file.write(raw)
    return path


def _progress(value):
    print(json.dumps({"progress": value}, ensure_ascii=False), flush=True, file=sys.stderr)


def _read_checkpoint(path, *, binding, case, parameters):
    from .server import strict_json
    return validate_experiment(strict_json(Path(path).read_bytes()), expected_binding=binding,
                               expected_case=case, expected_parameters=parameters)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run a coupled initial-value experiment")
    run.add_argument("--case", choices=PRESETS, default="clear")
    run.add_argument("--config", type=Path)
    run.add_argument("--output", type=Path, default=Path("build/advanced-atmosphere/experiment.json"))
    run.add_argument("--force", action="store_true")
    gallery = sub.add_parser("gallery", help="Calculate and export several reproducible examples")
    gallery.add_argument("--cases", nargs="+", choices=PRESETS, default=["clear", "overcast", "sunset", "twilight", "airglow"])
    gallery.add_argument("--output", type=Path, default=Path("build/advanced-atmosphere/gallery.json"))
    gallery.add_argument("--quick", action="store_true", help="Explicit coarse demonstration grid and shorter transient")
    gallery.add_argument("--force", action="store_true")
    gallery.add_argument("--resume", action="store_true", help="Reuse completed per-case checkpoints only when parameters and every source hash still match")
    gallery.add_argument("--components", type=Path, help="Include a calculated spatial/ionospheric component pack")
    gallery.add_argument("--convergence", type=Path, help="Include an independently calculated refinement study")
    components = sub.add_parser("components", help="Calculate moisture, advected clouds, 3D photon transport, refraction and ionosphere")
    components.add_argument("--output", type=Path, default=Path("build/advanced-atmosphere/components.json"))
    components.add_argument("--packets", type=int, default=2000)
    components.add_argument("--force", action="store_true")
    server = sub.add_parser("serve", help="Serve the live laboratory on loopback")
    server.add_argument("--port", type=int, default=8000)
    export = sub.add_parser("export", help="Build one HTML viewer with embedded computed experiments")
    export.add_argument("--input", type=Path, default=Path("build/advanced-atmosphere/gallery.json"))
    export.add_argument("--output", type=Path, default=Path("build/advanced-atmosphere/atmosphere-laboratory-v2.html"))
    export.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "serve":
        from .server import serve
        serve(args.port)
        return 0
    if args.command == "export":
        from .viewer import export_viewer
        print(json.dumps(export_viewer(args.input, args.output, force=args.force), ensure_ascii=False))
        return 0
    if args.command == "components":
        from .components import run_components
        from .coupled import source_binding
        binding = source_binding()
        result = run_components(n_packets=args.packets)
        if binding != source_binding():
            raise RuntimeError("Sources changed during component calculation")
        result["source_binding"] = binding
        result["source_unchanged_during_run"] = True
        validate_components(result, expected_binding=binding)
        target = write_json(args.output, result, force=args.force)
        print(json.dumps({"status": "completed", "output": str(target)}))
        return 0
    from .coupled import run_experiment
    if args.command == "run":
        value = {"case": args.case}
        if args.config:
            from .server import strict_json
            value = strict_json(args.config.read_text())
        result = run_experiment(value, progress=_progress)
        if not result["diagnostics"]["source_unchanged_during_run"]:
            raise RuntimeError("Source files changed during calculation; repeat before publishing results")
        from .coupled import source_binding
        validate_experiment(result, expected_binding=source_binding(), expected_parameters=value)
        target = write_json(args.output, result, force=args.force)
        print(json.dumps({"status": result["status"], "output": str(target),
                          "summary": result["history"][-1]}, ensure_ascii=False))
    elif args.command == "gallery":
        from .coupled import source_binding
        from .server import strict_json
        results = {}
        checkpoints = args.output.parent/(args.output.stem+"-cases")
        for case in args.cases:
            parameters = {"case": case}
            if args.quick:
                parameters.update(uv_step_nm=10, visible_step_nm=20, n_streams=4,
                                  duration_s=60, coupling_step_s=60)
                if case == "airglow":
                    parameters["preillumination_s"] = 120
            checkpoint = checkpoints/(case+".json")
            checkpoint_absolute = checkpoint if checkpoint.is_absolute() else ROOT/checkpoint
            result = None
            if args.resume and checkpoint_absolute.exists():
                try:
                    result = _read_checkpoint(checkpoint_absolute, binding=source_binding(),
                                              case=case, parameters=parameters)
                except ValueError as error:
                    _progress({"phase": "checkpoint", "case": case, "message": "Rejected checkpoint: " + str(error)})
                else:
                    _progress({"phase": "checkpoint", "case": case, "message": "Reused a matching completed case"})
            if result is None:
                result = run_experiment(parameters, progress=_progress)
                if not result["diagnostics"]["source_unchanged_during_run"]:
                    raise RuntimeError("Source changed during a gallery run; repeat the affected experiment")
                validate_experiment(result, expected_binding=source_binding(), expected_case=case,
                                    expected_parameters=parameters)
                write_json(checkpoint, result, force=args.force)
            if not result["diagnostics"]["source_unchanged_during_run"]:
                raise RuntimeError("Source changed during a gallery run; repeat the affected experiment")
            results[case] = result
        packet = {"schema": "keum.atmosphere-gallery.v2", "labels": LABELS, "results": results,
                  "mode": "explicit_coarse_demonstration" if args.quick else "configured_reference_grid",
                  "observational_validation": False}
        from .server import strict_json
        from .coupled import source_binding
        if args.components:
            value = strict_json(args.components.read_bytes())
            validate_components(value, expected_binding=source_binding())
            packet["components"] = value
        packet["validation"] = {"disort": strict_json((ROOT/"labs/concave/advanced/validation/disort-comparison.json").read_bytes())}
        if args.convergence:
            value = strict_json(args.convergence.read_bytes())
            validate_refinement(value, expected_binding=source_binding())
            packet["validation"]["coupled"] = value
        validate_gallery(packet, expected_binding=source_binding())
        target = write_json(args.output, packet, force=args.force)
        print(json.dumps({"status": "completed", "cases": list(results), "output": str(target)}))
    return 0

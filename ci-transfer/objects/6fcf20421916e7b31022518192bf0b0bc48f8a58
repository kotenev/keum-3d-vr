"""Exercise the exact existing browser-smoke API payload through real HTTP.

This is a local API/runtime probe, not browser evidence or a new scientific
campaign. It never writes the production gallery or changes model inputs to
improve agreement with observations. Reproduction requires fresh output paths.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from labs.concave.advanced.artifacts import validate_experiment
from labs.concave.advanced.coupled import source_binding
from labs.concave.advanced.settings import Experiment


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def dump(path, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(raw)
    return {"path": path.relative_to(ROOT).as_posix(), "bytes": len(raw), "sha256": sha(raw)}


def request(base, path, value=None):
    raw = None if value is None else json.dumps(value, allow_nan=False).encode()
    req = urllib.request.Request(base + path, data=raw,
                                 headers={} if raw is None else {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.status, json.loads(response.read())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--result-dir", type=Path, required=True)
    args = parser.parse_args()
    evidence, result_dir = args.evidence_dir.resolve(), args.result_dir.resolve()
    if not evidence.is_relative_to(ROOT) or not result_dir.is_relative_to(ROOT / "build"):
        raise ValueError("Evidence must be under the checkout; raw results must be under build/")
    evidence.mkdir(parents=True, exist_ok=True)
    result_dir.mkdir(parents=True, exist_ok=False)
    if (evidence / "report.json").exists() or (evidence / "payload.json").exists():
        raise FileExistsError("Choose a fresh evidence directory")
    if os.environ.get("OPENBLAS_NUM_THREADS") != "1" or os.environ.get("OMP_NUM_THREADS") != "1":
        raise ValueError("Set OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1")

    binding = source_binding()
    gallery_path = ROOT / "demos/atmosphere-gallery.json"
    parameters = json.loads(gallery_path.read_bytes())["results"]["clear"]["parameters"].copy()
    parameters.update(duration_s=0, coupling_step_s=60, uv_step_nm=20,
                      visible_step_nm=25, n_streams=4, solar_elevation_deg=35,
                      cloud_liquid_water_g_m3=0, aerosol_optical_depth_550=.05)
    payload = {"parameters": parameters}
    config = Experiment.from_dict(parameters)
    z, wavelengths = config.grids()
    report = {
        "schema": "keum.local-atmosphere-api-probe.v1",
        "scope": "Actual loopback HTTP API with the unchanged browser-smoke payload; no browser, scientific-validation or independent-repeat claim",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "running",
        "source_binding": binding,
        "gallery_sha256": sha(gallery_path.read_bytes()),
        "smoke_source_sha256": sha((ROOT / "labs/concave/advanced/smoke.py").read_bytes()),
        "payload": dump(evidence / "payload.json", payload),
        "work_units": (len(z) - 1) * len(wavelengths) * config.n_streams,
        "interactive_work_cap": 2_000_000,
        "unchanged_browser_wait_seconds": 180,
        "probe_polling_limit_seconds": 240,
        "concurrent_work": "Root advanced-model tests may overlap this local probe; wall time is not a controlled performance benchmark",
        "server_command": [sys.executable, "-m", "labs.concave.advanced", "serve", "--port", "0"],
        "events": [],
        "observational_validation": False,
        "browser_executed": False,
    }
    process = None
    begin = None
    try:
        with (evidence / "server.log").open("x", encoding="utf-8") as log:
            process = subprocess.Popen(report["server_command"], cwd=ROOT, env=os.environ.copy(),
                                       stdout=subprocess.PIPE, stderr=log, text=True)
            opening = process.stdout.readline().strip()
            log.write(opening + "\n")
            log.flush()
            if not opening.startswith("Open http://127.0.0.1:"):
                raise RuntimeError("Server did not report its loopback URL: " + opening)
            base = opening.split()[1].split("/demos/")[0]
            report["server_url"] = base
            code, capabilities = request(base, "/api/atmosphere/capabilities")
            report["capabilities_http_status"] = code
            if capabilities["source_binding"] != binding or not capabilities["compute_available"]:
                raise RuntimeError("Server capabilities do not match the tested checkout")
            begin = time.monotonic()
            code, submitted = request(base, "/api/atmosphere/run", payload)
            report["submission_http_status"] = code
            report["submission"] = submitted
            if code != 202:
                raise RuntimeError("The real API did not accept the smoke payload")
            final = None
            while time.monotonic() - begin <= 240:
                code, status = request(base, "/api/atmosphere/jobs/" + submitted["id"])
                elapsed = time.monotonic() - begin
                report["events"].append({"elapsed_s": elapsed, "http_status": code,
                                         "status": status["status"], "progress": status.get("progress")})
                if status["status"] in {"completed", "failed"}:
                    final = status
                    break
                time.sleep(.7)
            elapsed = time.monotonic() - begin
            report["elapsed_submission_to_terminal_s"] = elapsed
            report["within_existing_browser_timeout"] = final is not None and final["status"] == "completed" and elapsed < 180
            if final is None:
                report["status"] = "probe_timeout"
            elif final["status"] == "failed":
                report["status"] = "failed"
                report["api_error"] = final.get("error")
            else:
                result = validate_experiment(final["result"], expected_binding=binding,
                                             expected_parameters=config.to_dict())
                report["raw_result"] = dump(result_dir / "result.json", result)
                report["result_status"] = result["status"]
                report["solver_elapsed_wall_s"] = result["diagnostics"]["elapsed_wall_s"]
                report["source_unchanged_during_run"] = result["diagnostics"]["source_unchanged_during_run"]
                report["history_final"] = result["history"][-1]
                report["status"] = "completed"
    except Exception as error:
        report["status"] = "probe_error"
        report["error"] = {"type": type(error).__name__, "message": str(error)}
        if begin is not None:
            report["elapsed_submission_to_terminal_s"] = time.monotonic() - begin
    finally:
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
            report["server_exit_code_after_probe_shutdown"] = process.returncode
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        report["source_binding_unchanged_after_probe"] = source_binding() == binding
        for name in ("run_probe.py", "server.log", "command.txt"):
            path = evidence / name
            if path.exists():
                raw = path.read_bytes()
                report.setdefault("evidence_files", {})[name] = {"bytes": len(raw), "sha256": sha(raw)}
        dump(evidence / "report.json", report)
    print(json.dumps({key: report.get(key) for key in (
        "status", "elapsed_submission_to_terminal_s", "within_existing_browser_timeout",
        "source_binding_unchanged_after_probe", "raw_result", "error")}, ensure_ascii=False))
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

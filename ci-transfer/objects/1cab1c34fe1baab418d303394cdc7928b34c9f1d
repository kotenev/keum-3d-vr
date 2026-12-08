"""Loopback-only interactive calculation service for the atmospheric laboratory."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import ThreadingHTTPServer
import json
import math
import threading
import time
import uuid

from serve import AtlasHandler
from .coupled import ROOT, run_experiment, source_binding
from .settings import Experiment, LABELS, PRESETS, SCHEMA, json_ready


def strict_json(raw):
    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Nonfinite JSON number: " + value)
        return number
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON field: " + key)
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs, parse_float=finite_float,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON: "+value)))


class Jobs:
    def __init__(self, *, runner=run_experiment, capacity=4):
        self.runner, self.capacity = runner, capacity
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="atmosphere")
        self.lock = threading.RLock()
        self.records = {}

    def submit(self, value):
        config = Experiment.from_dict(value)
        z, w = config.grids()
        # Each main interval evaluates the reported state and the midpoint
        # chemistry source; each preillumination interval evaluates one source.
        # The final reported state is evaluated even for a zero-duration run.
        radiation_solves = (1 + 2*math.ceil(config.duration_s/config.coupling_step_s)
                            + math.ceil(config.preillumination_s/config.coupling_step_s))
        if (len(z)-1)*len(w)*config.n_streams*radiation_solves > 2_000_000:
            raise ValueError("Interactive resource limit: coarsen the grid or reduce duration")
        with self.lock:
            if any(r["status"] in {"queued", "running"} for r in self.records.values()):
                raise BlockingIOError("A calculation is already running")
            while len(self.records) >= self.capacity:
                del self.records[next(iter(self.records))]
            job_id = uuid.uuid4().hex
            self.records[job_id] = {"id": job_id, "status": "queued", "parameters": config.to_dict(),
                                    "progress": {"fraction": 0, "message": "Ожидание расчёта"}}
        self.executor.submit(self._run, job_id, config)
        return job_id

    def _run(self, job_id, config):
        def progress(value):
            with self.lock:
                self.records[job_id]["progress"] = json_ready(value)
        with self.lock:
            self.records[job_id]["status"] = "running"
        try:
            result = self.runner(config, progress=progress)
            if not result.get("diagnostics", {}).get("source_unchanged_during_run", True):
                raise RuntimeError("Source files changed during the experiment; restart and repeat")
            with self.lock:
                self.records[job_id].update(status="completed", result=result)
        except Exception as error:
            with self.lock:
                self.records[job_id].update(status="failed",
                                           error={"type": type(error).__name__, "message": str(error)})

    def get(self, job_id):
        with self.lock:
            value = self.records.get(job_id)
            return None if value is None else dict(value)

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)


class LaboratoryHandler(AtlasHandler):
    def __init__(self, *args, jobs, **kwargs):
        self.jobs = jobs
        super().__init__(*args, **kwargs)

    def _json(self, value, status=200):
        raw = json.dumps(json_ready(value), ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(raw)

    def _same_host(self):
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://"+host for host in hosts}

    def do_GET(self):
        if self.path == "/api/atmosphere/capabilities":
            return self._json({
                "schema": SCHEMA, "presets": PRESETS, "labels": LABELS,
                "source_binding": source_binding(), "compute_available": True,
                "scope": "Coupled spectral neutral photochemistry, scalar column multiple scattering and conservative vertical transport",
            })
        if self.path.startswith("/api/atmosphere/jobs/"):
            job_id = self.path.rsplit("/", 1)[-1]
            value = self.jobs.get(job_id)
            return self._json(value or {"error": "Unknown job"}, 200 if value else 404)
        if self.path.startswith("/api/atmosphere/"):
            return self._json({"error": "Unknown endpoint"}, 404)
        return super().do_GET()

    def do_POST(self):
        if self.path != "/api/atmosphere/run":
            return self._json({"error": "Unknown endpoint"}, 404)
        if not self._same_host():
            return self._json({"error": "Only same-origin loopback requests are accepted"}, 403)
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._json({"error": "Use application/json"}, 415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                return self._json({"error": "Request must contain 1–65536 bytes"}, 413)
            value = strict_json(self.rfile.read(size))
            if not isinstance(value, dict) or set(value) != {"parameters"}:
                raise ValueError("Expected one parameters object")
            if not isinstance(value["parameters"], dict):
                raise ValueError("parameters must be an object")
            job_id = self.jobs.submit(value["parameters"])
            return self._json({"id": job_id, "status": "queued"}, 202)
        except BlockingIOError as error:
            return self._json({"error": str(error)}, 429)
        except (ValueError, TypeError, UnicodeError) as error:
            return self._json({"error": str(error)}, 400)


def make_server(port=8000, root=ROOT, *, jobs=None):
    manager = jobs or Jobs()
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(LaboratoryHandler, jobs=manager, root=root))
    server.laboratory_jobs = manager
    return server


def serve(port=8000):
    if not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("Invalid local port")
    with make_server(port) as server:
        print(f"Open http://127.0.0.1:{server.server_address[1]}/demos/atmosphere-lab.html", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.laboratory_jobs.close()

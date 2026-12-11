"""Read-only backend replay; production transport calls are forbidden."""
import contextlib
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
import numpy as np
from research_tools import atmosphere_transport_benchmarks as transport


def differences(left, right, path="$", out=None):
    out = [] if out is None else out
    if isinstance(left, dict) and isinstance(right, dict):
        assert left.keys() == right.keys()
        for key in left:
            differences(left[key], right[key], path + "." + key, out)
    elif isinstance(left, list) and isinstance(right, list):
        assert len(left) == len(right)
        for index, (a, b) in enumerate(zip(left, right)):
            differences(a, b, path + "[" + str(index) + "]", out)
    elif type(left) is not type(right) or left != right:
        row = {"path": path, "archived": left, "recomputed": right}
        if type(left) in (float, int) and type(right) in (float, int):
            row.update(absolute_difference=abs(left-right),
                       relative_difference=abs(left-right)/max(abs(left), abs(right), 1e-300),
                       ulps_at_larger_magnitude=abs(left-right)/math.ulp(max(abs(left),abs(right))))
        out.append(row)
    return out


if __name__ == "__main__":
    directory = ROOT / "data/atmosphere_transport_benchmarks_2026-12-11/extended"
    names = ["plan.json", "report.json", "manifest.json"]
    seals = {n: hashlib.sha256((directory/n).read_bytes()).hexdigest() for n in names}
    plan = json.loads((directory/"plan.json").read_bytes())
    archived = json.loads((directory/"report.json").read_bytes())
    records = {name: json.loads(gzip.decompress((directory/(name+".json.gz")).read_bytes()))
               for name in transport.tasks()}
    with patch.object(transport.dynamics, "diffuse_column", side_effect=AssertionError("production solver")), \
         patch.object(transport.dynamics, "advect_periodic", side_effect=AssertionError("production solver")):
        recomputed = transport.summarize(plan, records)
    runtime = io.StringIO()
    with contextlib.redirect_stdout(runtime):
        np.show_runtime()
    assert seals == {n: hashlib.sha256((directory/n).read_bytes()).hexdigest() for n in names}
    print(json.dumps({"schema":"keum.transport-backend-comparison.v1",
                      "openblas_coretype":os.environ.get("OPENBLAS_CORETYPE", "default"),
                      "runtime":runtime.getvalue(), "new_production_solver_calls":0,
                      "frozen_file_sha256":seals,
                      "differences":differences(archived,recomputed),
                      "recomputed_report":recomputed}, indent=2, allow_nan=False))

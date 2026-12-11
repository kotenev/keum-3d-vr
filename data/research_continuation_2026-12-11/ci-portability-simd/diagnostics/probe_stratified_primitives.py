"""Diagnostic-only primitive values and 100-digit exp comparison; no solver."""
from __future__ import annotations

from decimal import Decimal, localcontext
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
import numpy as np
from research_tools import atmosphere_transport_benchmarks as frozen


def main():
    p = frozen.DIFFUSION
    output = {}
    for cells in (16, 32, 64, 128):
        edges = frozen.stratified_reference(cells, 0.)[0]
        a = 1 / (2 * p["density_scale_height_m"])
        k = np.pi / p["length_m"]
        arrays = {}
        errors = []
        maximum_exp_error_ulps = 0.0
        for side, z in (("lo", edges[:-1]), ("hi", edges[1:])):
            for name, argument in (("background_exp", -z/p["density_scale_height_m"]),
                                   ("primitive_exp", -a*z)):
                values = np.exp(argument)
                arrays[name + "_" + side + "_argument"] = argument.tolist()
                arrays[name + "_" + side + "_value"] = values.tolist()
                with localcontext() as context:
                    context.prec = 100
                    for i, (x, y) in enumerate(zip(argument, values)):
                        exact_100d = Decimal.from_float(float(x)).exp()
                        correct_float = float(exact_100d)
                        error_ulps = abs(Decimal.from_float(float(y))-exact_100d)/Decimal.from_float(math.ulp(correct_float))
                        maximum_exp_error_ulps = max(maximum_exp_error_ulps, float(error_ulps))
                        if float(y) != correct_float:
                            errors.append({"path": name + "_" + side + "_value[" + str(i) + "]",
                                           "input": float(x), "value": float(y),
                                           "nearest_binary64_to_100_digit_exp": correct_float,
                                           "error_ulps_relative_to_100_digit_exp": float(error_ulps)})
            arrays["trig_" + side + "_argument"] = (k*z).tolist()
            arrays["sin_" + side + "_value"] = np.sin(k*z).tolist()
            arrays["cos_" + side + "_value"] = np.cos(k*z).tolist()
        output["stratified_n" + str(cells)] = {"arrays": arrays, "non_nearest_exp_values": errors,
                                             "maximum_exp_error_ulps_against_100_digits": maximum_exp_error_ulps}
    print(json.dumps({"diagnostic_only": True, "decimal_precision": 100,
                      "production_solver_calls": 0,
                      "environment": {key: os.environ.get(key) for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_CORETYPE", "NPY_DISABLE_CPU_FEATURES")},
                      "source_file_sha256": frozen.sources(), "cases": output}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

"""Recompute selected stand-alone runs and compare with the frozen numerical fields."""
import argparse
from contextlib import redirect_stdout
from io import StringIO

import numpy as np

from . import (ROOT, audit, bandwidth, cloud_limits, constraints, globe, infrared, linked,
               medium, plasma, weather, weather_refine)
from .joint import bind


def compare(actual, reference):
    if isinstance(reference, dict):
        for key in reference.keys() - {"code", "fields_sha256", "driver", "model"}:
            compare(actual[key], reference[key])
    elif isinstance(reference, list) and reference and isinstance(reference[0], dict):
        for a, b in zip(actual, reference, strict=True):
            compare(a, b)
    elif isinstance(reference, (str, bool)) or reference is None:
        if actual != reference:
            raise ValueError(f"{actual} != {reference}")
    else:
        np.testing.assert_allclose(actual, reference, rtol=2e-8, atol=1e-8)


def replay(group, key):
    if group == "globe":
        result, frames = globe.simulate(*globe.CASES[key])
    elif group == "weather":
        result, frames = weather.simulate(*(weather.CASES | weather_refine.CASES)[key])
    elif group == "limits":
        _, horizontal, layers = key.split("_")
        n, nz = int(horizontal), int(layers)
        if (n, nz) not in cloud_limits.CASES:
            raise ValueError(key)
        grid = dict(DZ=8000. / nz, VERTICAL=nz)
        simulate = bind(weather.simulate, exchange=bind(weather.exchange, **grid), **grid)
        result, _ = simulate(n, 2., 120, True)
        result["nz"] = nz
    elif group == "plasma":
        result = plasma.simulate(*plasma.CASES[key])
    elif group == "linked":
        result = linked.simulate(*linked.CASES[key])
    else:
        raise ValueError(group)
    if group in ("weather", "globe"):
        with np.load(ROOT / group / (key + ".npz")) as stored:
            np.testing.assert_allclose(frames, stored["frames"], rtol=1e-6, atol=1e-6)
    compare(result, audit.read(f"{group}/{key}.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*", help="For example globe/inverse or weather/base")
    args = parser.parse_args()
    with redirect_stdout(StringIO()):
        for name, run in (("constraints", constraints.run), ("bandwidth", bandwidth.run),
                          ("medium", medium.run), ("longwave", infrared.compare)):
            compare(run(), audit.read(name + ".json"))
    print("Recomputed material constraints, ray paths and longwave fluxes")
    for case in args.cases:
        replay(*case.split("/"))
        print("Recomputed", case)

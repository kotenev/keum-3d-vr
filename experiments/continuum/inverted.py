"""Path-only control under inversion. Hold local elevation and incident flux fixed."""
import argparse
from functools import lru_cache
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from . import ROOT, joint, projection, save, sha
from .joint import bind

PLAN = ROOT / "inverted.json"
RADIUS = 6371000.


@lru_cache(maxsize=1)
def paths(edges, elevation):
    if not 0 < elevation <= 90:
        raise ValueError("Daylight only")
    z = np.asarray(edges)
    if z[0] < 0 or z[-1] >= RADIUS or np.any(np.diff(z) <= 0):
        raise ValueError("Invalid altitude")
    sample = z[:-1, None] + np.diff(z)[:, None] * np.linspace(0, 1, 4)
    start = sample.reshape(-1, 1)
    # n*r*sin(zenith) is conserved. Integrate ds/dh along the inward branch.
    if elevation == 90:
        return np.diff(np.maximum(start, z), axis=1)
    factor = np.cos(np.deg2rad(elevation)) / (RADIUS - start)
    angle = np.arcsin(factor * (RADIUS - np.maximum(start, z)))
    return -np.diff(angle, axis=1) / factor


def design():
    return dict(projection.design(), levels=[3, 4, 5, 6], radius_m=RADIUS,
                driver=sha(Path(__file__).read_bytes()),
                changed="Replace direct optical-depth paths only, k=1. Compare at equal local 35 degrees and flux. "
                        "Keep plane-parallel diffuse field, no focusing or dispersion. Same L=3..6 gate.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "inverted")
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    if not PLAN.exists():
        save(PLAN, design())
    if json.loads(PLAN.read_bytes()) != design():
        raise ValueError("Stale design")
    adapter = SimpleNamespace(split=joint.split, flux=bind(joint.flux, paths=paths))
    run = bind(projection.run, PLAN=PLAN, joint=adapter, design=design)
    for level in design()["levels"]:
        run(level, args.workers, args.folder)

"""Refine each transport wavelength interval, preserving both sides of jumps."""
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace
import argparse
from pathlib import Path

import numpy as np
from .adaptive import DEFAULT, bind, fast_state, midpoint, model


def refine(w, factor):
    if factor not in (1, 2, 4, 8):
        raise ValueError(factor)
    out = np.asarray(w)
    for _ in range(factor.bit_length()-1):
        gap = np.diff(out)
        middle = out[:-1]+gap/2
        # The nextafter markers are adjacent floats. Never introduce
        # coincident wavelengths or displace a protected discontinuity.
        out = np.sort(np.r_[out, middle[(middle > out[:-1]) & (middle < out[1:])]])
    return out


def run(args):
    folder, factor = args
    path = folder / f"nested_{factor}.json"
    code = model.sha(Path(__file__).read_bytes())
    if path.exists():
        return

    class Refined(model.AlignedExperiment):
        def grids(self):
            z, w = super().grids()
            return z, refine(w, factor)

    p = midpoint.plan()["tasks"]["mid_n4"]
    local = SimpleNamespace(AlignedExperiment=Refined, canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=fast_state))
    fields = bind(midpoint.simulate, model=local)(p)
    w = refine(model.AlignedExperiment.from_dict(p).grids()[1], factor)
    model.require(model.canonical(w.tolist()) == fields["wavelengths_sha256"], "Unexpected grid")
    fields.update(refinement=factor, nodes=len(w))
    model.require(code == model.sha(Path(__file__).read_bytes()), "Changed code")
    model.write_new(path, dict(code=code, sha256=model.canonical(fields), fields=fields))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=DEFAULT)
    args = parser.parse_args()
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(run, [(args.folder, r) for r in (8, 4, 2)]))

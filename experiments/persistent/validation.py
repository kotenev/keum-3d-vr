"""Independent fixed-light box comparisons and the previous climate algorithm."""
import argparse
from pathlib import Path
import numpy as np
from experiments.dynamo import multiscale
from . import ROOT, save
from .model import PHOTO, NAMES, GASES, kinetics, atmosphere, spectral, box
from .run import YEAR


def column_rates(z, t, air, state, stride=12, mu=.5, scale=.5):
    """NumPy oracle for direct solar attenuation in a column."""
    table, solar, ids = spectral(stride)
    assert tuple(NAMES[i] for i in ids) == GASES
    lo = ((t-160)/2).astype(int)
    data = table[lo]+((t-160)/2-lo)[:, None, None]*(table[lo+1]-table[lo])
    opacity = air[:, None]*solar[:, 1]+np.einsum("zwi,zi->zw", data[:, :, :12], state[:, ids])
    tau = opacity*np.diff(z)[:, None]/mu
    incident = scale*np.exp(-np.vstack((tau[:0:-1].cumsum(axis=0)[::-1], np.zeros(len(solar)))))
    mean = -np.expm1(-tau)/tau
    return np.einsum("zw,zwi->zi", incident*mean, data[:, :, 12:])


def bdf():
    z, t, air, state = atmosphere(20)
    j = column_rates(z, t, air, state)
    ix = [2, 8, 12, 16, 18]
    start = dict(zip(NAMES, state[ix].T))
    duration = YEAR/24
    reference = kinetics.advance(start, t[ix], dict(zip(PHOTO, j[ix].T)), duration)
    ref = np.stack([reference[k] for k in NAMES], axis=1)
    results = []
    for steps in (1, 4, 16, 64, 256):
        y = state[ix]
        for _ in range(steps):
            y = np.stack([box(t[k], j[k], row, duration/steps) for k, row in zip(ix, y)])
        results.append(dict(substeps=steps, ozone_relative=(y[:, 5]/ref[:, 5]-1).tolist(),
                            worst_mole_fraction=float(np.max(abs(y-ref)/air[ix, None]))))
    return dict(altitudes_m=((z[ix]+z[np.array(ix)+1])/2).tolist(), seconds=duration, errors=results)


def validate(folder):
    baseline, data = multiscale.simulate(4, 24)
    history = data["history"]
    with np.load(folder/"t24/annual.npz") as a:
        delta = np.max(abs(a["history"][:, :, 2]-history[0, :, 0]))
    if delta >= 1.e-7:
        raise ArithmeticError("Passive climate mismatch")
    save(folder/"checks.json", dict(bdf=bdf(), passive_difference_K=delta, old=baseline,
                                    old_feedback_K=(history[1, :, 0]-history[0, :, 0]).tolist()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    validate(parser.parse_args().folder)

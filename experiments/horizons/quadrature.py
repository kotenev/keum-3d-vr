"""Subtract a spatial control function with known integral, retaining the original estimates."""
from pathlib import Path
import argparse
import numpy as np
from scipy.interpolate import PchipInterpolator
from experiments.coupled.audit import diagnostic
from . import ROOT, read, save
from .sphere import Shell, KINDS, LEVELS
from .climate import Q
from .rings import LEVELS as RINGS

FIELDS = ("loss_m2", "olr", "electrons_m2", "rainout")


def control(kind, stride):
    data = read(kind+"_rings.json")
    x = np.asarray(data["points"])[:, 0]
    y = np.asarray(data["values"])
    cut = RINGS[-1]//4+1
    pieces = [PchipInterpolator(x[sl], y[sl]) for sl in (slice(0, cut, stride), slice(cut, None, stride))]
    integral = sum(.5*p.integrate(p.x[0], p.x[-1]) for p in pieces)
    return pieces, integral


def sampled(pieces, n, shift=0.):
    grid = Shell(n)
    x = np.cos(grid.lat)*np.cos(grid.lon+shift*grid.d)
    day = x > pieces[0].x[-1]
    field = np.zeros((*x.shape, len(FIELDS)))
    for p, mask in zip(pieces, (~day, day)):
        field[mask] = p(x[mask])
    return grid.mean(field.transpose(2, 0, 1))


def evaluate(stride):
    rows = read("report.json")["rows"]
    corrected, shifts, checks = {}, {}, {}
    for kind in KINDS:
        pieces, integral = control(kind, stride)
        raw = np.array([[row[f] for f in FIELDS] for row in rows[kind]])
        values = raw+integral-np.array([sampled(pieces, n) for n in LEVELS])
        corrected[kind] = values
        checks[kind] = {k: diagnostic(LEVELS, v) for k, v in zip(FIELDS, values.T)}
        # Sensitivity of the control alone to the placement of the terminator.
        offsets = np.stack([sampled(pieces, LEVELS[-1], s) for s in np.arange(32)/32])
        shifts[kind] = (np.ptp(offsets, axis=0)/integral).tolist()
    effect = corrected["inverse"][:, 0]/corrected["outside"][:, 0]-1
    return dict(nodes_per_day=RINGS[-1]//stride+1, diagnostics=checks,
                relative_loss=effect.tolist(), relative_range_of_shifted_control=shifts)


def report():
    return [evaluate(step) for step in (4, 2, 1)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    save(parser.parse_args().folder/"quadrature.json", report())

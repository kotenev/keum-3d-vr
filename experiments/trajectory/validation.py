"""Cross-check fluxes and challenge the live state on both sides of the forcing switch."""
from pathlib import Path
import argparse
from copy import copy
import numpy as np
from experiments.persistent import save, sha
from experiments.persistent.benchmark import outgoing
from experiments.persistent.run import Planet, THETA, DU
from . import ROOT
from .run import Recorder
from .optics import flux


def restore(folder, workers):
    p = Planet(4, 48, 20, 12, workers, rain=True, detailed=True)
    with np.load(folder/"100.npz") as snap:
        p.restore(snap)
    return p


def check_transfer(p):
    c = p.chem
    ground = (p.t+THETA*(p.t-p.prev))[[0, 1, 3, 4]]+273.15
    a = np.full_like(ground, .29)
    mu, scale = p.mu[0], p.scale[0]
    native = flux(c, ground, a, mu, scale)
    expected = np.empty_like(native)
    for k in range(4):
        for j in range(c.cells):
            g = ground[k | 1, j]
            t = c.t+np.exp(-c.z[:-1]/6500.)*(g-2.-c.t[0])
            y = c.state[k, j]
            expected[k, j, 1] = outgoing(c, t, g, y, y[:, 5])
            v = (t-160)/2
            lo = v.astype(int)
            data = c.spec[lo]+(v-lo)[:, None, None]*(c.spec[lo+1]-c.spec[lo])
            ext = c.air[:, None]*c.solar[:, 1]+np.einsum("zi,zwi->zw", y[:, c.ids], data[:, :, :12])
            transmission = np.exp(-(c.dz @ ext)*(1./mu[k, j]+1.66))
            expected[k, j, 0] = a[k, j]*mu[k, j]*scale[k, j]*(transmission @ c.solar[:, 0])
    diff = np.max(abs(native-expected), axis=(0, 1))
    if not diff.max() < 1.e-9:
        raise ArithmeticError("Paired radiation mismatch")
    return diff.tolist()


def attribute_water(p):
    """Split the first flux after switch-off, sharing the nonlinear interaction equally."""
    ground = (p.t+THETA*(p.t-p.prev))[[0, 1, 3, 4]]+273.15
    a = p.bare+(.60-p.bare)*(.5-.5*np.tanh((ground-263.15)/3.))
    c = copy(p.chem)
    c.state = p.chem.state.copy()

    def evaluate():
        values = flux(c, ground, a, p.mu[0], p.scale[0])
        return np.einsum("i,cij->cj", p.weights, values[::2]-values[1::2])

    full = evaluate()
    c.state[::2, :, :, 12] = c.state[1::2, :, :, 12]
    others = evaluate()
    c.state[::2] = c.state[1::2]
    c.state[::2, :, :, 12] = p.chem.state[::2, :, :, 12]
    alone = evaluate()
    water = .5*(alone+full-others)
    return dict(full=full.tolist(), water=water.tolist(), other=(full-water).tolist(),
                interaction=(full-alone-others).tolist())


def challenge(folder, workers=4):
    p = restore(folder, workers)
    error = check_transfer(p)
    split = attribute_water(p)
    reference = Recorder(p, "mixture")
    p.chem = reference
    baseline = p.year()[0]
    with np.load(folder/"steps.npz") as data:
        if np.asarray(reference.hashes, dtype="S32").tobytes() != data["hashes"][4800:4848].tobytes():
            raise ArithmeticError("Chemical states differ across the restart")
    # Transfer oxygen between O3 and O2 in just the warmed inverse branch.
    # This tests chemical memory without changing total atomic oxygen.
    q = restore(folder, workers)
    state = q.chem.state[1]
    converted = .1*state[:, :, 5]
    state[:, :, 5] -= converted
    state[:, :, 3] += 1.5*converted
    changed = Recorder(q, "mixture")
    q.chem = changed
    alternate = q.year()[0]
    np.testing.assert_array_equal(alternate[1], baseline[1])
    np.testing.assert_array_equal(q.chem.state[[0, 2, 3]], p.chem.state[[0, 2, 3]])
    if np.array_equal(q.chem.state[1], p.chem.state[1]) or alternate[0, 1] == baseline[0, 1]:
        raise ArithmeticError("Composition perturbation did not propagate")
    return dict(split_W_m2=split, checkpoint=sha((folder/"100.npz").read_bytes()), max_absolute_W_m2=error,
                replayed_steps=48, converted_DU=q.weights @ converted @ q.chem.dz/DU,
                first_flux_change_W_m2=(changed.signals[0][0, 0]-reference.signals[0][0, 0]).tolist(),
                annual_change_K=alternate[0, 1]-baseline[0, 1],
                annual_change_DU=alternate[0, 7]-baseline[0, 7], atom_drift=q.drift)


def replay(folder, repeat):
    for name in ("300", "annual", "steps"):
        with np.load(folder/(name+".npz")) as a, np.load(repeat/(name+".npz")) as b:
            if set(a) != set(b):
                raise ValueError("Missing arrays")
            for key, x in a.items():
                if name == "annual" and key not in ("initial", "z"):
                    x = x[200:]
                if name == "steps":
                    x = x[9600:]
                if x.shape != b[key].shape or x.dtype != b[key].dtype or x.tobytes() != b[key].tobytes():
                    raise ArithmeticError(f"Restart mismatch in {name}/{key}")
    return dict(replayed_years=100, replayed_steps=4800, snapshot=sha((repeat/"300.npz").read_bytes()),
                source=sha((folder/"200.npz").read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repeat", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    folder = args.root/"m48"
    save(args.root/"validation.json", dict(challenge=challenge(folder), restart=replay(folder, args.repeat)))

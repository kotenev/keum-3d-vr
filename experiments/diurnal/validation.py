"""Numerical controls independent of the paired ozone contrast."""
import argparse
from pathlib import Path
import numpy as np
from experiments.continuum.globe import Shell
from experiments.persistent import save
from . import ROOT, ions


def compare():
    u = ions.u
    p = ions.Plasma(Shell(4), 1)
    y = p.y[:1].copy()
    primary, _ = ions.euv(y, np.array([.5]), np.array([1.]))
    rad = u.ion.euv_photoionization(u.EDGES, u.initial(), 60., incident_photons_m2_s_per_bin=u.SUN)
    j = rad["photoionization_s1"]
    ref = np.stack([j[k] for k in u.ion.ABSORBERS], axis=1)
    np.testing.assert_allclose(primary[0], ref, rtol=1.e-10, atol=1.e-28)
    # Primary ions only, without transport, to isolate kinetic integration.
    result = u.ion.integrate_ionosphere(u.initial(), u.T, u.TI, u.TE, j, 600., temperature_policy="clip")
    cells = result["concentrations_m3"]
    expected = np.stack([cells[k] for k in ions.IONS[7:]], axis=1)
    errors = []
    for steps in (1, 4, 16, 64, 256):
        trial = y.copy()
        for _ in range(steps):
            ions.react(trial, primary, 600./steps, 1)
        rel = (u.DZ @ abs(trial[0, :, 7:]-expected))/(u.DZ @ expected)
        errors.append(dict(steps=steps, relative_L1=rel.tolist()))
    return dict(species=list(ions.IONS[7:]), max_rate_difference_s1=abs(primary[0]-ref).max(), errors=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    save(parser.parse_args().root/"kinetics.json", compare())

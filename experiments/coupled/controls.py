"""One-factor-at-a-time initial diagnostics and independent chemistry reference."""
import argparse
from pathlib import Path
import numpy as np
from experiments.continuum import joint, linked, projection
from . import column, kinetics, light, ROOT, save


def probe():
    config, base, seed, *_ = joint.instant.initial(2)
    z = joint.split(np.unique(np.r_[base, np.arange(0., 8001., 400.)]), 3)
    t, air, x = column.atmosphere(z)
    dz = np.diff(z)
    liquid, ice = linked.paths(z)
    response = []
    summary = {}
    for level in range(2, 8):
        waves = joint.split(seed, level)
        spec = light.Spectrum(waves)
        for angles in (range(4, 13) if level == 3 else [5]):
            rates, net, _ = spec.short(config, z, t, air, x, liquid, ice,
                                       np.sin(np.deg2rad(35)), {}, angles, 5)
            if level == 3 and angles == 5:
                ix = np.linspace(0, len(t)-1, 21).astype(int)
                states = {k: v[ix] for k, v in x.items()}
                j = {k: v[ix] for k, v in rates.items()}
                reference = joint.chemistry.integrate_chemistry(
                    states, t[ix], j, 5., temperature_policy="clip", rtol=2e-10)["concentrations_m3"]
                actual = kinetics.advance(states, t[ix], j, 5.)
                summary["species_relative_l1"] = {
                    k: float(abs(actual[k]-v).sum()/max(abs(v).sum(), 1.e-30)) for k, v in reference.items()}
                exact, _ = projection.project(waves, t[ix])
                flux = np.broadcast_to(np.linspace(.05, 2., len(waves)), (len(ix), len(waves)))
                approx = spec.rates(t[ix], flux)
                summary["action_error"] = {
                    k: float(np.max(abs(approx[k]/np.einsum("ij,ij->i", flux, v)-1)))
                    for k, v in exact.items()}
            row = dict(level=level, order=angles, sw_ground=net[0])
            for gas in ("O2", "O3"):
                gross = x[gas]*sum(rates[k] for k, s in joint.photodata.PHOTOLYSIS_CHANNELS.items() if s == gas)
                row[gas] = np.histogram(z[:-1], bins=[0, 30000, 40000, 50000, 70000, 100000],
                                        weights=gross*dz)[0].tolist()
            print(level, angles, row["O3"][2], row["O2"][2], flush=True)
            response.append(row)
    summary["initial"] = response
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    save(parser.parse_args().folder / "controls.json", probe())

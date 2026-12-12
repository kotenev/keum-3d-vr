"""Close the nominal solar budget with a grey band beyond the photolysis grid."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from experiments.ozone.adaptive import bind
from . import energy
from .acquire import ROOT, sha

CASES = {"transparent": (35., 0.), "medium": (35., .2), "opaque": (35., .6),
         "orbit_floor": (70.4798691146911, .2)}
NOMINAL = 1361.


def band(incoming, mu, tau, albedo):
    """Beer attenuation and Lambertian surface reflection integrated over a hemisphere."""
    if not (incoming > 0 and 0 < mu <= 1 and 0 <= albedo <= 1 and np.all(tau >= 0)):
        raise ValueError("Invalid grey solar band")
    above = np.r_[np.cumsum(tau[::-1])[::-1], 0.]
    down = incoming*mu*np.exp(-above/mu)
    x, w = np.polynomial.legendre.leggauss(12)
    out = .5*(x+1)
    below = np.r_[0., np.cumsum(tau)]
    up = down[0]*albedo*(np.exp(-below[:, None]/out)@(out*w))
    return down-up


def simulate(elevation, opacity):
    c, z, w, temp, air, state = energy.instant.initial(2)
    c = SimpleNamespace(**dict(vars(c), solar_elevation_deg=elevation))
    solar = np.asarray(energy.photodata.solar_spectrum(w)["solar_irradiance_W_m2_nm"])
    missing = NOMINAL-solar@energy.coupled.spectral_weights(w)
    water = state["H2O"]*np.diff(z)
    tau = opacity*water/water.sum()
    mu = np.sin(np.radians(elevation))
    extra = band(missing, mu, tau, c.surface_albedo)

    def combined(t, surface, depth):
        return energy.longwave(t, surface, depth)+extra

    def initial(count):
        if count != 2:
            raise ValueError(count)
        return c, z, w, temp, air, state

    solver = bind(energy.simulate, longwave=combined, instant=SimpleNamespace(initial=initial))
    fields = solver(5., 1.5, 450.)
    for record in fields["history"]:
        f = record["flux_W_m2"]
        f["net_long"] -= extra[-1]
        f["net_extra_solar"] = extra[-1]
    fields.update(nominal_W_m2=NOMINAL, residual_band_W_m2=missing, band_tau=opacity,
                  elevation_deg=elevation, net_extra_ground_W_m2=extra[0],
                  net_extra_atmosphere_W_m2=extra[-1]-extra[0])
    return fields


def run(task):
    directory, name = task
    fields = simulate(*CASES[name])
    energy.model.write_new(directory/f"{name}.json", dict(fields=fields, sha256=energy.model.canonical(fields),
                    table=sha(energy.TABLE.read_bytes()), code=sha(Path(__file__).read_bytes()),
                    upstream=sha(Path(energy.__file__).read_bytes())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"broadband")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, k) for k in CASES]))

"""Conservative characteristic translation of ice and rain on uniform low layers."""

from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.closure.cloud import Coherent, equivalent
from experiments.closure.fast import absorption_flux, optics
from experiments.continuum import infrared
from experiments.continuum.weather import CP, LF, LV
from experiments.diurnal.moist import WATER, capacity
from experiments.persistent.model import NAMES
from experiments.seasonal import cloud
from experiments.seasonal.mesh import KINDS
from experiments.trajectory.run import archive
from experiments.validation.vertical import refine

from . import ROOT

FOLDER = ROOT / "fall"
CASES = [(z, 900) for z in (80, 160, 320, 640)] + [(80, 450), (160, 450)]


def translate(x, courant):
    """Integrate a limited piecewise linear mass density downwards; open bottom."""
    if not np.isfinite(courant) or courant < 0 or x.min() < 0:
        raise ValueError("Invalid fall")
    n = x.shape[1]
    k = min(n, int(courant))
    f = courant - k if k < n else 0.0
    slope = np.zeros_like(x)
    a = np.diff(x, axis=1)
    slope[:, 1:-1] = (
        0.5 * (np.sign(a[:, 1:]) + np.sign(a[:, :-1])) * np.minimum(abs(a[:, 1:]), abs(a[:, :-1]))
    )
    # Fraction entering the next lower cell after translation by k whole cells.
    outgoing = f * (x - 0.5 * (1 - f) * slope)
    lower = x[:, :k].sum(1)
    result = np.zeros_like(x)
    if k < n:
        lower += outgoing[:, k]
        result[:, : n - k] = x[:, k:] - outgoing[:, k:]
        result[:, : n - k - 1] += outgoing[:, k + 1 :]
    return result, lower


def adjust(p, dt):
    k = 6 * (len(p.dz) // 20)
    liquid, ice, rain = p.water[:, :, :k]
    temp = p.t[:, :k]
    dz, mass = p.dz[:k], p.mass[:k]
    if not np.all(dz == dz[0]):
        raise ValueError("Uniform sedimentation mesh required")
    gas = p.gas[:, :k, 12] * WATER * dz
    sat, _ = capacity(temp, dz)
    back = np.minimum(rain, np.maximum(sat - gas, 0.0)) * (-np.expm1(-dt / 600.0))
    gas += back
    rain -= back
    temp -= LV * back / (mass * CP)
    temp[:], gas, liquid[:], ice[:], f = cloud.equilibrium(
        temp, gas, liquid, ice, dz, mass * CP, p.width
    )
    p.gas[:, :k, 12] = gas / (WATER * dz)
    p.cover[:, :k] = f
    # Match the legacy collision cadence to isolate transport differences.
    steps = int(np.ceil(dt * 5 / (0.75 * dz.min())))
    h = dt / steps
    fallout = np.zeros_like(p.store)
    for _ in range(steps):
        formed = cloud.collide(liquid, rain, mass, f, p.number, h)
        liquid -= formed
        rain += formed
        for field, speed in ((ice, 0.35), (rain, 5.0)):
            field[:], removed = translate(field, h * speed / dz[0])
            fallout += removed
            if field is ice:
                p.ground -= LF * removed / p.heat
    p.store += fallout
    return fallout


class Plume(Coherent):
    def phases(self, model, dt):
        if model is not self or dt % self.interval:
            raise ValueError("Invalid microphysical clock")
        rain = np.zeros_like(self.ground)
        for _ in range(int(dt / self.interval)):
            rain += adjust(self, self.interval)
        return rain

    def transfer(self, mu, cloudy):
        if not cloudy:
            raise ValueError("Cloudy trial required")
        radius, f = cloud.sizes(self)
        r = len(self.dz) // 20
        k = 6 * r
        liq, ice, rain = self.water
        raw = 1.5 * (0.15 * liq / (1000 * radius * 1e-6) + 0.25 * ice / (917 * 47.5e-6))
        # Advected condensate can cross the top of the phase-change region.
        # Treat cloud water without diagnosed cover as overcast there.
        f = np.where((f == 0) & (raw > 0), 1.0, f)
        sw = raw.copy()
        sw[:, :k] = equivalent(raw[:, :k, None], f[:, :k], r, 2 * mu)[:, :, 0]
        sw += 0.15 * rain / (1000 * 0.5e-3)
        n = np.count_nonzero(self.pressure >= infrared.load("gas")["press_ref"][-1])
        if n < k:
            raise ValueError("Clouds outside modeled region")
        out = []
        for lo in range(0, len(self.t), 64):
            block = slice(lo, lo + 64)

            def flat(a, block=block):
                return a[block, :n].T.ravel()

            t = self.t[block, :n].T
            nc = t.shape[1]
            dry = np.repeat(self.air[:n], nc) - flat(self.gas[..., 12])
            mix = {
                s.lower(): flat(self.gas[..., NAMES.index(s)]) / dry
                for s in ("H2O", "O3", "N2O", "CO2", "N2", "O2", "NO2")
            }
            mix.update(ch4=1.9e-6, co=1.0e-7)
            tau, frac = optics(
                np.repeat(self.pressure[:n], nc),
                t.ravel(),
                dry * np.repeat(self.dz[:n], nc) * 1.0e-4,
                mix,
            )
            raw = cloud.absorption(*(x[block, :k].ravel() for x in (liq, ice, radius)), np.ones(nc * k))
            tau = tau.reshape(n, nc, -1)
            tau[:k] += equivalent(raw.reshape(nc, k, -1), f[block, :k], r).transpose(1, 0, 2)
            if np.any(self.water[:2, block, k:n]):
                above = cloud.absorption(*(x[block, k:n].ravel() for x in (liq, ice, radius, f)))
                tau[k:] += above.reshape(nc, n - k, -1).transpose(1, 0, 2)
            out.append(absorption_flux(tau, frac.reshape(n, nc, -1), t, self.ground[block], self.order))
        lw = np.pad(np.vstack(out), ((0, 0), (0, len(self.dz) - n)), mode="edge")
        self.long_toa = lw[:, -1]
        return sw, lw


def run(task, model=Plume, folder=FOLDER):
    (z, dt), kind = task
    p = model(kind, workers=2, case="humid", face_height=True)
    refine(p, z)
    rows, maps, profiles = [], [], []
    for i in range(86400 // dt):
        row, m = p.step(dt)
        rows.append(row + [p.t.min(), p.t.max(), p.weights @ p.long_toa])
        if (i + 1) * dt % 900 == 0:
            maps.append(np.stack([m[0], m[5] + m[6], m[8], p.long_toa]))
            profiles.append(p.water.reshape(3, 32, 20, z // 20).sum(-1))
    key = f"{z}-{dt}-{kind}"
    archive(folder, key, rows=rows, maps=maps, profiles=profiles, weights=p.weights)
    print(key, rows[-1][7], np.mean(np.asarray(rows)[:, 9]), flush=True)


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=False)
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(c, k) for c in CASES for k in KINDS]))

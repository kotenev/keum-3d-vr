"""Climate-driven 3D windows with wind dynamo and paired ozone radiative kernels."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from experiments.continuum.joint import bind
from experiments.coupled import tiles, upper, planet, replay_pairs
from experiments.horizons import ROOT as PREVIOUS
from experiments.horizons.audit import overlap
from experiments.horizons.sphere import DAY, Shell
from . import ROOT, electric, sha, save

SOURCE = PREVIOUS/"season_72.npz"
KINDS = ("inverse", "outside")


def surface(n, kind, month):
    """Conservative remap accounting for NOAA's half-cell offset in longitude."""
    with np.load(SOURCE) as src:
        climate = src["monthly"][month-1, :, :, ("outside", "inverse").index(kind)]
    y = overlap(np.sin(np.linspace(-np.pi/2, np.pi/2, n+1)),
                np.sin(np.linspace(-np.pi/2, np.pi/2, 73)))
    x = overlap(np.linspace(-180., 180., 2*n+1), np.arange(-181.25, 182., 2.5))
    shifted = np.roll(climate, 72, axis=1)
    return 273.15+y @ np.column_stack((shifted, shifted[:, 0])) @ x.T


def sunlight(g, time, kind, month=3, order=16):
    """Integrate both moments over each cell, splitting analytically at sunset."""
    q = g.q if kind == "inverse" else 0.
    dec = np.arcsin(np.sin(np.deg2rad(23.4393))*np.sin((month-3)*np.pi/6))
    left = g.lon+time*2*np.pi/DAY-g.d/2
    lo = np.sin(g.lat-g.d/2)
    hi = np.sin(g.lat+g.d/2)
    nodes, weights = np.polynomial.legendre.leggauss(order)
    total = np.zeros((g.n, 2*g.n))
    direct = np.zeros_like(total)
    for v, w in zip(nodes, weights):
        s = .5*(lo+hi+v*(hi-lo))
        a = s*np.sin(dec)
        b = np.sqrt(1-s*s)*np.cos(dec)
        sunset = np.arccos(np.clip((q-a)/b, -1., 1.))
        for shift in (-2*np.pi, 0., 2*np.pi):
            x = np.maximum(left, shift-sunset)
            length = np.maximum(0., np.minimum(left+g.d, shift+sunset)-x)
            if not np.any(length):
                continue
            h = x[..., None]+.5*length[..., None]*(1+nodes)
            cos = a[..., None]+b[..., None]*np.cos(h)
            d = np.sqrt(1+q*q-2*q*cos)
            wt = w*.25*length/g.d
            direct += wt*((d**-2) @ weights)
            total += wt*((np.maximum(cos-q, 0.)/d**3) @ weights)
    mu = np.divide(total, direct, out=np.zeros_like(total), where=direct > 0)
    mu = np.where(total > 0, np.maximum(.001, mu), 0.)
    scale = np.divide(total, mu, out=np.zeros_like(total), where=mu > 0)
    return mu, scale/(4*g.mean(total))


def initial(grid, ground):
    state, ions, t, _, water, u, v = planet.initialize(grid)
    t = tiles.T0[:, None, None]+np.exp(-tiles.Z[:-1, None, None]/6500.)*(ground-2-tiles.T0[0])
    es = planet.weather.saturation_vapour_pressure(t[:8])
    rh = .82+.46*np.cos(grid.lat)*np.cos(grid.lon)
    state["H2O"][:8] = .622*rh*es/(tiles.PRESSURE[:8, None, None]-es)*tiles.RHO[:8, None, None]/tiles.WATER
    return state, ions, t, ground.copy(), water, u, v


def kernel(task):
    """Instantaneous change in net TOA radiation at fixed meteorology and illumination."""
    state, t, ground, water, mu, scale = task
    liquid, ice = water[:2]*tiles.MASS
    spec = tiles.Illumination(tiles.spectrum(), scale)
    def flux(x):
        _, sw, _ = spec.short(tiles.CONFIG, tiles.Z, t, tiles.AIR, x, liquid, ice,
                              mu if scale > 0 else .5, {}, 4, 1)
        lw = tiles.light.longwave(tiles.Z, t, tiles.AIR, x, liquid, ice, ground, 4)
        return np.array([sw[-1], lw[-1]])
    return flux(state)-flux(dict(state, O3=tiles.REF["O3"]))


def adjust(t, vapor, liquid, ice, pressure):
    # Restrict the root search interval, never clip the solution or extrapolate a fit.
    if t.max() <= 307.:
        return tiles.adjust(t, vapor, liquid, ice, pressure)
    total = vapor+liquid+ice
    lv, lf = planet.weather.LV, planet.weather.LF
    energy = tiles.CV*t+lv*vapor-lf*ice
    def trial(value):
        cold = np.clip((273.15-value)/20., 0, 1)
        sat = planet.weather.saturation_vapour_pressure
        es = (1-cold)*sat(value)+cold*sat(np.minimum(value, 273.15), "ice")
        if np.any(es >= pressure):
            raise ArithmeticError("Saturation exceeds ambient pressure")
        gas = np.minimum(total, .622*es/(pressure-es))
        frozen = (total-gas)*cold
        return gas, frozen, tiles.CV*value+lv*gas-lf*frozen-energy
    lo, hi = t-25., np.minimum(332., t+25.)
    if np.any(trial(lo)[2] > 0) or np.any(trial(hi)[2] < 0):
        raise ArithmeticError("Saturation root not bracketed")
    for _ in range(40):
        mid = .5*(lo+hi)
        first = trial(mid)[2] < 0
        lo, hi = np.where(first, mid, lo), np.where(first, hi, mid)
    gas, frozen, _ = trial(.5*(lo+hi))
    return (energy-lv*gas+lf*frozen)/tiles.CV, gas, (total-gas)-frozen, frozen


def physics(task):
    return bind(tiles.physics, phases=bind(tiles.phases, adjust=adjust))(task)


class Dynamo:
    def __init__(self, pool, n, enabled, scaled=True):
        self.scaled = scaled
        self.pool = pool
        self.g = Shell(n)
        self.grad = electric.gradients(self.g)
        self.enabled = enabled
        self.audit = []
        self.maps = []
        self.du = self.dv = 0.

    def dynamics(self, *args):
        values = planet.dynamics(*args)
        u, v = values[:2]
        self.u = .5*(u[-1]+np.roll(u[-1], 1, -1))
        self.v = .5*(v[-1]+np.roll(v[-1], 1, -2))
        return values

    def transport(self, rows, seconds):
        n = self.g.n
        def cube(key):
            return np.stack([r[1][key] for r in rows], axis=-1).reshape(-1, n, 2*n)
        rho = np.stack([cube(k) for k in upper.ion.IONS])
        bg = sum(cube(k) for k in ("O", "N2", "O2"))
        wind = (self.u+self.du, self.v+self.dv)
        y, maps, diag = electric.step(self.g, self.grad, rho, bg, wind, seconds, scaled=self.scaled)
        if self.enabled:
            # Thin upper neutral slab. Lorentz force acts on the height-integrated mass.
            mass = sum(m*(upper.DZ @ self.g.mean(cube(k))) for k, m in
                       (("O", 16), ("N2", 28), ("O2", 32)))*electric.atomic_mass
            bz = -5.e-5*np.sin(self.g.lat)
            self.du += seconds*bz*maps["Jy"]/mass
            self.dv -= seconds*bz*maps["Jx"]/mass
        else:
            y = rho
        self.audit.append(diag)
        self.maps.append(dict(maps, wind_u=wind[0], wind_v=wind[1]))
        for row, (i, j) in zip(rows, np.ndindex(n, 2*n), strict=True):
            for k, z in zip(upper.ion.IONS, y[:, :, i, j], strict=True):
                row[1][k] = z.copy()
            row[1]["e"] = sum(row[1][k] for k in upper.ion.IONS)

    def map(self, fn, tasks):
        dt = tasks[0][-2]
        self.transport(tasks, dt/2)
        if fn is not tiles.physics:
            raise ValueError("Unexpected column operator")
        results = list(self.pool.map(physics, tasks))
        self.transport(results, dt/2)
        for row in results:
            row[-1]["electrons_m2"] = upper.DZ @ row[1]["e"]
        self.last = [(r[0], r[2], r[3], r[4], t[5], t[6]) for r, t in zip(results, tasks, strict=True)]
        return results


def run(folder, pool, kind, n, month, delta, enabled=True, dt=20, scaled=True):
    driver = Dynamo(pool, n, enabled, scaled)
    ground = surface(n, kind, month)+delta
    experiment = bind(planet.simulate, initialize=lambda g: initial(g, ground), dynamics=driver.dynamics,
                      sunlight=lambda g, time, k: sunlight(g, time, k, month))
    record, fields = experiment(kind, n, float(dt), True, driver)
    fields["initial_ground"] = ground
    fields["ozone_forcing"] = np.array(list(pool.map(kernel, driver.last))).reshape(n, 2*n, 2)
    for k in driver.maps[0]:
        fields["electric_"+k] = np.stack([row[k] for row in driver.maps])
    name = f"{kind}_{n}_{month}_{delta}_{int(enabled)}_{dt}"
    folder.mkdir(exist_ok=True, parents=True)
    path = folder/(name+".npz")
    with path.open("xb") as f:
        np.savez_compressed(f, **fields)
    record.update(month=month, warming=delta, transport=enabled, electric=driver.audit,
                  sha256=sha(path.read_bytes()), climate=sha(SOURCE.read_bytes()))
    save(folder/(name+".json"), record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"windows")
    parser.add_argument("--jobs", type=int, default=9)
    parser.add_argument("--levels", nargs="+", type=int, default=[4])
    parser.add_argument("--months", nargs="+", type=int, default=[3])
    parser.add_argument("--warming", nargs="+", type=int, default=[0, 4])
    parser.add_argument("--kinds", nargs="+", choices=KINDS, default=KINDS)
    parser.add_argument("--dt", type=int, choices=[10, 20], default=20)
    parser.add_argument("--first-gauge", action="store_true", help="Replay the original unscaled four-band pilot")
    parser.add_argument("--isolated", action="store_true")
    args = parser.parse_args()
    with ProcessPoolExecutor(args.jobs, initializer=replay_pairs.initialize) as pool:
        for n in args.levels:
            for month in args.months:
                for delta in args.warming:
                    for case in args.kinds:
                        run(args.folder, pool, case, n, month, delta, not args.isolated, args.dt, not args.first_gauge)

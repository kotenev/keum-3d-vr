"""Simultaneous online chemistry, two-reservoir climate and control twins."""
import argparse
from pathlib import Path
import numpy as np
from scipy.constants import Boltzmann
from scipy.sparse import diags
from labs.concave.advanced.dynamics import saturation_vapour_pressure
from scipy.sparse.linalg import splu
from experiments.horizons import seasons
from experiments.horizons.climate import YEAR, A, B, EXCHANGE, CD, Q
from . import sha, save
from .model import Chemistry, MECH, NAMES

KINDS = ("inverse", "outside")
DU = 2.687e20
THETA = .55
LABELS = ["control_C", "warming_K", "passive_K", "feedback_K", "SW_W_m2", "LW_W_m2",
          "control_DU", "forced_DU", "ocean_anomaly_K"]


def sunlight(n, steps, weights):
    x = np.sin((np.arange(n)+.5)*np.pi/n-np.pi/2)
    phase = 2*np.pi*((np.arange(steps)+.5)/steps-79.5/365.2422)
    s = np.sin(np.deg2rad(23.4393))*np.sin(phase[:, None, None])
    a, b = s*x, np.sqrt((1-s*s)*(1-x*x))
    q = np.array([Q, 0.])[None, :, None]
    arc = np.arccos(np.clip((q-a)/b, -1, 1))
    direct, sun = np.zeros_like(arc), np.zeros_like(arc)
    for h, wt in zip(*np.polynomial.legendre.leggauss(48)):
        angle = a+b*np.cos(.5*(1+h)*arc)
        d = np.sqrt(1+q*q-2*q*angle)
        direct += wt*arc/(2*np.pi*d**2)
        sun += wt*arc*np.maximum(angle-q, 0.)/(2*np.pi*d**3)
    mu = np.divide(sun, direct, out=np.ones_like(sun), where=direct > 0)
    norm = 4*(np.repeat(sun, 2*n, axis=2) @ weights)
    def expand(x):
        return np.repeat(np.repeat(x, 2, axis=1), 2*n, axis=2)

    return expand(mu), expand(direct/norm[:, :, None])


def mixing(n, chem, kh, kz):
    """Backward Euler conservative diffusion of mixing ratios, no boundary flux."""
    area, lap = seasons.operator(n, kh/6371000.**2)
    horiz = np.linalg.solve(np.diag(area)+chem.dt*lap.toarray(), np.diag(area))
    air, dz = chem.air, chem.dz
    mass = air*dz
    flux = chem.dt*kz*2/(dz[1:]/air[1:]+dz[:-1]/air[:-1])
    links = np.diff(np.eye(len(air)), axis=0)
    vert = np.linalg.solve(np.diag(mass)+(links.T*flux) @ links, np.diag(mass))
    for op, w in ((horiz, area), (vert, mass)):
        np.testing.assert_allclose(w @ op, w, rtol=2.e-13)
        np.testing.assert_allclose(op.sum(1), 1., rtol=2.e-13)
        if op.min() < 0:
            raise ArithmeticError("Negative mixing")
    return horiz, vert*air[:, None]/air


def precipitate(vapor, store, temperature, dz):
    """Instant fallout and re-evaporation, in molecules/m², with a finite surface pool."""
    ice = saturation_vapour_pressure(np.minimum(temperature, 273.15), "ice")
    pressure = np.where(temperature < 273.15, ice, saturation_vapour_pressure(temperature))
    capacity = pressure/(Boltzmann*temperature)
    falling = np.zeros_like(store)
    for i in reversed(range(len(dz))):
        available = vapor[..., i]*dz[i]+falling
        if not i:
            available += store
        retained = np.minimum(available, capacity[..., i]*dz[i])
        falling = available-retained
        vapor[..., i] = retained/dz[i]
    store[:] = falling


class Planet:
    def __init__(self, n, steps, layers, stride, workers, kh=5.e4, kz=.1, rain=False, detailed=False):
        if n < 4 or steps <= 0 or steps % 12:
            raise ValueError("Invalid seasons")
        self.config = dict(n=n, steps=steps, layers=layers, stride=stride, kh=kh, kz=kz)
        if rain:
            self.config["rain"] = True
        if detailed:
            self.config["detailed"] = True
        self.store = np.zeros((4, 2*n*n))
        self.dt = YEAR/steps
        self.chem = Chemistry(n, layers, stride, self.dt, workers)
        self.horiz, self.vert = mixing(n, self.chem, kh, kz)
        area, lap = seasons.operator(n)
        self.area, self.weights = area, area/area.sum()
        self.frac = seasons.inputs(n)[0].ravel()
        self.heat = 1.5e7*self.frac+8.e7*(1-self.frac)
        self.k = EXCHANGE/(1+THETA*self.dt*EXCHANGE/CD)
        self.exchange = self.k*(1-self.frac)
        self.h = self.heat/(THETA*self.dt)
        self.solver = splu(lap+diags(area*(self.h+B+self.exchange), format="csc"))
        x = np.sin((np.arange(n)+.5)*np.pi/n-np.pi/2)
        self.bare = .29+.08*(1.5*np.repeat(x, 2*n)**2-.5)
        self.mu, self.scale = sunlight(n, steps, self.weights)
        self.sun = 1361*(self.mu*self.scale)[:, [0, 1, 1, 2, 3, 3]]
        self.t = self.prev = self.deep = np.full((6, len(area)), 14.)
        self.step = 0
        self.worst = self.drift = 0.
        self.initial = self.inventory() @ MECH.element_matrix[:4].T

    def inventory(self):
        return np.einsum("i,z,cizs->cs", self.weights, self.chem.dz, self.chem.state)

    def spinup(self):
        for j in range(250):
            start, bottom, prior = self.t, self.deep, self.prev
            net, *_ = self.year(False)
            drift = max(abs(x-y).max() for x, y in zip((self.t, self.deep, self.prev), (start, bottom, prior)))
            if drift < 1.e-8 and np.max(abs(net)) < 1.e-7:
                return j+1
            self.deep = bottom+(self.deep-bottom)/(-np.expm1(self.config["steps"]*np.log1p(-self.dt*self.k/CD)))
        raise ArithmeticError("Periodic iteration")

    def year(self, active=True):
        old, bottom = self.t, self.deep
        steps, c = self.config["steps"], self.chem
        forcing = np.array([0., 4., 4.]*2)[:, None] if active and self.step < 100*steps else 0.
        total, temp = np.zeros_like(old), np.zeros_like(old)
        profile = np.zeros((4, len(c.t)))
        diagnostics = np.zeros((4, 4))
        rain = self.config.get("rain", False)
        for i, sun in enumerate(self.sun):
            estimate = self.t+THETA*(self.t-self.prev)
            ice = .5-.5*np.tanh((estimate+10.)/3.)
            albedo = self.bare+(.60-self.bare)*ice
            heating = sun*(1-albedo)-A+forcing
            if active:
                ix = [0, 1, 3, 4]
                stats = c.update(estimate[ix]+273.15, albedo[ix], self.mu[i], self.scale[i],
                                 detailed=self.config.get("detailed", False))
                heating[ix] += stats[:, :, :2].sum(-1)
                diagnostics[:, :2] += np.einsum("i,cij->cj", self.weights, stats[:, :, :2])
                diagnostics[:, 2:] += stats[:, :, 2:].sum(1)
                y = self.vert @ c.state
                c.state[:] = (self.horiz @ y.reshape(4, c.cells, -1)).reshape(y.shape)
                if rain:
                    temp_air = c.t+np.exp(-c.z[:-1]/6500.)*(estimate[ix, :, None]+271.15-c.t[0])
                    precipitate(c.state[..., 12], self.store, temp_air, c.dz)
                profile += np.einsum("i,ciz->cz", self.weights, c.state[:, :, :, 5])
                self.step += 1
            mid = self.solver.solve((self.area*(heating+self.h*self.t+self.exchange*self.deep)).T).T
            self.prev, self.t = self.t, self.t+(mid-self.t)/THETA
            self.deep = self.deep+self.dt*self.k/CD*(mid-self.deep)
            temp += mid
            total += heating-B*mid
        net = total @ self.weights/steps
        storage = (self.heat*(self.t-old)+CD*(1-self.frac)*(self.deep-bottom)) @ self.weights/YEAR
        residual = np.max(abs(storage-net))
        self.worst = max(self.worst, residual)
        if not (residual < 1.e-8 and np.max(abs(self.t)) < 100):
            raise ArithmeticError("Climate closure")
        if not active:
            return net, None
        inventory = self.inventory()
        combined = inventory.copy()
        combined[:, 12] += self.store @ self.weights
        drift = abs((combined @ MECH.element_matrix[:4].T)/self.initial-1)
        if not (drift.max() < 1.e-6 and np.isfinite(inventory).all()):
            raise ArithmeticError(f"Element drift {drift.max()}")
        self.drift = max(self.drift, drift.max())
        a, b, d = (temp @ self.weights/steps).reshape(2, 3).T
        profile /= steps
        oz = profile @ c.dz/DU
        sw, lw = diagnostics[1::2, :2].T/steps
        ocean = (self.deep[1::3]-self.deep[::3]) @ (self.weights*(1-self.frac))/(self.weights @ (1-self.frac))
        row = np.stack((a, b-a, d-a, b-d, sw, lw, oz[::2], oz[1::2], ocean), axis=1)
        return row, profile, inventory, drift, diagnostics[:, 2:], net, self.store @ self.weights

    def snapshot(self):
        return dict(t=self.t, prev=self.prev, deep=self.deep, state=self.chem.state, step=self.step,
                    **self.config, **({"store": self.store} if self.config.get("rain") else {}))

    def restore(self, data):
        if not np.issubdtype(np.asarray(data["step"]).dtype, np.integer) or data["step"] < 0:
            raise ValueError("Invalid step")
        if (any(data[k] != v for k, v in self.config.items()) or data["step"] % self.config["steps"]
                or bool(data.get("detailed", False)) != bool(self.config.get("detailed", False))
                or bool(data.get("rain", False)) != bool(self.config.get("rain", False))):
            raise ValueError("Checkpoint mismatch")
        restored = []
        for key in ["t", "prev", "deep", "state"]+(["store"] if self.config.get("rain") else []):
            target = self.chem if key == "state" else self
            value = np.array(data[key], dtype=float, order="C")
            if value.shape != getattr(target, key).shape or not np.isfinite(value).all() or (
                    key in ("state", "store") and value.min() < 0):
                raise ValueError("Invalid state")
            restored.append((target, key, value))
        for target, key, value in restored:
            setattr(target, key, value)
        self.step = int(data["step"])


def simulate(folder, years=300, restart=None, **options):
    planet = Planet(**options)
    if restart:
        with np.load(restart) as data:
            planet.restore(data)
        spin = 0
    else:
        spin = planet.spinup()
    start = planet.step//options["steps"]
    if years <= start:
        raise ValueError("Empty trajectory")
    folder.mkdir(parents=True, exist_ok=False)
    files = {}

    def archive(name, **arrays):
        path = folder/(name+".npz")
        with path.open("xb") as f:
            np.savez_compressed(f, **arrays)
        files[path.name] = sha(path.read_bytes())

    records = []
    for year in range(start+1, years+1):
        records.append(planet.year())
        if year in (1, 10, 50, 100, 101, 200, 300, years):
            print(year, records[-1][0][0].round(7), planet.drift, flush=True)
        if year in (100, years):
            archive(str(year), **planet.snapshot())
    names = ("history", "profile", "inventory", "drift", "work", "net")
    if planet.config.get("rain"):
        names += ("store",)
    archive("annual", **dict(zip(names, map(np.array, zip(*records)))), z=planet.chem.z, initial=planet.initial)
    save(folder/"run.json", dict(**planet.config, start=start, end=years, steps_done=planet.step-start*options["steps"],
                                spin=spin, worst_W_m2=planet.worst, drift=planet.drift, species=NAMES, kinds=KINDS,
                                labels=LABELS, bands=len(planet.chem.solar), ir_shape=planet.chem.opt.shape,
                                restart_sha256=sha(restart.read_bytes()) if restart else None, files=files))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--detailed", action="store_true")
    parser.add_argument("--rain", action="store_true")
    parser.add_argument("--restart", type=Path)
    for name, value in dict(n=4, steps=24, layers=20, stride=12, workers=8, years=300).items():
        parser.add_argument("--"+name, type=int, default=value)
    simulate(**vars(parser.parse_args()))

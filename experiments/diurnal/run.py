"""Common-state diurnal experiments with coupled weather, photolysis and plasma."""
import argparse
from pathlib import Path
import numpy as np
from scipy.constants import Avogadro, Boltzmann
from experiments.continuum.globe import Shell, DAY, CP
from experiments.continuum.weather import LV, LF
from experiments.coupled.tiles import WATER, MOLAR
from experiments.horizons import seasons
from experiments.horizons.audit import overlap
from experiments.persistent import save, sha, read
from experiments.persistent.model import MECH, atmosphere
from experiments.persistent.run import DU
from experiments.trajectory.run import archive
from . import SOURCE, ROOT, PREVIOUS, radiation, moist, wind, ions

CASES = ("full", "still", "no_ions", "clear", "daily", "marine", "humid", "humid_clear")
LABELS = ["O3_DU", "gas_water", "liquid", "ice", "rain", "store", "evap", "precip",
          "ground_K", "toa_W_m2", "wind_max", "CFL", "electrons_m2", "charge", "current",
          "joule_W_m2", "J_O3_s", "water_error", "energy_error", "atom_error", "upper_sink_W_m2"]


def remap(n, layers, gas, ground, store):
    """Preserve horizontal area and each old layer's column on nested height grids."""
    if n != 4:
        lat = overlap(np.sin(np.linspace(-np.pi/2, np.pi/2, n+1)), np.sin(np.linspace(-np.pi/2, np.pi/2, 5)))
        lon = overlap(np.linspace(0, 1, 2*n+1), np.linspace(0, 1, 9))
        matrix = np.kron(lat, lon)
        gas = (matrix @ gas.reshape(32, -1)).reshape(2*n*n, 20, 22)
        store, ground = matrix @ store, matrix @ ground
    if layers != 20:
        z, _, air, _ = atmosphere(layers)
        base, _, ref, _ = atmosphere(20)
        gas = (overlap(z, base) @ (gas/ref[:, None]))*air[:, None]
    return gas, ground, store


class Model:
    def __init__(self, kind, workers=4, day=0., case="full", stride=12, order=3, n=4, layers=20, scheme="static", ion_steps=1):
        if kind not in ("inverse", "outside") or n not in (4, 6, 8, 10, 12) or layers not in (20, 40) or case not in CASES or workers < 1 or stride < 1 or order < 1:
            raise ValueError("Invalid run")
        if scheme not in ("sensible", "static"):
            raise ValueError("Unknown circulation")
        if not isinstance(ion_steps, int) or ion_steps < 1:
            raise ValueError("Invalid ion substeps")
        self.ion_steps = ion_steps
        self.scheme = scheme
        self.grid = Shell(n)
        self.kind, self.day, self.case = kind, day, case
        self.workers, self.stride, self.order = workers, stride, order
        self.z, self.ref, self.air, _ = atmosphere(layers)
        self.dz = np.diff(self.z)
        self.mass = self.air*self.dz*MOLAR/Avogadro
        self.pressure = self.ref*self.air*Boltzmann
        self.weights = np.broadcast_to(self.grid.area, (n, 2*n)).flatten()
        self.weights /= self.weights.sum()
        land = seasons.inputs(n)[0].ravel()
        self.heat = 1.5e7*land+8.e7*(1-land)
        if sha(SOURCE.read_bytes()) != read("m48/run.json", PREVIOUS)["files"]["100"]:
            raise ValueError("Climate snapshot changed")
        with np.load(SOURCE) as src:
            # Same warmed profile for both geometries. No fresh gas initialization.
            self.gas = src["state"][1].copy()
            self.ground = src["t"][1]+273.15
            self.store = src["store"][1]*WATER
        self.gas, self.ground, self.store = remap(n, layers, self.gas, self.ground, self.store)
        self.t = self.ref+np.exp(-self.z[:-1]/6500.)*(self.ground[:, None]-2.-self.ref[0])
        # Two sensitivity cases with the same extra water and enthalpy.
        if case in ("marine", "humid", "humid_clear"):
            self.store += 50.*(1-land)
        if case in ("humid", "humid_clear"):
            sat, _ = moist.capacity(self.t[:, 1], self.dz[1])
            pulse = np.minimum(self.store, np.maximum(0., 1.3*sat-self.gas[:, 1, 12]*WATER*self.dz[1]))
            self.store -= pulse
            self.ground -= LV*pulse/self.heat
            self.gas[:, 1, 12] += pulse/(WATER*self.dz[1])
        self.water = np.zeros((3, 2*n*n, len(self.ref)))
        self.u = np.broadcast_to(12*np.cos(self.grid.lat), (len(self.ref), n, 2*n)).copy()
        self.v = np.zeros_like(self.u)
        self.plasma = ions.Plasma(self.grid, workers)
        self.time = self.evap = self.precip = self.chemical_water = 0.
        self.start = self.inventory()
        self.start_water = self.total_water()
        self.albedo = np.full(2*n*n, .15)

    def vapor(self):
        return self.gas[:, :, 12] @ self.dz*WATER

    def total_water(self):
        return self.weights @ (self.vapor()+self.store+self.water.sum((0, 2)))

    def inventory(self):
        low = np.einsum("i,z,izs->s", self.weights, self.dz, self.gas)
        low[12] += (self.weights @ (self.store+self.water.sum((0, 2))))/WATER
        total = MECH.element_matrix[:4] @ low
        high = np.einsum("i,z,izs->s", self.weights, ions.u.DZ, self.plasma.y)
        for k, element in enumerate(("N", "O"), 2):
            total[k] += sum(ions.u.SPECIES[s]["elements"].get(element, 0)*x for s, x in zip(ions.IONS, high))
        return total

    def energy(self):
        return self.weights @ (self.ground*self.heat+CP*(self.t @ self.mass)
                               +LV*self.vapor()-LF*self.water[1].sum(1))

    def step(self, dt):
        start = self.energy()
        if self.case != "still":
            cfl = wind.advance(self, dt)
        else:
            cfl = 0.
        self.evap += self.weights @ moist.surface(self, dt)
        self.precip += self.weights @ moist.phases(self, dt/2)
        mu, scale = radiation.sun(self.grid, self.time+dt/2, self.kind, self.day)
        if self.case == "daily":
            mu, scale = self.daily
        self.albedo = .15+.4*(.5-.5*np.tanh((self.ground-263.15)/3))
        if self.case != "no_ions":
            u = .5*(self.u[-1]+np.roll(self.u[-1], 1, -1))
            v = .5*(self.v[-1]+np.roll(self.v[-1], 1, -2))
            if self.case == "still":
                u, v = u*0., v*0.
            charge, current, joule = self.plasma.step(self.gas, self.dz[-1], mu, scale, (u, v), dt, self.ion_steps)
        else:
            charge = current = joule = 0.
        cloudy = self.case not in ("clear", "humid_clear")
        depth = moist.optical_depth(self.water)*cloudy
        lw = radiation.long(self, cloudy)
        before = self.vapor()
        sw, j = radiation.short(self, mu, scale, depth, dt)
        changed = self.weights @ (self.vapor()-before)
        self.chemical_water += changed
        net = sw+lw
        self.ground += dt*net[:, 0]/self.heat
        # The unresolved upper-air heat exchange is explicitly metered.
        rate = np.clip((self.z[:-1]-40000.)/20000., 0, 1)/1800.
        q = dt*np.diff(net, axis=1)
        self.t[:] = (self.t+q/(self.mass*CP)+dt*rate*self.ref)/(1+dt*rate)
        sink = self.weights @ ((self.t-self.ref)*self.mass*CP @ rate)
        self.precip += self.weights @ moist.phases(self, dt/2)
        self.time += dt
        toa = self.weights @ net[:, -1]
        heat_error = (self.energy()-start-LV*changed)/dt-toa+sink
        drift = np.max(abs(self.inventory()/self.start-1))
        water_error = self.total_water()-self.start_water-self.chemical_water
        if not (abs(heat_error) < 1.e-6 and abs(water_error) < 1.e-8 and drift < 1.e-8
                and self.water.min() >= 0 and self.store.min() >= 0 and self.gas.min() >= 0
                and 160 <= self.t.min() <= self.t.max() <= 355):
            raise ArithmeticError((self.time, heat_error, water_error, drift, self.t.min(), self.t.max(),
                                   self.water.min(), self.store.min(), np.argmax(self.t)%20))
        ozone = self.gas[:, :, 5] @ self.dz/DU
        electrons = self.plasma.y[:, :, -1] @ ions.u.DZ
        row = [self.weights @ ozone, self.weights @ self.vapor(), *(self.water.sum(2) @ self.weights),
               self.weights @ self.store, self.evap, self.precip, self.weights @ self.ground, toa,
               np.hypot(self.u, self.v).max(), cfl, self.weights @ electrons, charge, current, joule,
               self.weights @ j[:, self.z.searchsorted(25000.), 2:4].sum(-1), water_error, heat_error, drift, sink]
        fields = np.stack((ozone, electrons, mu*scale, j[:, self.z.searchsorted(25000.), 2:4].sum(-1), self.vapor(),
                           self.water[0].sum(1), self.water[1].sum(1), self.water[2].sum(1), net[:, -1]))
        return row, fields


def simulate(folder, dt=900, days=1, **options):
    if dt < 1 or DAY % dt or days < 1 or (options.get("case") == "daily" and days != 1):
        raise ValueError("Whole days required")
    model = Model(**options)
    if model.case == "daily":
        # Match both the mean beam and the mean incident energy of the diurnal case.
        moments = np.stack([radiation.sun(model.grid, t+dt/2, model.kind, model.day)
                            for t in np.arange(0, DAY, dt)])
        beam = moments[:, 1].mean(0)
        model.daily = (np.divide(moments.prod(1).mean(0), beam, out=np.full_like(beam, .5), where=beam>0), beam)
    folder.mkdir(parents=True, exist_ok=False)
    history, fields = [], []
    for i in range(int(days*DAY/dt)):
        row, maps = model.step(dt)
        history.append(row)
        fields.append(maps)
        if (i+1)*dt % DAY == 0:
            print(folder, model.time/DAY, np.array(row)[[0, 1, 2, 3, 8, 10, 12, 19]], flush=True)
    checksum = archive(folder, "result", history=np.array(history), maps=np.array(fields), gas=model.gas, plasma=model.plasma.y,
                       temperature=model.t, ground=model.ground, water=model.water, store=model.store,
                       east=model.u, north=model.v, start=model.start, weights=model.weights)
    save(folder/"run.json", dict(**options, dt=dt, days=days, labels=LABELS, file=checksum,
                                 initial_water=model.start_water, chemical_water=model.chemical_water,
                                 source=sha(SOURCE.read_bytes())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--kind", choices=("inverse", "outside"), default="inverse")
    parser.add_argument("--ion-steps", type=int, default=1)
    parser.add_argument("--scheme", choices=("sensible", "static"), default="static")
    parser.add_argument("--case", choices=CASES, default="full")
    parser.add_argument("--dt", type=float, default=900.)
    parser.add_argument("--day", type=float, default=0.)
    for option, default in dict(workers=4, days=1, stride=12, order=3, n=4, layers=20).items():
        parser.add_argument("--"+option, type=int, default=default)
    simulate(**vars(parser.parse_args()))

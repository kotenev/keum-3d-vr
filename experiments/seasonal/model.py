"""Alternative staggered-grid circulation with the same diagnostic gates."""
import numpy as np
from experiments.continuum.globe import CP, Shell
from experiments.continuum.weather import LV
from experiments.diurnal.run import Model, DU, ions, radiation, moist
from experiments.horizons import seasons
from . import wind, cloud


class Staggered(Model):
    phases = staticmethod(moist.phases)
    wind_dt = 900.

    def transfer(self, mu, cloudy):
        return moist.optical_depth(self.water)*cloudy, radiation.long(self, cloudy)

    def ion_update(self, mu, scale, velocity, dt, depth=0):
        state = self.plasma.y.copy()
        top = self.gas[:, -1].copy()
        try:
            return self.plasma.step(self.gas, self.dz[-1], mu, scale, velocity, dt, self.ion_steps)
        except ArithmeticError as error:
            self.plasma.y[:] = state
            self.gas[:, -1] = top
            if (depth >= 8 or not isinstance(error.args[0], tuple)
                    or error.args[0][0] != "plasma CFL"):
                raise
        self.splits += 1
        a, b = [self.ion_update(mu, scale, velocity, dt/2, depth+1) for _ in range(2)]
        return max(a[0], b[0]), max(a[1], b[1]), .5*(a[2]+b[2])

    def step(self, dt):
        self.splits = 0
        start = self.energy()
        if self.case != "still":
            parts = int(np.ceil(dt/self.wind_dt))
            cfl = max(wind.advance(self, dt/parts) for _ in range(parts))
        else:
            cfl = 0.
        self.evap += self.weights @ moist.surface(self, dt)
        self.precip += self.weights @ self.phases(self, dt/2)
        mu, scale = radiation.sun(self.grid, self.time+dt/2, self.kind, self.day)
        if self.case == "daily":
            mu, scale = self.daily
        self.albedo = .15+.4*(.5-.5*np.tanh((self.ground-263.15)/3))
        if self.case != "no_ions":
            u = .5*(self.u[-1]+np.roll(self.u[-1], 1, -1))
            v = .5*(self.v[-1]+np.roll(self.v[-1], 1, -2))
            if self.case == "still":
                u, v = u*0., v*0.
            charge, current, joule = self.ion_update(mu, scale, (u, v), dt)
        else:
            charge = current = joule = 0.
        cloudy = self.case not in ("clear", "humid_clear")
        depth, lw = self.transfer(mu, cloudy)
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
        self.precip += self.weights @ self.phases(self, dt/2)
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


class Exchange(Staggered):
    """Sensitivity to unresolved horizontal heat and tracer exchange at fixed level."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        area, lap = seasons.operator(self.grid.n, .55)
        self.rate = lap.toarray()/(area[:, None]*CP*self.mass.sum())

    def step(self, dt):
        # Backward Euler with a shared mixing time for each air parcel.
        n = len(self.weights)
        matrix = np.linalg.inv(np.eye(n)+dt*self.rate)
        if matrix.min() < 0:
            raise ArithmeticError("Nonpositive exchange operator")
        energy, water = self.energy(), self.total_water()
        self.t[:] = matrix @ self.t
        self.water[:] = matrix @ self.water
        self.gas[:] = (matrix @ self.gas.reshape(n, -1)).reshape(self.gas.shape)
        if abs(self.energy()-energy)/dt > 1.e-6 or abs(self.total_water()-water) > 1.e-10:
            raise ArithmeticError("Exchange changed a conserved quantity")
        return super().step(dt)


class CloudModel(Staggered):
    """Refine the same cell means, including the identical land mask and humidity pulse."""
    phases = staticmethod(cloud.phases)
    wind_dt = 75.

    def __init__(self, kind, n=4, width=.2, number_scale=1., face_height=False, **options):
        if n not in (4, 8, 12, 16, 20, 24) or not 0 <= width < 1 or number_scale <= 0:
            raise ValueError("Invalid nested grid or cloud parameters")
        super().__init__(kind, n=4, **options)
        self.face_height = face_height
        self.width = width
        self.number = (50+250*seasons.inputs(4)[0].reshape(-1, 1))*number_scale
        if n != 4:
            ids = np.arange(32).reshape(4, 8).repeat(n//4, 0).repeat(n//4, 1).ravel()
            self.grid = Shell(n)
            self.weights = np.broadcast_to(self.grid.area, (n, 2*n)).flatten()
            self.weights /= self.weights.sum()
            for name in ("gas", "t", "ground", "store", "heat", "number", "albedo"):
                setattr(self, name, getattr(self, name)[ids])
            self.water = np.ascontiguousarray(self.water[:, ids])
            self.u = np.broadcast_to(12*np.cos(self.grid.lat), (len(self.ref), n, 2*n)).copy()
            self.v = np.zeros_like(self.u)
            self.plasma = ions.Plasma(self.grid, self.workers)
            np.testing.assert_allclose(self.inventory(), self.start, rtol=1.e-12)
            np.testing.assert_allclose(self.total_water(), self.start_water, rtol=1.e-12)
        self.cover = np.zeros_like(self.t)

    def transfer(self, mu, cloudy):
        radius, f = cloud.sizes(self)
        return cloud.shortwave(self, mu, radius, f)*cloudy, cloud.longwave(self, radius, f, cloudy)

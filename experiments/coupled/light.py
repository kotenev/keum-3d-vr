"""Conservative thermal and shortwave transport shared by the column and 3D runs."""
import ctypes
from functools import lru_cache
from pathlib import Path
import numpy as np
from scipy.constants import h, c, Boltzmann
from experiments.continuum import infrared, projection
from experiments.continuum.joint import chemistry, photodata, coupled, radiation
from experiments.concavity import broadband

LIB = Path("build/coupled-adding.so")
LINES = projection.LINES


@lru_cache(maxsize=1)
def kernel():
    fun = ctypes.CDLL(str(LIB.resolve())).adding
    arr = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
    fun.argtypes = [ctypes.c_int]*4 + [ctypes.c_double]*2 + [arr]*9
    fun.restype = ctypes.c_int
    return fun


def solve(tau, scatter, ray, source, mu, emission, albedo, order, workers):
    n, nw = tau.shape
    if not (1 <= order <= 12 and 1 <= workers <= 16 and 0 < mu <= 1 and 0 <= albedo <= 1
            and 0 < n <= 2048 and 0 < nw <= 16384 and source.shape == (nw,)
            and all(a.shape == (n, nw) for a in (scatter, ray, emission))
            and np.all(tau > 0) and np.all(tau >= scatter) and np.all(scatter >= ray)
            and min(source.min(), ray.min(), emission.min()) >= 0
            and all(np.isfinite(a).all() for a in (tau, scatter, ray, emission, source))):
        raise ValueError("Invalid optical coefficients")
    x, w = np.polynomial.legendre.leggauss(order)
    arrays = [np.ascontiguousarray(a.T, dtype=float) for a in (tau, scatter, ray, emission, source)]
    scalar, net = np.empty((nw, n)), np.empty((nw, n+1))
    status = kernel()(n, nw, order, workers, mu, albedo, (x+1)/2, w/2, *arrays, scalar, net)
    if status or not np.isfinite(scalar).all() or scalar.min() < 0 or not np.isfinite(net).all():
        raise ArithmeticError("Angular solve failed")
    mismatch = np.diff(net.T, axis=0) - (tau-scatter)*scalar.T + emission
    scale = np.maximum(1., source + emission.sum(0))
    if (abs(mismatch)/scale).max() > 5.e-10:
        raise ArithmeticError(("Layer closure", (abs(mismatch)/scale).max()))
    return scalar.T, net.T


class Spectrum:
    """The spectral integral is projected at half-kelvin knots including all T breaks."""
    def __init__(self, waves, low=185, high=315):
        self.w = waves
        self.low, self.high = low, high
        knots = np.arange(low, high+.25, .5)
        self.action, self.count = projection.project(waves, knots)
        native = projection.instant.native(waves)
        solar = photodata.solar_spectrum(native)
        weights = coupled.spectral_weights(native)*solar["solar_irradiance_W_m2_nm"]
        self.power = projection.interpolation(waves, native).T @ weights
        self.extra = broadband.NOMINAL - self.power.sum()
        if not np.isclose(self.power.sum(), weights.sum(), rtol=1.e-13):
            raise ArithmeticError("Solar energy changed")

    def rates(self, t, transmission):
        if not (t.min() >= self.low and t.max() <= self.high):
            raise ValueError(("Temperature outside projection", t.min(), t.max()))
        # Local quadratic over each 1 K interval. No stencil straddles a table break.
        i = np.minimum(t.astype(int), self.high-1)
        u = t-i
        j = 2*(i-self.low)
        result = {}
        for k, table in self.action.items():
            terms = [np.einsum("ij,ij->i", transmission, table[j+r]) for r in range(3)]
            value = (1-u)*(1-2*u)*terms[0] + 4*u*(1-u)*terms[1] + u*(2*u-1)*terms[2]
            if value.min() < -1e-22:
                raise ArithmeticError(k)
            result[k] = np.maximum(0., value)
        return result

    def short(self, config, z, t, air, state, liquid, ice, mu, glow, order, workers):
        dz = np.diff(z)
        lines = chemistry.emission_from_concentrations(state, t)
        energy = h*c/(LINES*1e-9)
        emitted = np.zeros((len(t), len(LINES)))
        lamp = np.zeros(len(LINES))
        for line in lines:
            j = np.searchsorted(LINES, line["wavelength_nm"])
            if LINES[j] != line["wavelength_nm"]:
                raise ValueError("Missing line")
            emitted[:, j] += line["power_W_m3"]*dz
            lamp[j] += glow.get(line["name"], 0.)*energy[j]/mu
        cloud = (125*liquid+32*ice)[:, None]

        def run(wave, incident, internal):
            opt = coupled.build_optics(config, z, wave, t, air, state)
            ray = (air*dz)[:, None]*radiation.rayleigh_cross_section(wave, uv_policy="lambda4")
            aerosol = np.maximum(0., opt["scattering_m_inv"]*dz[:, None]-ray)
            scatter = ray + aerosol*(1-config.aerosol_asymmetry) + .15*.999*cloud
            absorb = opt["absorption_m_inv"]*dz[:, None]+.001*cloud
            return solve(scatter+absorb, scatter, ray, incident, mu, internal,
                         config.surface_albedo, order, workers)

        trans, flux = run(self.w, np.ones_like(self.w), np.zeros((len(t), len(self.w))))
        rates = self.rates(t, trans)
        field, line_flux = run(LINES, lamp, emitted)
        local, _ = photodata.photolysis_rates(LINES, t, field/(energy*coupled.spectral_weights(LINES)),
                                             refine=False, temperature_policy="clip", return_diagnostics=True)
        for k in rates:
            rates[k] += local[k]
        water = state["H2O"]*dz
        grey = broadband.band(self.extra, mu, .2*water/water.sum(), config.surface_albedo)
        net = flux @ self.power + line_flux.sum(1) + grey
        return rates, net, float(emitted.sum())


def longwave(z, t, air, state, liquid, ice, ground, order):
    pressure = air*Boltzmann*t
    limit = infrared.load("gas")["press_ref"][-1]
    n = np.count_nonzero(pressure >= limit)
    if not n or (pressure[:n] < limit).any():
        raise ValueError("Longwave pressure mask")
    dry = air[:n] - state["H2O"][:n]
    mix = {k.lower(): state[k][:n]/dry for k in ("H2O", "O3", "N2O", "CO2", "N2", "O2", "NO2")}
    mix.update(ch4=1.9e-6, co=1.e-7)
    tau, frac = infrared.gas_optics(pressure[:n], t[:n], dry*np.diff(z)[:n]*1.e-4, mix)
    absorption, scatter = infrared.particles(1000*liquid[:n], 1000*ice[:n])
    up, down, _ = infrared.solve(tau+absorption, frac, t[:n], ground, order=order, scattering=scatter)
    return np.pad((down-up).sum(-1), (0, len(t)-n), mode="edge")

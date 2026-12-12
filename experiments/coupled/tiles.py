"""Column physics for a rotating sphere. Each worker caches the same spectral weights."""
from functools import lru_cache
import numpy as np
from scipy.constants import Boltzmann, Avogadro

from experiments.continuum import weather, joint
from . import upper, column, light

MOLAR = .0289647
WATER = .01801528/Avogadro
CV = 2.5*Boltzmann*Avogadro/MOLAR
adjust = joint.bind(weather.partition, CP=CV)
Z = np.r_[np.arange(0., 9000., 1000.), np.arange(10000., 42000., 2000.), np.arange(44000., 100001., 4000.)]
DZ = np.diff(Z)
T0, AIR, REF = column.atmosphere(Z)
RHO = AIR*MOLAR/Avogadro
MASS = RHO*DZ
PRESSURE = AIR*T0*Boltzmann
CONFIG, _, WAVES, *_ = joint.instant.initial(2)


@lru_cache(maxsize=1)
def spectrum():
    return light.Spectrum(WAVES)


class Illumination:
    """One local solar factor for both the energy and photoaction integrals."""
    short = light.Spectrum.short

    def __init__(self, spec, factor):
        self.spec = spec
        self.factor = factor
        self.w = spec.w
        self.power = spec.power*factor
        # The grey-band routine requires a strictly positive input.
        self.extra = max(1.e-40, spec.extra*factor)

    def rates(self, t, transmission):
        return {k: self.factor*v for k, v in self.spec.rates(t, transmission).items()}


def phases(t, state, water, dt):
    # Hydrometeors are kg/kg of reference air. H2O is transported with all molecules.
    vapour = state["H2O"]*WATER/RHO
    liquid, ice, rain = water
    # Restrict saturation physics to the troposphere below 12 km. The
    # low-pressure upper atmosphere needs a separate phase model.
    lower = Z[1:] <= 12000.
    temperature = t.copy()
    temperature[lower], vapour[lower], liquid[lower], ice[lower] = adjust(
        t[lower], vapour[lower], liquid[lower], ice[lower], PRESSURE[lower])
    state["H2O"] = vapour*RHO/WATER
    auto = np.maximum(0., liquid-.00035)*(-np.expm1(-dt/300.))
    liquid -= auto
    rain += auto
    precipitation = 0.
    for field, velocity in ((ice, .35), (rain, 5.)):
        if velocity*dt >= DZ.min():
            raise ArithmeticError("Sedimentation CFL")
        fall = field*RHO*velocity
        precipitation += dt*fall[0]
        field += dt*(np.r_[fall[1:], 0.]-fall)/MASS
    return temperature, np.stack((liquid, ice, rain)), precipitation


def physics(task):
    state, plasma, t, ground, water, mu, scale, dt, connected = task
    # Non-illuminated columns keep internal lines and longwave cooling.
    cosine = max(mu, 1.e-3) if scale > 0 else .5
    k = 10. if connected else 0.
    moved = upper.exchange(state, plasma, DZ[-1], dt/2, k)
    plasma, glow, info = upper.step(plasma, cosine, scale, dt)
    t, water, a = phases(t, state, water, dt/2)
    liquid, ice = water[:2]*MASS
    state, t, ground, energy = column.step(CONFIG, Illumination(spectrum(), scale), 4, 1,
        Z, t, AIR, state, ground, liquid, ice, cosine, glow if connected else {}, dt)
    t, water, b = phases(t, state, water, dt/2)
    more = upper.exchange(state, plasma, DZ[-1], dt/2, k)
    info.update(energy, precip=a+b, O_from_above=moved["O"]+more["O"],
                glow_photons=sum(glow.values()) if connected else 0.)
    return state, plasma, t, ground, water, info

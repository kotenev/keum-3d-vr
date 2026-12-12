"""Finite surface reservoir and bulk cloud liquid, ice and precipitating rain (kg/m²)."""
import numpy as np
from scipy.constants import Boltzmann
from labs.concave.advanced.dynamics import saturation_vapour_pressure
from experiments.continuum.weather import LV, LF, CP
from experiments.coupled.tiles import WATER


def capacity(t, dz):
    cold = np.clip((273.15-t)/20., 0, 1)
    pressure = ((1-cold)*saturation_vapour_pressure(t)
                +cold*saturation_vapour_pressure(np.minimum(t, 273.15), "ice"))
    return pressure*dz*WATER/(Boltzmann*t), cold


def equilibrate(t, gas, liquid, ice, dz, heat):
    total = gas+liquid+ice
    energy = heat*t+LV*gas-LF*ice
    lo = np.maximum(160., (energy-LV*total)/heat)
    hi = np.minimum(332., (energy+LF*total)/heat)

    def partition(v):
        sat, cold = capacity(v, dz)
        vapor = np.minimum(sat, total)
        frozen = cold*(total-vapor)
        return vapor, frozen, heat*v+LV*vapor-LF*frozen-energy

    if partition(lo)[2].max() > 1.e-3 or partition(hi)[2].min() < -1.e-3:
        raise ArithmeticError("Unbracketed moist enthalpy")
    for _ in range(25):
        mid = .5*(lo+hi)
        above = partition(mid)[2] > 0
        lo, hi = np.where(above, lo, mid), np.where(above, mid, hi)
    vapor, ice, _ = partition((lo+hi)*.5)
    return (energy-LV*vapor+LF*ice)/heat, vapor, (total-vapor)-ice, ice


def surface(p, dt):
    # Bulk exchange with the lowest atmospheric layer. Evaporation draws heat
    # and mass from the same surface pool. Sensible heat has the opposite air term.
    vapor = p.gas[:, 0, 12]*WATER*p.dz[0]
    target, _ = capacity(p.ground, p.dz[0])
    coeff = -np.expm1(-.0015*(2+np.hypot(p.u[0], p.v[0]).ravel())*dt/p.dz[0])
    evaporated = np.minimum(p.store, coeff*np.maximum(target-vapor, 0.))
    sensible = (p.ground-p.t[:, 0])*coeff*p.mass[0]*CP
    p.store -= evaporated
    p.gas[:, 0, 12] += evaporated/(WATER*p.dz[0])
    p.ground -= (LV*evaporated+sensible)/p.heat
    p.t[:, 0] += sensible/(CP*p.mass[0])
    return evaporated


def phases(p, dt):
    k = np.count_nonzero(p.z[1:] <= 15000.)
    liquid, ice, rain = p.water[:, :, :k]
    dz, heat = p.dz[:k], p.mass[:k]*CP
    gas = p.gas[:, :k, 12]*WATER*dz
    temp = p.t[:, :k]
    # Evaporation of falling rain in unsaturated cells, then a joint phase solve.
    sat, _ = capacity(temp, dz)
    back = np.minimum(rain, np.maximum(sat-gas, 0.))*(-np.expm1(-dt/600.))
    gas += back
    rain -= back
    temp -= LV*back/heat
    temp[:], gas, liquid[:], ice[:] = equilibrate(temp, gas, liquid, ice, dz, heat)
    p.gas[:, :k, 12] = gas/(WATER*dz)
    convert = np.maximum(0., liquid-.00035*p.mass[:k])*(-np.expm1(-dt/300.))
    liquid -= convert
    rain += convert
    fallout = np.zeros_like(p.store)
    for field, velocity in ((ice, .35), (rain, 5.)):
        steps = int(np.ceil(dt*velocity/(.8*dz.min())))
        for _ in range(steps):
            removed = field*(dt*velocity/steps/dz)
            field -= removed
            field[:, :-1] += removed[:, 1:]
            fallout += removed[:, 0]
            if field is ice:
                p.ground -= LF*removed[:, 0]/p.heat
    p.store += fallout
    return fallout


def optical_depth(water):
    # Effective transport depth, geometric extinction scaled by (1-g).
    liquid, ice, rain = water
    return 1.5*(.15*liquid/(1000*12.e-6)+.25*ice/(917*47.5e-6)+.1*rain/(1000*.5e-3))

"""Finite-volume mixed phase with a uniform subgrid total-water distribution."""
import numpy as np
from experiments.continuum import infrared
from experiments.continuum.weather import LV, LF, CP
from experiments.diurnal.moist import capacity, WATER
from experiments.persistent.model import NAMES


def distribution(total, sat, width):
    """Mean positive part E[(Q - sat)+] and cloudy fraction for uniform Q."""
    if not 0 <= width < 1:
        raise ValueError("Invalid moisture spread")
    if width == 0:
        return np.maximum(total-sat, 0.), (total > sat).astype(float)
    span = 2*width*total
    high = total*(1+width)-sat
    f = np.clip(np.divide(high, span, out=np.zeros_like(total), where=span>0), 0., 1.)
    return np.where(f == 1, total-sat, .5*span*f*f), f


def equilibrium(t, gas, liquid, ice, dz, heat, width):
    total = gas+liquid+ice
    energy = heat*t+LV*gas-LF*ice

    def residual(v):
        sat, cold = capacity(v, dz)
        condensed, cover = distribution(total, sat, width)
        vapor, frozen = total-condensed, cold*condensed
        return heat*v+LV*vapor-LF*frozen-energy, vapor, condensed-frozen, frozen, cover

    lo = np.maximum(160., (energy-LV*total)/heat)
    hi = np.minimum(332., (energy+LF*total)/heat)
    if residual(lo)[0].max() > 1.e-3 or residual(hi)[0].min() < -1.e-3:
        raise ArithmeticError("Unbracketed moist enthalpy")
    for _ in range(28):
        mid = .5*(lo+hi)
        above = residual(mid)[0] > 0
        lo, hi = np.where(above, lo, mid), np.where(above, mid, hi)
    _, vapor, liquid, ice, cover = residual(.5*(lo+hi))
    return (energy-LV*vapor+LF*ice)/heat, vapor, liquid, ice, cover


def collide(liq, rain, mass, fraction, number, dt):
    """Khairoutdinov–Kogan rates in kg/kg/s, N in cm^-3, unit enhancement."""
    q = np.divide(liq, mass*fraction, out=np.zeros_like(liq), where=fraction>0)
    # Rain is spread across the cell. Evaluate collection only in cloudy air.
    rate = 1350*q**2.47*number**-1.79 + 67*(q*rain/mass)**1.15
    loss = np.divide(rate, q, out=np.zeros_like(q), where=q>0)
    return liq*(-np.expm1(-dt*loss))


def phases(p, dt):
    k = np.count_nonzero(p.z[1:] <= 15000.)
    liquid, ice, rain = p.water[:, :, :k]
    temp = p.t[:, :k]
    dz, mass = p.dz[:k], p.mass[:k]
    gas = p.gas[:, :k, 12]*WATER*dz
    sat, _ = capacity(temp, dz)
    back = np.minimum(rain, np.maximum(sat-gas, 0.))*(-np.expm1(-dt/600.))
    gas += back
    rain -= back
    temp -= LV*back/(mass*CP)
    temp[:], gas, liquid[:], ice[:], f = equilibrium(temp, gas, liquid, ice, dz, mass*CP, p.width)
    p.gas[:, :k, 12] = gas/(WATER*dz)
    p.cover[:, :k] = f
    # Subcycle conversion, accretion and sedimentation on the same clock.
    steps = int(np.ceil(dt*5/(.75*dz.min())))
    h = dt/steps
    fallout = np.zeros_like(p.store)
    for _ in range(steps):
        formed = collide(liquid, rain, mass, f, p.number, h)
        liquid -= formed
        rain += formed
        for field, velocity in ((ice, .35), (rain, 5.)):
            removed = field*(h*velocity/dz)
            field -= removed
            field[:, :-1] += removed[:, 1:]
            fallout += removed[:, 0]
            if field is ice:
                p.ground -= LF*removed[:, 0]/p.heat
    p.store += fallout
    return fallout


def sizes(p):
    liq, ice = p.water[:2]
    # The falling ice can enter a formerly clear layer. Treat this as overcast ice.
    f = np.where((p.cover == 0) & (ice > 0), 1., p.cover)
    lwc = np.divide(liq, p.dz*f, out=np.zeros_like(liq), where=f>0)
    radius = 1.e6*np.cbrt(3*lwc/(4*np.pi*1000*p.number*1.e6))
    return np.clip(radius, 2.5, 21.5), f


def shortwave(p, mu, radius, f):
    liq, ice, rain = p.water
    tau = 1.5*(.15*liq/(1000*radius*1.e-6)+.25*ice/(917*47.5e-6))
    # Match the area-average reflectance of an isolated scattering layer.
    beam = 2*mu[:, None]
    denom = beam*f+(1-f)*tau
    return np.divide(beam*f*tau, denom, out=np.zeros_like(tau), where=denom>0)+.15*rain/(1000*.5e-3)


def absorption(liquid, ice, radius, fraction):
    """Interpolate RRTMGP liquid absorption per g-point and mean transmittance."""
    table = infrared.load("cloud")
    coeff = table["extliq"]*(1-table["ssaliq"])
    x = (radius-table["radliq_lwr"])*(coeff.shape[1]-1)/(table["radliq_upr"]-table["radliq_lwr"])
    i = np.minimum(x.astype(int), coeff.shape[1]-2)
    w = (x-i)[:, None]
    frozen = infrared.particles(0., 1.)[0]
    tau = 1000*(liquid[:, None]*((1-w)*coeff.T[i]+w*coeff.T[i+1])+ice[:, None]*frozen)
    # Effective normal optical depth preserving transmission at secant 1.66.
    partial = (fraction > 0) & (fraction < 1)
    f = fraction[partial, None]
    tau[partial] = -np.log1p(f*np.expm1(-1.66*tau[partial]/f))/1.66
    return tau


def longwave(p, radius, f, cloudy):
    """Chunk by column so refinement does not require full-grid spectral arrays."""
    n = np.count_nonzero(p.pressure >= infrared.load("gas")["press_ref"][-1])
    out = []
    for lo in range(0, len(p.t), 64):
        block = slice(lo, lo+64)
        def flatten(a):
            return a[block, :n].T.ravel()
        t = p.t[block, :n].T
        nc = t.shape[1]
        dry = np.repeat(p.air[:n], nc)-flatten(p.gas[..., 12])
        mix = {k.lower(): flatten(p.gas[..., NAMES.index(k)])/dry
               for k in ("H2O", "O3", "N2O", "CO2", "N2", "O2", "NO2")}
        mix.update(ch4=1.9e-6, co=1.e-7)
        tau, frac = infrared.gas_optics(np.repeat(p.pressure[:n], nc), t.ravel(),
                                       dry*np.repeat(p.dz[:n], nc)*1.e-4, mix)
        if cloudy:
            tau += absorption(*(flatten(a) for a in (*p.water[:2], radius, f)))
        up, down, _ = infrared.solve(tau.reshape(n,nc,-1), frac.reshape(n,nc,-1), t, p.ground[block],
                                      emissivity=1., order=p.order)
        out.append((down-up).sum(-1).T)
    return np.pad(np.vstack(out), ((0,0),(0,len(p.dz)-n)), mode="edge")

"""Finite-volume insolation, solar photochemistry and clear or cloudy thermal flux."""
from functools import lru_cache
import numpy as np
from experiments.continuum import infrared
from experiments.continuum.globe import DAY
from experiments.persistent.model import Reaction, kinetic_record, MECH, NAMES, spectral
from .ions import kernel


@lru_cache(maxsize=2)
def quadrature(order):
    return np.polynomial.legendre.leggauss(order)


def sun(grid, time, kind, day, order=6):
    """Integrate over the sunlit part of a cell including polar day/night."""
    if kind not in ("inverse", "outside"):
        raise ValueError(kind)
    q = grid.q if kind == "inverse" else 0.
    dec = np.arcsin(np.sin(np.deg2rad(23.4393))*np.sin(2*np.pi*(day+time/DAY-79.5)/365.2422))
    left = (grid.lon+np.pi-np.deg2rad(1.25)+2*np.pi*time/DAY-grid.d/2+np.pi) % (2*np.pi)-np.pi
    lo = np.sin(grid.lat-grid.d/2)
    hi = np.sin(grid.lat+grid.d/2)
    nodes, weights = quadrature(order)
    s = .5*(lo+hi+nodes*(hi-lo))
    a = s*np.sin(dec)
    b = np.sqrt(1-s*s)*np.cos(dec)
    sunset = np.arccos(np.clip((q-a)/b, -1., 1.))
    direct = np.zeros((grid.n, 2*grid.n))
    net = np.zeros_like(direct)
    for shift in (0., 2*np.pi):
        x = np.maximum(left[..., None], shift-sunset[:, None])
        length = np.maximum(0., np.minimum(left[..., None]+grid.d, shift+sunset[:, None])-x)
        h = x[..., None]+.5*length[..., None]*(1+nodes)
        cosine = a[:, None, :, None]+b[:, None, :, None]*np.cos(h)
        d = np.sqrt(1+q*q-2*q*cosine)
        w = .25*length/grid.d*weights
        direct += (w*((d**-2) @ weights)).sum(-1)
        net += (w*((np.maximum(cosine-q, 0.)/d**3) @ weights)).sum(-1)
    mu = np.divide(net, direct, out=np.full_like(net, .5), where=direct > 0)
    return mu.ravel(), (direct/(4*grid.mean(net))).ravel()


@lru_cache(maxsize=1)
def mechanism():
    return (Reaction*75)(*(kinetic_record(r, i) for i, r in enumerate(MECH.reactions)))


def short(p, mu, factor, cloud, dt):
    spec, solar, ids = spectral(p.stride)
    nc, nz = p.t.shape
    net = np.zeros((nc, nz+1))
    photo = np.zeros((nc, nz, 17))
    if (p.gas.shape != (nc, nz, 22) or p.air.shape != (nz,) or p.dz.shape != (nz,)
            or cloud.shape != p.t.shape or any(x.shape != (nc,) for x in (mu, factor, p.albedo))
            or not 160 <= p.t.min() <= p.t.max() <= 355 or not 0 < mu.min() <= mu.max() <= 1
            or not 0 <= factor.min() <= factor.max() <= 3 or cloud.min() < 0
            or spec.shape != (101, len(solar), 29) or ids.shape != (12,) or dt <= 0):
        raise ValueError("Invalid atmospheric column")
    failed = kernel().solar_step(mechanism(), nc, nz, len(solar), p.workers, dt, ids, spec, solar,
                                 p.dz, p.air, p.t, mu, factor, p.albedo, cloud, p.gas, net, photo)
    if failed or not (np.isfinite(p.gas).all() and p.gas.min() >= 0 and np.isfinite(net).all()):
        raise ArithmeticError(("Neutral chemistry", failed))
    # Residual solar band beyond the photoaction grid: conservative grey scattering.
    extra = (1361.-solar[:, 0].sum())*mu*factor
    reflect = cloud.sum(1)/(2*mu+cloud.sum(1))
    net += (extra*(1-reflect)*(1-p.albedo)/(1-reflect*p.albedo))[:, None]
    return net, photo


def long(p, cloudy=True):
    """RRTMGP gas optics at current T and composition. Cloud absorption, black ground."""
    nc = len(p.t)
    n = np.count_nonzero(p.pressure >= infrared.load("gas")["press_ref"][-1])
    y = p.gas[:, :n].transpose(1, 0, 2).reshape(-1, 22)
    dry = np.repeat(p.air[:n], nc)-y[:, 12]
    mix = {k.lower(): y[:, NAMES.index(k)]/dry for k in ("H2O","O3","N2O","CO2","N2","O2","NO2")}
    mix.update(ch4=1.9e-6, co=1.e-7)
    t = p.t[:, :n].T
    tau, frac = infrared.gas_optics(np.repeat(p.pressure[:n], nc), t.ravel(),
                                   dry*np.repeat(p.dz[:n], nc)*1.e-4, mix)
    if cloudy:
        liq, ice = (x[:, :n].T.ravel() for x in p.water[:2])
        tau += infrared.particles(1000*liq, 1000*ice)[0]
    up, down, _ = infrared.solve(tau.reshape(n,nc,-1), frac.reshape(n,nc,-1), t, p.ground,
                                 emissivity=1., order=p.order)
    return np.pad((down-up).sum(-1).T, ((0,0),(0,len(p.dz)-n)), mode="edge")

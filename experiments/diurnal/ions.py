"""EUVAC, implicit ion chemistry and drift on 40 shells from 100 to 500 km."""
import ctypes as ct
from functools import lru_cache
from pathlib import Path
import numpy as np
from scipy.constants import atomic_mass, Boltzmann, h, c, e
from labs.concave.advanced import chemistry
from experiments.coupled import upper as u
from experiments.continuum.plasma import MASS, THRESHOLD
from experiments.dynamo import electric
from experiments.persistent.model import Reaction, ARRAY, INTS, NAMES

LIB = Path("build/diurnal.so")
IONS = tuple(u.SPECIES)
SHARED = [NAMES.index(k) for k in IONS[:6]]
COUNT = len(u.T)


@lru_cache(maxsize=1)
def kernel():
    lib = ct.CDLL(str(LIB.resolve()))
    if lib.record_size() != ct.sizeof(Reaction):
        raise ValueError("Reaction size")
    lib.plasma.argtypes = [ct.POINTER(Reaction)]+[ct.c_int]*3+[ct.c_double, ARRAY, ARRAY]
    lib.solar_step.argtypes = [ct.POINTER(Reaction)]+[ct.c_int]*4+[ct.c_double, INTS]+[ARRAY]*12
    return lib


@lru_cache(maxsize=1)
def rates():
    blank = {"J_ION_"+k: np.zeros(1) for k in u.ion.ABSORBERS}
    values = []
    for t, ti, te in zip(u.T, u.TI, u.TE):
        mech = u.ion.compile_mechanism(u.ion.ion_mechanism(ti, te))
        if (mech.species != IONS or len(mech.reactions) != 33 or tuple(IONS[7:11]) != tuple(MASS)
                or IONS[:4] != tuple(u.ion.ABSORBERS) or IONS[-1] != "e"
                or [r["photolysis_id"] for r in mech.reactions[11:15]] != list(blank)):
            raise ValueError("Ion mechanism changed")
        layer = chemistry._LayerRates(mech, t, blank, 0, "clip", {"temperature_clipping": []}, {}, None)
        values.append(layer.base)
    record = (Reaction*75)()
    for i, reaction in enumerate(mech.reactions):
        ids = np.flatnonzero(mech.stoichiometry[:, i])
        order = np.repeat(np.arange(12), mech.reactant_orders[:, i].astype(int))
        if len(ids) > 4 or len(order) > 3 or reaction["kind"] not in ("arrhenius", "radiative", "photolysis"):
            raise ValueError("Ion rate layout")
        record[i].meta[:6] = [*order, *([22]*(3-len(order))), 22, 0, len(ids)]
        record[i].meta[6:6+len(ids)] = list(ids)
        record[i].meta[10:10+len(ids)] = mech.stoichiometry[ids, i].astype(int).tolist()
    return record, np.stack(values)


def react(y, j, dt, workers):
    if (y.ndim != 3 or y.shape[1:] != (COUNT, 12) or j.shape != y.shape[:2]+(4,)
            or not dt > 0 or workers < 1 or min(y.min(), j.min()) < 0
            or not np.isfinite(y).all() or not np.isfinite(j).all()):
        raise ValueError("Invalid plasma input")
    record, k = rates()
    coeff = np.tile(k, (len(y), 1, 1))
    coeff[:, :, 11:15] = j
    err = kernel().plasma(record, len(y), COUNT, workers, dt, coeff, y)
    if err or y.min() < 0 or not np.isfinite(y).all():
        raise ArithmeticError(("Ion solve", err))
    q = y[:, :, 7:11].sum(-1)
    charge = (abs(y[:, :, 11]-q)/np.maximum(q, 1.)).max()
    if charge > 1.e-6:
        raise ArithmeticError(("Charge drift", charge))
    y[:, :, 11] = q
    return charge


@lru_cache(maxsize=1)
def spectra():
    g = u.ion._spectral_data()
    absorb, ion = (np.array([g[k][s] for s in IONS[:4]]) for k in
                   ("absorption_cross_section_m2", "ionization_cross_section_m2"))
    ev = h*c/(u.ion.euvac_spectrum(80., 80.)["wavelength_nm"]*1.e-9*e)
    excess = ev-np.array([THRESHOLD[s] for s in IONS[:4]])[:, None]
    return absorb, ion, ion*np.where(excess >= 35., excess, 0.)*.5/35.


def euv(y, mu, scale):
    # For outgoing rays (mu>=0), each shell is crossed only once.
    edges = 6371000.+u.EDGES
    mid = .5*(edges[1:]+edges[:-1])
    b2 = (1-mu[:, None, None]**2)*mid[None, :, None]**2
    roots = np.sqrt(np.maximum(0., edges[None, None, :]**2-b2))
    distance = np.diff(np.maximum(roots, mu[:, None, None]*mid[None, :, None]), axis=-1)
    absorb, sigma, extra = spectra()
    neutral = y[..., :4]
    photons = u.SUN*scale[:, None, None]*np.exp(-((distance @ neutral) @ absorb))
    primary = photons @ sigma.T
    secondary = ((photons @ extra.T)*neutral).sum(-1)/neutral.sum(-1)
    return primary, secondary


def vertical(y, dt):
    """Batched implicit Scharfetter–Gummel solve for the four positive ions."""
    density = np.minimum(1.e7, 1.e21/y[..., :4].sum(-1))
    length = .5*(u.DZ[1:]+u.DZ[:-1])
    gravity = 9.80665*(6371000/(6371000+u.REF["z_m"]))**2
    inv = (gravity/(Boltzmann*(u.TI+u.TE)))[:, None]*atomic_mass*np.array(list(MASS.values()))
    psi = length[:, None]*.5*(inv[1:]+inv[:-1])
    factor = 2*dt/length/(1/density[:, :-1]+1/density[:, 1:])
    left = factor[..., None]*(psi/np.expm1(psi))
    right = left*np.exp(psi)
    rhs = y[..., 7:11]*u.DZ[:, None]
    diag = np.broadcast_to(u.DZ[:, None], rhs.shape).copy()
    diag[:, :-1] += left
    diag[:, 1:] += right
    for i in range(1, COUNT):
        f = left[:, i-1]/diag[:, i-1]
        rhs[:, i] += f*rhs[:, i-1]
        diag[:, i] -= f*right[:, i-1]
    rhs[:, -1] /= diag[:, -1]
    for i in reversed(range(COUNT-1)):
        rhs[:, i] = (rhs[:, i]+right[:, i]*rhs[:, i+1])/diag[:, i]
    y[..., 7:11] = rhs
    y[..., 11] = rhs.sum(-1)


class Plasma:
    def __init__(self, grid, workers):
        self.g, self.workers = grid, workers
        self.grad = electric.gradients(grid)
        base = u.initial()
        self.y = np.tile(np.stack([base[k] for k in IONS], axis=-1), (2*grid.n**2, 1, 1))

    def exchange(self, gas, dz, dt):
        # Exact two-cell diffusion with equal and opposite column increments.
        a = gas[:, -1, SHARED]
        b = self.y[:, 0, :6]
        inv = 1/dz+1/u.DZ[0]
        moved = (b-a)*(-np.expm1(-20.*dt*inv/(dz+u.DZ[0]))/inv)
        gas[:, -1, SHARED] += moved/dz
        b -= moved/u.DZ[0]

    def step(self, gas, dz, mu, scale, wind, dt, substeps=1):
        self.exchange(gas, dz, dt/2)
        y = self.y
        vertical(y, dt/2)
        primary, secondary = euv(y, mu, scale)
        j = primary+secondary[..., None]
        charge = max(react(y, j, dt/substeps, self.workers) for _ in range(substeps))
        vertical(y, dt/2)
        n = self.g.n
        ions = y[:, :, 7:11].T.reshape(4, COUNT, n, 2*n)
        bg = y[..., :3].sum(-1).T.reshape(COUNT, n, 2*n)
        drift, maps, diag = electric.step(self.g, self.grad, ions, bg, wind, dt)
        y[..., 7:11] = drift.reshape(4, COUNT, -1).T
        y[..., 11] = y[..., 7:11].sum(-1)
        self.exchange(gas, dz, dt/2)
        return charge, diag["current_residual"], diag["joule_W_m2"]

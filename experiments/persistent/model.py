"""Translate the existing neutral network and spectral datasets to checked native arrays."""
import ctypes as ct
from functools import lru_cache
from pathlib import Path
import numpy as np
from scipy.constants import Boltzmann
from experiments.coupled import tiles, column, kinetics
from experiments.continuum import infrared, projection
from experiments.continuum.joint import photodata, coupled, radiation

MECH = kinetics.MECH
NAMES = MECH.species
PHOTO = tuple(r["photolysis_id"] for r in MECH.reactions if r["kind"] == "photolysis")
GASES = tuple(sorted(set(photodata.PHOTOLYSIS_CHANNELS.values())))
LIB = Path("build/persistent.so")
ARRAY = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
INTS = np.ctypeslib.ndpointer(dtype=np.int32, flags="C_CONTIGUOUS")
LOW, HIGH = 160, 360


class Reaction(ct.Structure):
    _fields_ = [("meta", ct.c_int*14), ("coef", ct.c_double*11)]


def kinetic_record(r, i):
    def arr(rate):
        n = rate.get("n", 0.)
        return [rate.get("A_SI", 0.)*(300./rate.get("Tref_K", 300.))**n, n, rate.get("B_K", 0.)]

    ids = np.flatnonzero(MECH.stoichiometry[:, i])
    if len(ids) > 4 or MECH.reactant_orders[:, i].sum() > 3 or not len(ids):
        raise ValueError("Mechanism outside native limits")
    collider = r.get("collider", "M")
    bath = 22 if collider == "M" else NAMES.index(collider)
    kind = {"third_body": 1, "falloff": 2}.get(r["kind"], 0)
    if kind:
        np.testing.assert_array_equal(MECH.collider_matrix[i], np.ones(22) if bath == 22 else np.eye(22)[bath])
    fc = r.get("Fc", 1.)
    water = r.get("water_enhancement", {})
    data = Reaction()
    data.meta[:6] = [*kinetics.INDICES[i], bath, kind, len(ids)]
    data.meta[6:6+len(ids)] = list(ids)
    data.meta[10:10+len(ids)] = MECH.stoichiometry[ids, i].astype(int).tolist()
    data.coef[:] = [*arr(r.get("rate", r.get("low_rate", {}))), *arr(r.get("high_rate", {})),
                    -fc["exp_minus_T_over_K"] if isinstance(fc, dict) else fc,
                    *(r.get("valid_T_K") or (1., 1.e4)), water.get("A_m3", 0.), water.get("B_K", 0.)]
    return data


@lru_cache(maxsize=1)
def native():
    if (len(NAMES), len(MECH.reactions), len(PHOTO), len(GASES), NAMES[12], NAMES[5]) != (
            22, 75, 17, 12, "H2O", "O3") or any(r["kind"] != "photolysis" for r in MECH.reactions[-17:]):
        raise ValueError("Unsupported network")
    lib = ct.CDLL(str(LIB.resolve()))
    if ct.sizeof(Reaction) != lib.record_size():
        raise ValueError("Native structure mismatch")
    record = (Reaction*75)(*(kinetic_record(r, i) for i, r in enumerate(MECH.reactions)))
    lib.derivative.argtypes = [ct.POINTER(Reaction), ct.c_double, ARRAY, ARRAY, ARRAY]
    lib.derivative.restype = None
    lib.box.argtypes = [ct.POINTER(Reaction), ct.c_double, ARRAY, ARRAY, ct.c_double]
    return lib, record


def box(t, photo, state, dt=None):
    lib, record = native()
    y, j = [np.array(a, dtype=float, order="C", copy=True) for a in (state, photo)]
    if not (y.shape == (22,) and j.shape == (17,) and min(j.min(), y.min()) >= 0 and
            np.isfinite(y).all() and np.isfinite(j).all() and LOW <= t <= HIGH):
        raise ValueError("Invalid kinetic input")
    if dt is None:
        out = np.empty_like(y)
        lib.derivative(record, t, j, y, out)
        return out
    if not (np.isfinite(dt) and dt > 0) or lib.box(record, t, j, y, dt) < 0:
        raise ArithmeticError("Implicit reaction solve failed")
    return y


def atmosphere(layers):
    if layers == 39:
        z = tiles.Z
    elif layers > 0 and layers % 20 == 0:
        base = np.r_[np.arange(0., 41000., 2500.), 50000., 60000., 80000., 100000.]
        z = np.interp(np.linspace(0, 20, layers+1), np.arange(21), base)
    else:
        raise ValueError("Choose 39 layers or positive multiples of 20")
    t, air, state = column.atmosphere(z)
    return z, t, air, np.stack([state[k] for k in NAMES], axis=1)


@lru_cache(maxsize=4)
def spectral(stride):
    # All native photolysis cross sections and yields enter the band weights.
    w = tiles.WAVES
    if stride < 1:
        raise ValueError("Spectral stride")
    index = np.unique(np.r_[np.arange(0, len(w), stride), len(w)-1])
    knots = w[index]
    temp = np.arange(LOW, HIGH+1, 2.)
    native_w = projection.instant.native(knots)
    mat = projection.interpolation(knots, native_w).T
    solar = photodata.solar_spectrum(native_w)
    wt = coupled.spectral_weights(native_w)
    photons = wt*solar["photon_flux_m2_s_nm"]
    energy = mat @ (wt*solar["solar_irradiance_W_m2_nm"])
    norm = mat @ photons
    out = np.empty((len(temp), len(knots), 29))
    for start in range(0, len(temp), 16):
        ix = slice(start, start+16)
        sig, _ = photodata.cross_sections(native_w, temp[ix], temperature_policy="clip", return_diagnostics=True)
        quantum, _ = photodata.quantum_yields(native_w, temp[ix], temperature_policy="clip", return_diagnostics=True)
        for a, gas in enumerate(GASES):
            out[ix, :, a] = ((mat @ (photons*sig[gas]).T).T/np.maximum(norm, 1.e-100))
        for a, key in enumerate(PHOTO):
            v = photons*sig[photodata.PHOTOLYSIS_CHANNELS[key]]*quantum[key]
            out[ix, :, a+12] = (mat @ v.T).T
    ray = radiation.rayleigh_cross_section(knots, uv_policy="lambda4")
    if not np.isfinite(out).all() or out.min() < 0 or np.any(energy < 0):
        raise ArithmeticError("Invalid spectra")
    return out, np.stack((energy, ray), axis=1), np.array([NAMES.index(k) for k in GASES], np.int32)


def longwave(z, t, air, state):
    p = air*Boltzmann*t
    n = np.count_nonzero(p >= infrared.load("gas")["press_ref"][-1])
    dry = air[:n]-state[:n, 12]
    mix = {k.lower(): state[:n, NAMES.index(k)]/dry for k in ("H2O", "O3", "N2O", "CO2", "N2", "O2", "NO2")}
    mix.update(ch4=1.9e-6, co=1.e-7)
    args = (p[:n], t[:n], dry*np.diff(z)[:n]*1.e-4)
    full, frac = infrared.gas_optics(*args, mix)
    background, _ = infrared.gas_optics(*args, dict(mix, o3=np.zeros(n)))
    base = np.minimum(full, background)
    sel = (full > base).any(0)
    opt = np.stack((base, (full-base)/state[:n, 5, None]), axis=-1)
    emit = infrared.planck(np.arange(160., 356.)[:, None], frac)
    return np.ascontiguousarray(opt[:, sel]), np.ascontiguousarray(emit[:, :, sel])


class Chemistry:
    def __init__(self, n, layers, stride, dt, workers):
        if n < 2 or layers < 1 or workers < 1 or not dt > 0 or GASES[-1] != "O3":
            raise ValueError("Chemistry configuration")
        self.cells, self.dt, self.workers = 2*n*n, dt, workers
        z, t, air, state = atmosphere(layers)
        self.z, self.t, self.air, self.dz = z, t, air, np.diff(z)
        self.state = np.tile(state, (4, self.cells, 1, 1))
        self.stats = np.empty((4, self.cells, 4))
        self.opt, self.emit = longwave(z, t, air, state)
        self.spec, self.solar, self.ids = spectral(stride)
        nl, ng = self.opt.shape[:2]
        if (self.emit.shape != (196, nl, ng) or not 1 <= nl <= layers or self.spec.shape != (101, len(self.solar), 29)
                or self.solar.shape[1] != 2 or self.ids.shape != (12,) or self.state.shape != (4, self.cells, layers, 22)):
            raise ValueError("Invalid native array layout")
        self.lib, self.record = native()
        self.lib.advance.argtypes = ([ct.POINTER(Reaction)]+[ct.c_int]*4+[ct.c_double, INTS]
                                     +[ARRAY]*9+[ct.c_int]*2+[ARRAY]*4)

    def update(self, ground, albedo, mu, scale, detailed=False):
        ground, albedo, mu, scale = [np.ascontiguousarray(x, float) for x in (ground, albedo, mu, scale)]
        t = self.t+np.exp(-self.z[:-1]/6500.)*(ground[:, :, None]-2.-self.t[0])
        if (any(x.shape != self.stats.shape[:2] for x in (ground, albedo, mu, scale))
                or self.state.shape != (4, self.cells, len(self.t), 22)
                or not (160 <= t.min() <= t.max() <= 355 and 160 <= ground.min() <= ground.max() <= 355)
                or not (0 < mu.min() <= mu.max() <= 1 and 0 <= scale.min() <= scale.max() < 5
                        and 0 <= albedo.min() <= albedo.max() <= 1)):
            raise ValueError("Invalid column input")
        nl, ng = self.opt.shape[:2]
        if detailed:
            from .thermal import feedback
            longwave_delta = feedback(self, ground, t)
            ng = 0
        err = self.lib.advance(self.record, self.cells, len(self.t), len(self.solar), self.workers, self.dt,
                               self.ids, self.spec, self.solar, self.dz, self.air, t, mu, scale, self.state,
                               self.stats, nl, ng, self.opt, self.emit, ground, albedo)
        if detailed:
            self.stats[1::2, :, 1] = longwave_delta
        if err or not (np.isfinite(self.state).all() and self.state.min() >= 0 and np.isfinite(self.stats).all()):
            raise ArithmeticError(f"Chemistry failure, cell {err-1}")
        return self.stats

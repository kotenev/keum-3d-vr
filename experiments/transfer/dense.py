"""Direct integration at every native knot, with no interpolation of actinic flux."""
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
import argparse
import ctypes
import math
import numpy as np

from labs.concave.advanced import chemistry, coupled, photodata, radiation
from experiments.ozone import adaptive, instant, midpoint, nested
from experiments.ozone.adaptive import bind, model
from experiments.profiles.collect import ROOT

CPP = Path(__file__).with_name("two_stream.cpp")
LIB = Path("build/two_stream.so")


@lru_cache(maxsize=1)
def geometry(edges, zenith):
    z = np.asarray(edges)
    n = len(z)-1
    nodes, weights = np.polynomial.legendre.leggauss(8)
    pos = np.concatenate([(np.arange(k)[:, None]+(nodes+1)/2)/k for k in range(1, 17)])
    paths = np.empty((n, 136, n, 8))
    def lengths(points):
        return adaptive.backend._paths(points, z, zenith, 6371000.)[0]
    for i, dz in enumerate(np.diff(z)):
        p = lengths((z[i]+pos*dz).ravel())
        paths[i] = p.reshape(136, 8, n).transpose(0, 2, 1)
    return paths, weights, lengths(z[:1])[0]


@lru_cache(maxsize=1)
def kernel():
    library = ctypes.CDLL(str(LIB.resolve()))
    fun = library.column
    fun.argtypes = [ctypes.c_int]*2+[ctypes.c_double]*2+[np.ctypeslib.ndpointer(
        dtype=np.float64, flags="C_CONTIGUOUS")]*11
    fun.restype = ctypes.c_int
    return fun


def flux(c, z, w, temp, air, state, solar, emission):
    if (c.n_streams != 2 or c.cloud_liquid_water_g_m3 or c.direct_geometry != "spherical"
            or c.solar_elevation_deg <= 0 or c.upper_boundary_screen != "none"):
        raise ValueError("Daylight two-stream clear sky only")
    opt = coupled.build_optics(c, z, w, temp, air, state)
    zenith = 90-c.solar_elevation_deg
    mu0 = math.cos(math.radians(zenith))
    sca = opt["scattering_m_inv"]
    ext = sca+opt["absorption_m_inv"]
    ray = air[:, None]*radiation.rayleigh_cross_section(w, uv_policy="lambda4")
    f = np.clip(1-ray/sca, 0, 1)
    basis = adaptive.basis((-.5, .5), mu0, c.aerosol_asymmetry)
    phase = np.array([[a[0, 0], a[0, 1], a[0, 2], a[1, 2]] for a in basis])
    incident = solar*c.solar_scale*w*1e-9/(radiation.PLANCK*radiation.LIGHT_SPEED)
    n, m = len(z)-1, len(w)
    mats = [np.ascontiguousarray(a.T, dtype=float) for a in (ext, sca, f, emission)]
    if (not (0 < n <= 1024 and 1 < m <= 8192) or incident.shape != (m,) or
            any(a.shape != (m, n) or not np.isfinite(a).all() for a in mats)):
        raise ValueError("Invalid kernel arrays")
    out = np.zeros((m, n))
    status = kernel()(n, m, mu0, c.surface_albedo, np.diff(z), *geometry(tuple(z), zenith),
                      phase, np.ascontiguousarray(incident, dtype=float), *mats, out)
    if status:
        raise ArithmeticError(f"Adding method failed, stage {status}")
    return out.T


def check():
    c, z, w, temp, air, state = instant.initial(2)
    mechanism = chemistry.load_mechanism()
    solar = np.asarray(photodata.solar_spectrum(w)["solar_irradiance_W_m2_nm"])
    error = []
    for scale in (0., 1.):
        x = dict(state, O1D=scale*air*1e-14)
        ref = adaptive.fast_state(c, z, w, temp, air, x, solar, 35., mechanism)
        lines = ref[2]
        emission = coupled.emission_spectrum(lines, w, len(temp))[0]
        trial = flux(c, z, w, temp, air, x, solar, emission)
        expected = ref[0]["actinic_photon_flux_m2_s_nm"]
        rel = float(np.max(abs(trial-expected))/np.max(expected))
        per_wave = float(np.max(abs(trial-expected).max(0)/np.maximum(expected.max(0), 1.)))
        if not (rel < 1e-10 and per_wave < 1e-9):
            raise ArithmeticError((rel, per_wave))
        error.append(dict(emitting=bool(scale), relative_max=rel, worst_wave=per_wave))
    return error


def dense_state(c, z, w, temp, air, state, solar, elevation, mechanism):
    lines = chemistry.emission_from_concentrations(state, temp, mechanism=mechanism)
    emission, missing = coupled.emission_spectrum(lines, w, len(temp))
    if missing or elevation != c.solar_elevation_deg:
        raise ValueError("Unexpected illumination")
    rates = {k: np.zeros(len(temp)) for k in photodata.PHOTOLYSIS_CHANNELS}
    # Each trapezoid belongs to one block. Endpoints are shared, lines were
    # deposited with the weights of the global grid before partitioning.
    for i in range(0, len(w)-1, 1000):
        s = slice(i, i+1001)
        field = flux(c, z, w[s], temp, air, state, solar[s], emission[:, s])
        j, _ = photodata.photolysis_rates(w[s], temp, field, temperature_policy="clip",
                                         refine=False, return_diagnostics=True)
        for k in rates:
            rates[k] += j[k]
    return None, rates


def run(task):
    directory, level = task
    p = midpoint.plan()["tasks"]["mid_n4"]
    code = [model.sha(f.read_bytes()) for f in (Path(__file__), CPP)]

    class Dense(model.AlignedExperiment):
        def grids(self):
            z, w = super().grids()
            lines = [557.734, 297.229, 630.0304, 636.3776, 639.1733]
            return z, nested.refine(np.unique(np.r_[instant.native(w), lines]), level)

    config = Dense.from_dict(p)
    local = SimpleNamespace(AlignedExperiment=Dense, canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=dense_state))
    fields = bind(midpoint.simulate, model=local)(p)
    model.require(code == [model.sha(f.read_bytes()) for f in (Path(__file__), CPP)], "Code changed")
    model.write_new(directory/f"dense_{level}.json", dict(fields=fields, level=level,
                    nodes=len(config.grids()[1]), sha256=model.canonical(fields), code=code))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"transfer")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    errors = check()
    print(errors, flush=True)
    if not args.check:
        model.write_new(args.folder/"equivalence.json", errors)
        with ProcessPoolExecutor(args.workers) as pool:
            list(pool.map(run, [(args.folder, i) for i in (8, 4, 2, 1)]))

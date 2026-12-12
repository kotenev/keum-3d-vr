"""Initial gross photodissociations per area and second, with no emission at t=0."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from labs.concave.advanced import chemistry, photodata, spectral
from .adaptive import DEFAULT, backend, bind, coupled, midpoint, mixture, model, radiation
from .nested import refine

LEVELS = (1, 2, 4, 8)
CHANNELS = ("J_O3_O2_O", "J_O3_O2_O1D")


def native(seed):
    tables = photodata._read("photochemical_spectra.json")["tables"]
    arrays = [np.asarray(t["wavelengths_nm"]) for t in tables.values()]
    edges = np.unique(np.r_[spectral.BREAKPOINTS_NM, 422., 585., 640.,
                            np.concatenate([a[[0, -1]] for a in arrays])])
    solar = photodata._read("solar_reference.json")["wavelengths_nm"]
    w = np.unique(np.r_[seed, solar, np.concatenate(arrays), edges,
                        np.nextafter(edges, -np.inf), np.nextafter(edges, np.inf)])
    return w[(w >= seed[0]) & (w <= seed[-1])]


def composite(n):
    if n < 4 or n % 4:
        raise ValueError(n)
    pieces = n//4
    x, w = np.polynomial.legendre.leggauss(2)
    u = ((np.arange(pieces)[:, None]+(1+x)/2)/pieces).ravel()
    v = np.tile(w/(2*pieces), pieces)
    return np.r_[-u[::-1], u], np.r_[v[::-1], v]


def initial(n):
    c = model.AlignedExperiment.from_dict(dict(midpoint.plan()["tasks"]["mid_n4"], n_streams=n))
    z, w = c.grids()
    ref = photodata.reference_atmosphere(z, vertical_profile_policy=c.vertical_profile_policy)
    t = np.asarray(ref["T_K"])
    air = np.asarray(ref["air_number_density_m3"])
    state = ref["concentrations_m3"]
    lines = chemistry.emission_from_concentrations(state, t, mechanism=chemistry.load_mechanism())
    model.require(all(not np.any(line["photons_m3_s"]) for line in lines), "Unexpected emission")
    return c, z, w, t, air, state


def solve(inputs, waves, quadrature):
    c, z, _, t, air, state = inputs
    optics = coupled.build_optics(c, z, waves, t, air, state)
    kernel = bind(backend.batched._solve_wavelength, _redistribution=mixture(c, z, waves, air))
    adapter = SimpleNamespace(**{**vars(radiation),
        "solve_column": bind(radiation.solve_column, angular_quadrature=quadrature)})
    solve_column = bind(backend.solve_column, radiation=adapter, _kernel=kernel)
    result = solve_column(z_edges_m=z, wavelengths_nm=waves,
        solar_irradiance_W_m2_nm=np.asarray(photodata.solar_spectrum(waves)["solar_irradiance_W_m2_nm"]),
        absorption_m_inv=optics["absorption_m_inv"], scattering_m_inv=optics["scattering_m_inv"],
        solar_zenith_deg=90-c.solar_elevation_deg, phase_function=optics["phase_function"],
        surface_albedo=c.surface_albedo, n_streams=c.n_streams, direct_geometry=c.direct_geometry,
        max_layer_optical_depth=.75, max_subdivisions=16)
    return result["actinic_photon_flux_m2_s_nm"]


def measure(inputs, w, flux):
    _, z, _, temp, _, state = inputs
    j, _ = photodata.photolysis_rates(w, temp, flux, temperature_policy="clip",
                                    return_diagnostics=True, refine=False)
    return np.array([np.dot(state["O3"]*j[k], np.diff(z)) for k in CHANNELS])


def angular(task):
    name, n = task
    data = initial(n)
    w = data[2]
    func = {"gauss": radiation.angular_quadrature, "composite": composite}[name]
    return measure(data, w, solve(data, w, func)).tolist()


def spectral_block(chunk):
    data = initial(2)
    fine = refine(chunk, 8)
    flux = solve(data, fine, radiation.angular_quadrature)
    result = []
    for r in LEVELS:
        w = refine(chunk, r)
        indices = np.searchsorted(fine, w)
        model.require(np.array_equal(w, fine[indices]), "Not nested")
        result.append(measure(data, w, flux[:, indices]))
    return np.array(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=DEFAULT)
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    code = model.sha(Path(__file__).read_bytes())
    seed = initial(2)[2]
    nodes = native(seed)
    jobs = [(name, n) for name in ("gauss", "composite") for n in (32, 16, 8, 4)]
    chunks = [nodes[i:i+161] for i in range(0, len(nodes)-1, 160)]
    print(len(chunks), len(nodes), flush=True)
    with ProcessPoolExecutor(args.workers) as pool:
        angles = [pool.submit(angular, job) for job in jobs]
        blocks = []
        for i, block in enumerate(pool.map(spectral_block, chunks)):
            blocks.append(block)
            print("block", i, flush=True)
        result = dict(code=code, channels=CHANNELS, unit="m^-2 s^-1",
                      angular_nodes=len(seed), angular={f"{k}_{n}": f.result()
                                                       for (k, n), f in zip(jobs, angles)},
                      spectral_streams=2, spectral=np.sum(blocks, axis=0).tolist(),
                      nodes=[len(refine(nodes, r)) for r in LEVELS],
                      native_grid_sha256=model.canonical(nodes.tolist()))
    model.require(code == model.sha(Path(__file__).read_bytes()), "Changed code")
    model.write_new(args.folder/"instant.json", result)

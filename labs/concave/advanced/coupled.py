"""Reproducible radiation–chemistry–vertical-transport initial-value experiments.

Temperature and background density are prescribed climatological fields. Radiation
is re-solved after chemical/transport changes; the macro splitting interval is
explicit and must be refined independently of the stiff chemistry tolerances.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import platform
import time

import numpy as np
import scipy

from . import chemistry, colour, dynamics, mie, photodata, radiation
from .settings import Experiment, SCHEMA, json_ready, spectral_weights

ROOT = Path(__file__).resolve().parents[3]
MODEL_VERSION = "2.2.0"
H = 6.62607015e-34
C = 299792458.0
KB = 1.380649e-23
NA = 6.02214076e23


def source_binding():
    """Bind implementation, bundled reference evidence and viewer; omit build outputs."""
    paths = []
    for path in (ROOT/"labs/concave/advanced").rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix not in {".pyc", ".pyo"}:
            paths.append(path)
    for name in ("demos/atmosphere-lab.html", "demos/atmosphere-lab.css",
                 "demos/atmosphere-lab.mjs"):
        if (ROOT/name).is_file():
            paths.append(ROOT/name)
    bindings = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(paths)}
    digest = hashlib.sha256(json.dumps(bindings, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"sha256": digest, "files_sha256": bindings}


@lru_cache(maxsize=12)
def _droplet_optics(wavelength_tuple, radius_um):
    wavelengths = np.array(wavelength_tuple)
    index = mie.water_refractive_index(wavelengths, outside="nearest")
    # Resolve the forward diffraction peak on an angular rather than uniform-mu grid.
    theta = np.unique(np.r_[0, np.geomspace(1e-5, .15, 700), np.linspace(.15, np.pi, 700)])
    cosine = np.cos(theta)[::-1]
    ext, sca, asymmetry, phases = [], [], [], []
    for wavelength, refractive_index in zip(wavelengths, index):
        result = mie.mie_sphere(radius_um*1e-6, float(wavelength), complex(refractive_index),
                                cos_angles=cosine)
        cross = result["cross_sections_m2"]
        ext.append(cross["extinction"])
        sca.append(cross["scattering"])
        asymmetry.append(result["g"])
        phases.append(result["phase_4pi"])
    return np.array(ext), np.array(sca), np.array(asymmetry), cosine, np.array(phases)


def build_optics(config, z_edges_m, wavelengths_nm, temperature_K, air_number_density_m3,
                 concentrations_m3):
    """Combine measured gas absorption, molecular scattering and particle optics."""
    wavelengths = np.asarray(wavelengths_nm)
    z = (np.asarray(z_edges_m[:-1])+z_edges_m[1:])/2
    dz = np.diff(z_edges_m)
    gas_absorption, gas_diagnostics = photodata.absorption_coefficients(
        wavelengths, temperature_K, concentrations_m3,
        temperature_policy=config.temperature_policy, return_diagnostics=True)
    rayleigh_cross = radiation.rayleigh_cross_section(wavelengths, uv_policy="lambda4")
    molecular = air_number_density_m3[:, None]*rayleigh_cross[None, :]
    # A prescribed aerosol climatology; its measured AOD/Angstrom/SSA/g can be
    # replaced by user inputs. This is not a prediction of aerosol composition.
    if config.vertical_profile_policy == "conservative":
        from .column_profiles import normalized_exponential_cell_means
        aerosol_shape = normalized_exponential_cell_means(z_edges_m, 1200.0)
    else:
        aerosol_shape = np.exp(-z/1200)
        aerosol_shape /= np.sum(aerosol_shape*dz)
    aerosol_ext = (aerosol_shape[:, None]*config.aerosol_optical_depth_550
                   *(wavelengths[None, :]/550)**(-config.aerosol_angstrom))
    aerosol_sca = aerosol_ext*config.aerosol_single_scattering_albedo
    cloud_sca = np.zeros_like(molecular)
    cloud_ext = np.zeros_like(molecular)
    cloud_lwc = np.zeros(len(z))
    cloud_meta = {"enabled": False}
    angular_table = None
    if config.cloud_liquid_water_g_m3 > 0:
        fraction = np.maximum(0, np.minimum(z_edges_m[1:], config.cloud_base_m+config.cloud_thickness_m)
                              - np.maximum(z_edges_m[:-1], config.cloud_base_m))/dz
        cloud_lwc = fraction*config.cloud_liquid_water_g_m3*1e-3
        droplets = dynamics.cloud_droplet_properties(cloud_lwc, config.droplet_radius_um*1e-6)
        # A spherical monodisperse droplet population is explicit; size-distribution
        # integration may be supplied by summing independent Mie populations.
        number = np.asarray(droplets["number_density_m3"])
        ext, sca, g, cosine, phase = _droplet_optics(tuple(wavelengths), config.droplet_radius_um)
        cloud_ext, cloud_sca = number[:, None]*ext, number[:, None]*sca
        angular_table = (cosine, phase)
        cloud_meta = {
            "enabled": True, "liquid_water_kg_m3": cloud_lwc,
            "liquid_water_path_kg_m2": float(np.sum(cloud_lwc*dz)),
            "droplet_number_m3": number, "effective_radius_m": config.droplet_radius_um*1e-6,
            "phase_model": "Lorenz-Mie sphere series, positive tabulated angular phase",
            "asymmetry_by_wavelength": g,
            "water_index_policy": "nearest",
            "water_index_outside_measured_range_nm": wavelengths[wavelengths < 200],
            "microphysical_state": "prescribed condensate; no prognostic global weather",
        }
    scattering = molecular+aerosol_sca+cloud_sca
    absorption = gas_absorption+(aerosol_ext-aerosol_sca)+(cloud_ext-cloud_sca)
    # Round-off in Qext-Qsca may be tiny and negative only at the arithmetic scale.
    if np.min(absorption) < -1e-13*max(1.0, float(np.max(gas_absorption))):
        raise ArithmeticError("Particle optical data produced negative absorption")
    absorption = np.maximum(0, absorption)

    def phase_function(cosine, layer, wave):
        mu = np.clip(np.asarray(cosine), -1, 1)
        total = scattering[layer, wave]
        if total == 0:
            return np.ones_like(mu)
        value = molecular[layer, wave]*.75*(1+mu*mu)
        g = config.aerosol_asymmetry
        value = value+aerosol_sca[layer, wave]*(1-g*g)/(1+g*g-2*g*mu)**1.5
        if angular_table is not None and cloud_sca[layer, wave] > 0:
            grid, samples = angular_table
            value = value+cloud_sca[layer, wave]*np.interp(mu, grid, samples[wave])
        return value/total

    result = {
        "absorption_m_inv": absorption, "scattering_m_inv": scattering,
        "gas_absorption_m_inv": gas_absorption, "phase_function": phase_function,
        "cloud": cloud_meta,
        "diagnostics": {
            "gas": gas_diagnostics,
            "molecular_scattering": "Nicolet (1984) formula in valid range; explicit lambda^-4 continuation below 200 nm",
            "rayleigh_extrapolation_wavelengths_nm": wavelengths[wavelengths < 200],
            "aerosol": "prescribed Angstrom optical-depth law, SSA, HG asymmetry and 1.2 km scale height",
        },
    }
    if config.vertical_profile_policy == "conservative":
        result["diagnostics"]["aerosol_vertical_projection"] = {
            "policy": config.vertical_profile_policy,
            "scale_height_m": 1200.0,
            "representation": "Exact cell averages of exp(-z/H), normalized analytically on the specified atmospheric domain",
            "normalized_column_integral": float(np.dot(aerosol_shape, dz)),
        }
    return result


def emission_spectrum(lines, wavelengths_nm, n_layers):
    """Deposit line photons while preserving both photon count and photon energy."""
    waves = np.asarray(wavelengths_nm, float)
    weights = spectral_weights(waves)
    result = np.zeros((n_layers, len(waves)))
    outside = []
    for line in lines:
        wavelength = float(line["wavelength_nm"])
        photons = np.asarray(line["photons_m3_s"], float)
        if photons.shape != (n_layers,) or np.any(photons < 0) or not np.all(np.isfinite(photons)):
            raise ValueError("Invalid line emission array")
        if not waves[0] <= wavelength <= waves[-1]:
            outside.append({"name": line["name"], "wavelength_nm": wavelength})
            continue
        index = int(np.searchsorted(waves, wavelength))
        if index < len(waves) and waves[index] == wavelength:
            result[:, index] += photons/weights[index]
        else:
            lo, hi = index-1, index
            # Harmonic interpolation conserves energy hc/lambda as well as photons.
            low_fraction = (1/wavelength-1/waves[hi])/(1/waves[lo]-1/waves[hi])
            result[:, lo] += low_fraction*photons/weights[lo]
            result[:, hi] += (1-low_fraction)*photons/weights[hi]
    return result, outside


def _element_columns(concentrations, z_edges, mechanism):
    totals = chemistry.element_totals(concentrations, mechanism=mechanism)
    dz = np.diff(z_edges)
    return {element: float(np.dot(np.asarray(values), dz)) for element, values in totals.items()}


def _radiation_state(config, z_edges, wavelengths, temperature, air, concentrations, solar, elevation, mechanism,
                     upper_screen=None):
    optics = build_optics(config, z_edges, wavelengths, temperature, air, concentrations)
    lines = chemistry.emission_from_concentrations(concentrations, temperature, mechanism=mechanism)
    emission, outside = emission_spectrum(lines, wavelengths, len(temperature))
    result = radiation.solve_column(
        z_edges_m=z_edges, wavelengths_nm=wavelengths,
        solar_irradiance_W_m2_nm=solar*config.solar_scale,
        absorption_m_inv=optics["absorption_m_inv"],
        scattering_m_inv=optics["scattering_m_inv"],
        solar_zenith_deg=90-elevation, phase_function=optics["phase_function"],
        surface_albedo=config.surface_albedo, emission_photons_m3_s_nm=emission,
        n_streams=config.n_streams, direct_geometry=config.direct_geometry,
        max_layer_optical_depth=.75, max_subdivisions=16,
        direct_external_transmittance=None if upper_screen is None else
            lambda heights, zenith, wave: upper_screen.transmittance(heights, zenith, wavelength_index=wave))
    rates, diagnostics = photodata.photolysis_rates(
        wavelengths, temperature, result["actinic_photon_flux_m2_s_nm"],
        temperature_policy=config.temperature_policy, return_diagnostics=True,
        discontinuity_policy="one_sided" if config.spectral_grid_policy == "source_adaptive" else "legacy")
    return result, rates, lines, optics, {"photolysis": diagnostics, "emission_outside_grid": outside}


def _summary(radiative, lines, concentrations, edges, waves, elapsed, elevation):
    sw, dz = spectral_weights(waves), np.diff(edges)
    line_values = {
        line["name"]: {
            "wavelength_nm": line["wavelength_nm"],
            "vertical_R": float(np.dot(line["photons_m3_s"], dz)/1e10),
            "vertical_unattenuated_radiance_W_m2_sr": float(np.dot(line["power_W_m3"], dz)/(4*np.pi)),
        } for line in lines
    }
    species = {name: float(np.dot(value, dz)) for name, value in concentrations.items()
               if name not in {"N2", "O2", "CO2"}}
    b = radiative["budget"]
    diffuse_input = float(np.dot(b["diffuse_volume_source_input"], sw))
    diffuse_output = float(np.dot(b["diffuse_output_and_absorption"], sw))
    return {
        "time_s": elapsed, "solar_elevation_deg": elevation,
        "surface_direct_W_m2": float(np.dot(radiative["direct_down_flux_W_m2_nm"][0], sw)),
        "surface_diffuse_W_m2": float(np.dot(radiative["diffuse_down_flux_W_m2_nm"][0], sw)),
        "top_upward_W_m2": float(np.dot(radiative["up_flux_W_m2_nm"][-1], sw)),
        "atmospheric_absorption_W_m2": float(np.sum(radiative["absorbed_W_m2_nm"] @ sw)),
        "diffuse_balance_error_W_m2": diffuse_input-diffuse_output,
        "diffuse_balance_relative_error": abs(diffuse_input-diffuse_output)/max(1e-30, diffuse_input, diffuse_output),
        "species_columns_m2": species, "emission_lines": line_values,
    }


def run_experiment(value=None, *, progress=None):
    """Run a bounded case; callback receives phase, fraction, and human-readable text."""
    config = value if isinstance(value, Experiment) else Experiment.from_dict(value)
    config.validate()
    started = time.monotonic()
    initial_source_binding = source_binding()
    z_edges, wavelengths = config.grids()
    reference = photodata.reference_atmosphere(
        z_edges, vertical_profile_policy=config.vertical_profile_policy)
    temperature = np.asarray(reference["T_K"], float)
    air = np.asarray(reference["air_number_density_m3"], float)
    concentrations = {name: np.asarray(values, float).copy()
                      for name, values in reference["concentrations_m3"].items()}
    mechanism = chemistry.load_mechanism()
    solar_data = photodata.solar_spectrum(wavelengths)
    solar = np.asarray(solar_data["solar_irradiance_W_m2_nm"], float)
    if config.spectral_grid_policy == "source_adaptive":
        from dataclasses import replace
        from .spectral import protected_solar_grid
        seed = replace(config, spectral_grid_policy="legacy").grids()[1]
        checked_grid, grid_diagnostics = protected_solar_grid(seed, config.source_relative_tolerance)
        if not np.array_equal(checked_grid, wavelengths):
            raise ArithmeticError("Source-adaptive grid evidence disagrees with used transport grid")
        solar_data["diagnostics"]["source_adaptive_grid"] = grid_diagnostics
    upper_screen = None
    if config.upper_boundary_screen == "reference_o2":
        from .upper_boundary import reference_o2_screen
        upper_screen = reference_o2_screen(wavelengths, geometry=config.direct_geometry)
    initial_columns = _element_columns(concentrations, z_edges, mechanism)
    diffusion_coeff = np.full(len(z_edges), config.eddy_diffusivity_m2_s)
    transport_diagnostics, chemistry_diagnostics = [], []
    history = []
    total_time = config.duration_s+config.preillumination_s
    completed = 0.0
    last_details = None

    def notify(phase, elapsed, text):
        if progress:
            progress({"phase": phase, "fraction": min(.99, elapsed/max(1, total_time)), "message": text})

    def advance(dt, elevation, label):
        nonlocal concentrations, completed, last_details
        notify(label, completed, "Перенос, спектр и химические реакции")
        if config.eddy_diffusivity_m2_s:
            first = dynamics.diffuse_column(concentrations, z_edges, air, diffusion_coeff, dt/2)
            concentrations = first["concentrations_m3"]
            transport_diagnostics.append(first["budgets"])
        r, rates, lines, optics, details = _radiation_state(
            config, z_edges, wavelengths, temperature, air, concentrations, solar, elevation, mechanism, upper_screen)
        solved = chemistry.integrate_chemistry(
            concentrations, temperature, rates, dt, mechanism=mechanism,
            temperature_policy=config.temperature_policy, rtol=config.chemistry_rtol)
        concentrations = solved["concentrations_m3"]
        chemistry_diagnostics.append(solved["diagnostics"])
        if config.eddy_diffusivity_m2_s:
            last = dynamics.diffuse_column(concentrations, z_edges, air, diffusion_coeff, dt/2)
            concentrations = last["concentrations_m3"]
            transport_diagnostics.append(last["budgets"])
        completed += dt
        last_details = details

    elapsed = 0.
    while elapsed < config.preillumination_s-1e-12:
        dt = min(config.coupling_step_s, config.preillumination_s-elapsed)
        advance(dt, config.preillumination_elevation_deg, "preillumination")
        elapsed += dt
    initial_after_history = {k: v.copy() for k, v in concentrations.items()}
    elapsed = 0.
    while True:
        elevation = config.elevation_at(elapsed)
        notify("radiation", completed, "Пересчёт спектра по текущему составу")
        radiative, rates, lines, optics, details = _radiation_state(
            config, z_edges, wavelengths, temperature, air, concentrations, solar, elevation, mechanism, upper_screen)
        history.append(_summary(radiative, lines, concentrations, z_edges, wavelengths, elapsed, elevation))
        last_details = details
        if elapsed >= config.duration_s-1e-12:
            break
        dt = min(config.coupling_step_s, config.duration_s-elapsed)
        advance(dt, config.elevation_at(elapsed+dt/2), "chemistry")
        elapsed += dt
    final_columns = _element_columns(concentrations, z_edges, mechanism)
    element_drift = {
        name: (final_columns[name]-value)/max(abs(value), 1.0)
        for name, value in initial_columns.items() if name != "charge"
    }
    surface_diffuse = radiative["diffuse_down_flux_W_m2_nm"][0]
    # This colour is hemispheric irradiance under a Lambertian display convention,
    # not a directional sky radiance or a calibrated photograph.
    xyz = colour.spectrum_to_xyz(wavelengths, surface_diffuse/np.pi)
    display = colour.xyz_to_srgb(xyz, exposure=config.display_exposure/10000,
                                tone_map=True)
    warnings = [
        "Temperature and background density are prescribed AFGL climatology; the coupled system is an initial-value experiment.",
        ("The solar spectrum is imposed at the 100 km upper boundary without an external screen."
         if upper_screen is None else
         "A prescribed 100–500 km reference O2 absorption screen attenuates each direct ray. Other thermospheric absorbers, scattering, emission and dynamic feedback remain outside this coupling."),
        "Radiation and chemistry are coupled at the declared macro time step; refine that step independently of BDF tolerances.",
        "The scalar diffuse solver is a 1D column. Its spherical direct-beam option does not imply 3D diffuse transport.",
        "Rayleigh scattering below 200 nm uses an explicit lambda^-4 continuation, not a resolved resonance spectrum.",
        "Aerosol composition and size distribution are not inferred from the Angstrom/SSA/HG inputs.",
        "Display colour is integrated diffuse irradiance divided by pi, not a rendered directional sky or measured camera colour.",
        "No empirical confirmation of a concave Earth follows from this calculation.",
    ]
    if config.cloud_liquid_water_g_m3:
        warnings += [
            "Cloud droplets use the measured Hale water index at 200 nm and above; shorter wavelengths use the explicit nearest-boundary continuation.",
            "Condensate in this column is prescribed. Prognostic saturation adjustment and 3D cloud advection are separate modules.",
            "The forward Mie peak requires angular-convergence checks; a small linear-system residual does not certify angular resolution.",
        ]
    result = {
        "schema": SCHEMA, "model_version": MODEL_VERSION, "status": "completed",
        "runtime": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
        "parameters": config.to_dict(), "source_binding": initial_source_binding,
        "grid": {"z_edges_m": z_edges, "z_centres_m": (z_edges[:-1]+z_edges[1:])/2,
                 "wavelengths_nm": wavelengths},
        "background": {"temperature_K": temperature, "pressure_Pa": reference["pressure_Pa"],
                       "number_density_m3": air, "provenance": reference.get("diagnostics")},
        "upper_boundary": {"mode": config.upper_boundary_screen, "enabled": upper_screen is not None,
                           "diagnostics": None if upper_screen is None else upper_screen.diagnostics,
                           "final_boundary": None if upper_screen is None else upper_screen.boundary_report(90-elevation)},
        "initial_concentrations_m3": initial_after_history,
        "concentrations_m3": concentrations, "photolysis_rates_s1": rates,
        "emission_lines": lines, "radiation": radiative, "history": history,
        "optics": {k: v for k, v in optics.items() if k != "phase_function"},
        "display": {"kind": "diffuse_hemispheric_irradiance_divided_by_pi",
                    "reference_luminance_cd_m2": 10000, "XYZ": xyz, **display},
        "diagnostics": {
            "initial_element_columns_m2": initial_columns,
            "final_element_columns_m2": final_columns,
            "relative_element_column_drift": element_drift,
            "charge_column_change_m2": final_columns.get("charge", 0)-initial_columns.get("charge", 0),
            "chemistry_steps": chemistry_diagnostics, "transport_steps": transport_diagnostics,
            "final_photodata": last_details, "solar": solar_data.get("diagnostics"),
            "time_integrator": "Strang transport splitting; frozen-midpoint-radiation BDF chemistry with explicit macro-step refinement",
            "resolution_convergence_tested": False, "elapsed_wall_s": time.monotonic()-started,
            "source_unchanged_during_run": initial_source_binding == source_binding(),
            "observational_validation": False,
        },
        "warnings": warnings,
    }
    if progress:
        progress({"phase": "completed", "fraction": 1.0, "message": "Расчёт завершён"})
    return json_ready(result)

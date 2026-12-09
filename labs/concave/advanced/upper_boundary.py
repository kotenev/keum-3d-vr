"""One-way absorption by a prescribed atmosphere above the neutral column.

The packaged NRLMSISE-00 density scenario covers 100--500 km. Its O2 column
can attenuate the neutral calculation with the already packaged NCAR O2
table (116.65--240 nm). This is a limited absorption screen, not a joined
thermosphere/mesosphere climatology, temperature-dependent O2 line model,
or coupled ionosphere. Missing species/spectral data are exposed explicitly.

An independent EUVAC entrypoint keeps all 37 integrated photon bins, including
zero-width line bins. It never interpolates these bins onto the per-nm grid.

Primary sources and exact upstream versions are retained with the packaged
data. Model scope: Picone et al. (2002), doi:10.1029/2002JA009430; Richards
et al. (1994), doi:10.1029/94JA00518. NCAR's O2_1 table is explicitly a
coarse reference, not the Schumann--Runge line treatment discussed by Ji
et al. (2024), doi:10.1029/2023JD040610.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path

import numpy as np

from . import photodata
from .ionosphere import ABSORBERS, euvac_spectrum


DATA = Path(__file__).with_name("data")
EARTH_RADIUS_M = 6371000.0
PLANCK = 6.62607015e-34
LIGHT_SPEED = 299792458.0


def _json(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {key: _json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json(item) for item in value]
    return value


@lru_cache(maxsize=3)
def _packaged(name):
    """Private immutable-input cache; callers never receive the cached object."""
    content = (DATA / name).read_bytes()
    return json.loads(content), hashlib.sha256(content).hexdigest()


def _edges(value):
    edges = np.asarray(value, float)
    if (edges.ndim != 1 or len(edges) < 2 or len(edges) > 2001
            or not np.isfinite(edges).all() or edges[0] < 0
            or np.any(np.diff(edges) <= 0)):
        raise ValueError("Screen edges must increase, be finite and nonnegative, with at most 2000 layers")
    return edges


def _geometry_inputs(z_m, z_edges_m, solar_zenith_deg, earth_radius_m):
    edges = _edges(z_edges_m)
    z = np.atleast_1d(np.asarray(z_m, float))
    if (z.ndim != 1 or not z.size or not np.isfinite(z).all()
            or np.any(z < 0) or np.any(z > edges[0])):
        raise ValueError("Evaluation points must be finite and between the ground and the screen bottom")
    if z.size * (len(edges)-1) > 5_000_000:
        raise ValueError("Screen path matrix exceeds the supported resource bound")
    if (not np.isscalar(solar_zenith_deg) or not np.isfinite(solar_zenith_deg)
            or not 0 <= solar_zenith_deg <= 180):
        raise ValueError("solar_zenith_deg must be a finite scalar in [0,180]")
    if not np.isscalar(earth_radius_m) or not np.isfinite(earth_radius_m) or earth_radius_m <= 0:
        raise ValueError("earth_radius_m must be a finite positive scalar")
    return z, edges, float(np.cos(np.deg2rad(solar_zenith_deg)))


def spherical_external_path_lengths(z_m, z_edges_m, solar_zenith_deg,
                                    *, earth_radius_m=EARTH_RADIUS_M):
    """Exact positive-ray path through external piecewise constant shells.

    Points are below/on the screen's lower edge. The ray crosses each upper
    shell once on its outward leg, including a twilight ray whose inward leg
    traverses the separately modelled lower atmosphere. The opaque boundary
    is the solid Earth, not the 100-km interface. Consequently a single
    top-boundary attenuation cannot replace this altitude-dependent result.
    """
    z, edges, mu = _geometry_inputs(z_m, z_edges_m, solar_zenith_deg, earth_radius_m)
    radii = earth_radius_m + z
    impact_squared = radii*radii * max(0.0, 1-mu*mu)
    shadowed = (mu < 0) & (impact_squared < earth_radius_m**2)
    shells = earth_radius_m + edges
    roots = np.sqrt(np.maximum(0.0, shells[None, :]**2-impact_squared[:, None]))
    # Rationalized difference avoids subtracting two almost equal roots.
    numerator = np.diff(shells)*(shells[1:]+shells[:-1])
    paths = numerator[None, :] / (roots[:, 1:]+roots[:, :-1])
    paths[shadowed] = 0
    return {"path_lengths_m": paths, "shadowed": shadowed}


class AbsorptionScreen:
    """Spectral Beer--Lambert screen, with explicit immutable optical inputs.

    ``screen(z_points, solar_zenith_deg)`` returns shape (points, wavelengths).
    The optional wavelength_index in ``transmittance`` avoids recomputing a
    whole spectral matrix for a wavelength-by-wavelength radiative solver.
    """

    def __init__(self, z_edges_m, wavelengths_nm, absorption_m_inv, *,
                 geometry="spherical", earth_radius_m=EARTH_RADIUS_M,
                 diagnostics=None):
        edges = _edges(z_edges_m)
        waves = np.asarray(wavelengths_nm, float)
        beta = np.asarray(absorption_m_inv, float)
        if (waves.ndim != 1 or not waves.size or waves.size > 6000
                or not np.isfinite(waves).all() or np.any(waves <= 0)
                or beta.shape != (len(edges)-1, len(waves))
                or not np.isfinite(beta).all() or np.any(beta < 0)):
            raise ValueError("Invalid screen wavelength or layer-by-wavelength absorption array")
        if geometry not in {"spherical", "plane_parallel"}:
            raise ValueError("Unknown screen geometry")
        _geometry_inputs([0], edges, 0, earth_radius_m)
        self.z_edges_m, self.wavelengths_nm, self.absorption_m_inv = edges.copy(), waves.copy(), beta.copy()
        for array in (self.z_edges_m, self.wavelengths_nm, self.absorption_m_inv):
            array.flags.writeable = False
        self.geometry, self.earth_radius_m = geometry, float(earth_radius_m)
        self._diagnostics = _json(deepcopy(diagnostics or {}))
        used_inputs = _json({"z_edges_m": edges, "wavelengths_nm": waves,
                             "absorption_m_inv": beta, "geometry": geometry,
                             "earth_radius_m": self.earth_radius_m})
        input_sha = hashlib.sha256(json.dumps(used_inputs, sort_keys=True, separators=(",", ":"),
                                             allow_nan=False).encode()).hexdigest()
        self._diagnostics.update(
            geometry=geometry, screen_bottom_m=float(edges[0]), screen_top_m=float(edges[-1]),
            layer_count=len(edges)-1, spectral_count=len(waves),
            transfer="One-way direct-beam Beer-Lambert absorption; no upper scattering, emission or diffuse feedback",
            numerical_density_representation="Piecewise constant concentration in each supplied shell",
            optical_inputs_sha256=input_sha,
            above_profile="Vacuum above the final supplied edge; missing overlying column is not estimated",
        )

    @property
    def diagnostics(self):
        return deepcopy(self._diagnostics)

    def _paths(self, z_m, solar_zenith_deg):
        z, edges, mu = _geometry_inputs(z_m, self.z_edges_m, solar_zenith_deg, self.earth_radius_m)
        if self.geometry == "spherical":
            return spherical_external_path_lengths(z, edges, solar_zenith_deg,
                                                   earth_radius_m=self.earth_radius_m)
        lit = mu > 1e-12
        lengths = np.broadcast_to(np.diff(edges)/mu if lit else np.zeros(len(edges)-1),
                                  (len(z), len(edges)-1)).copy()
        return {"path_lengths_m": lengths, "shadowed": np.full(len(z), not lit)}

    def optical_depth(self, z_m, solar_zenith_deg, *, wavelength_index=None):
        geometry = self._paths(z_m, solar_zenith_deg)
        beta = self.absorption_m_inv
        if wavelength_index is not None:
            if (isinstance(wavelength_index, bool) or not isinstance(wavelength_index, (int, np.integer))
                    or not 0 <= wavelength_index < len(self.wavelengths_nm)):
                raise ValueError("wavelength_index is outside the screen spectrum")
            beta = beta[:, wavelength_index]
        tau = geometry["path_lengths_m"] @ beta
        if not np.isfinite(tau).all():
            raise FloatingPointError("Nonfinite upper-boundary optical depth")
        return {"optical_depth": tau, "shadowed": geometry["shadowed"]}

    def transmittance(self, z_m, solar_zenith_deg, *, wavelength_index=None):
        result = self.optical_depth(z_m, solar_zenith_deg, wavelength_index=wavelength_index)
        transmission = np.exp(-result["optical_depth"])
        transmission[result["shadowed"]] = 0
        return transmission

    def __call__(self, z_m, solar_zenith_deg):
        return self.transmittance(z_m, solar_zenith_deg)

    def boundary_report(self, solar_zenith_deg):
        result = self.optical_depth([self.z_edges_m[0]], solar_zenith_deg)
        return _json({"solar_zenith_deg": float(solar_zenith_deg),
                      "boundary_altitude_m": float(self.z_edges_m[0]),
                      "wavelengths_nm": self.wavelengths_nm,
                      "optical_depth": result["optical_depth"][0],
                      "transmittance": self([self.z_edges_m[0]], solar_zenith_deg)[0],
                      "shadowed": result["shadowed"][0], "diagnostics": self.diagnostics})


def _profile_inputs(profile, gases):
    edges = _edges(profile["z_edges_m"])
    count = len(edges)-1
    temperature = np.asarray(profile["temperature_K"], float)
    if temperature.shape != (count,) or not np.isfinite(temperature).all() or np.any(temperature <= 0):
        raise ValueError("Invalid upper-atmosphere temperature profile")
    densities = {}
    for gas in gases:
        density = np.asarray(profile["concentrations_m3"][gas], float)
        if density.shape != (count,) or not np.isfinite(density).all() or np.any(density < 0):
            raise ValueError(f"Invalid upper-atmosphere density for {gas}")
        densities[gas] = density.copy()
    return edges, temperature, densities


def reference_o2_screen(wavelengths_nm, *, geometry="spherical", earth_radius_m=EARTH_RADIUS_M):
    """Build the explicitly partial 100--500 km NCAR/NRLMSISE O2 screen.

    No temperature-dependent cross section, resonant line, missing absorber,
    or spectrum is fabricated. A coefficient of zero outside the tabulated
    range means that absorption is unrepresented, not a measured zero.
    The packaged quiet equatorial equinox scenario does not match the AFGL
    midlatitude-winter lower profile; this is a declared sensitivity model.
    """
    profile, profile_sha = _packaged("ionosphere_reference.json")
    spectra, spectra_sha = _packaged("photochemical_spectra.json")
    edges, temperature, density = _profile_inputs(profile, ("O2",))
    sigma, diagnostics = photodata.cross_sections(
        wavelengths_nm, temperature, species=["O2"], return_diagnostics=True)
    waves = np.asarray(wavelengths_nm, float)
    original_waves = spectra["tables"]["O2_1"]["wavelengths_nm"]
    limits = [float(original_waves[0]), float(original_waves[-1])]
    present = set(profile["concentrations_m3"]) | set(profile.get("untracked_background_m3", {}))
    report = {
        "schema": "keum.upper-boundary-o2-screen.v1", "name": "reference_o2",
        "profile_provenance": profile["provenance"], "profile_model_inputs": profile["model_inputs"],
        "source_files_sha256": {"ionosphere_reference.json": profile_sha,
                                "photochemical_spectra.json": spectra_sha},
        "profile_is_observation": False,
        "lower_profile_consistency": "Not matched: quiet equatorial equinox NRLMSISE upper profile and midlatitude-winter AFGL lower profile",
        "represented_absorbers": ["O2"], "unrepresented_absorbers_in_profile": sorted(present-{"O2"}),
        "tabulated_o2_coverage_nm": limits,
        "outside_tabulated_o2_indices": np.flatnonzero((waves < limits[0]) | (waves > limits[1])),
        "outside_tabulated_o2_policy": "Unrepresented absorption; zero coefficient is not a measured physical zero",
        "vertical_o2_column_m2": float(density["O2"] @ np.diff(edges)),
        "photodata": diagnostics,
        "limitations": [
            "Only O2 absorption is coupled on this neutral grid; other neutral/ionic species and resonant scattering remain absent.",
            "The reference O2 table has no thermospheric temperature/vibrational dependence or resolved Schumann-Runge self-shielding.",
            "The density scenario is held fixed and is not feedback from the evolving neutral or ion chemistry.",
            "No upper-atmosphere emission, scattering, polarization, refraction or thermal-energy feedback is included.",
            "No spectrum or cross sections are invented between the separate EUVAC and neutral solar data domains.",
        ],
    }
    return AbsorptionScreen(edges, waves, density["O2"][:, None]*sigma["O2"],
                            geometry=geometry, earth_radius_m=earth_radius_m, diagnostics=report)


def euv_boundary_spectrum(solar_zenith_deg=0.0, *, f107_sfu=80.0, f107a_sfu=80.0,
                          distance_au=1.0, profile=None, geometry="spherical",
                          earth_radius_m=EARTH_RADIUS_M, incident_photons_m2_s_per_bin=None):
    """Transmit the 37-bin EUVAC beam to the bottom of an explicit profile.

    Photon and representative-bin energy budgets are per unit area normal to
    the ray. They are not horizontal/global budgets. Geometrically blocked
    rays are assigned entirely to occultation; their upstream gas budget is
    not inferred. No absorbed EUV energy is silently added as heat or light.
    """
    packaged, profile_sha = _packaged("ionosphere_reference.json")
    custom = profile is not None
    profile = packaged if profile is None else profile
    edges, _temperature, densities = _profile_inputs(profile, ABSORBERS)
    data, spectral_sha = _packaged("ionosphere_euvac37.json")
    spectrum = euvac_spectrum(f107_sfu, f107a_sfu, distance_au=distance_au)
    incident = np.asarray(spectrum["photons_m2_s_per_bin"] if incident_photons_m2_s_per_bin is None
                          else incident_photons_m2_s_per_bin, float)
    if incident.shape != (37,) or not np.isfinite(incident).all() or np.any(incident < 0):
        raise ValueError("incident_photons_m2_s_per_bin must contain 37 finite nonnegative integrated bin fluxes")
    if incident_photons_m2_s_per_bin is not None:
        spectrum["photons_m2_s_per_bin"] = incident.copy()
        spectrum["irradiance_W_m2_per_bin"] = incident*PLANCK*LIGHT_SPEED/(spectrum["wavelength_nm"]*1e-9)
        spectrum["incident_source"] = "explicit caller supplied integrated 37-bin photon flux; EUVAC supplies only the bin labels"
    columns = np.stack([densities[gas] for gas in ABSORBERS], axis=1)
    cross = np.asarray([data["absorption_cross_section_m2"][gas] for gas in ABSORBERS])
    screen = AbsorptionScreen(edges, spectrum["wavelength_nm"], columns @ cross,
                              geometry=geometry, earth_radius_m=earth_radius_m)
    boundary = screen.optical_depth([edges[0]], solar_zenith_deg)
    tau, shadowed = boundary["optical_depth"][0], bool(boundary["shadowed"][0])
    transmission = screen([edges[0]], solar_zenith_deg)[0]
    transmitted = incident*transmission
    absorbed = np.zeros(37) if shadowed else incident*(-np.expm1(-tau))
    occulted = incident.copy() if shadowed else np.zeros(37)
    residual = incident-transmitted-absorbed-occulted
    energy = PLANCK*LIGHT_SPEED/(spectrum["wavelength_nm"]*1e-9)
    paths = screen._paths([edges[0]], solar_zenith_deg)["path_lengths_m"][0]
    return _json({
        "schema": "keum.euv-upper-boundary.v1", "boundary_altitude_m": float(edges[0]),
        "spectrum": spectrum, "solar_zenith_deg": float(solar_zenith_deg), "geometry": geometry,
        "optical_depth": tau, "transmittance": transmission, "shadowed": shadowed,
        "incident_source": "caller supplied integrated bins" if incident_photons_m2_s_per_bin is not None else "EUVAC proxy",
        "slant_columns_m2": {gas: float(paths @ densities[gas]) for gas in ABSORBERS},
        "incident_photons_m2_s_per_bin": incident, "transmitted_photons_m2_s_per_bin": transmitted,
        "absorbed_photons_m2_s_per_bin": absorbed, "occulted_photons_m2_s_per_bin": occulted,
        "residual_photons_m2_s_per_bin": residual,
        "maximum_relative_photon_residual": float(np.max(np.abs(residual)/np.maximum(incident, 1))),
        "energy_budget_W_m2": {"incident": float(incident @ energy),
                                "transmitted": float(transmitted @ energy),
                                "absorbed": float(absorbed @ energy), "occulted": float(occulted @ energy),
                                "residual": float(residual @ energy)},
        "budget_scope": "Integrated bins per unit area normal to the ray, representative bin photon energies; no horizontal or global energy closure",
        "provenance": {"profile": deepcopy(profile.get("provenance", {})),
                       "profile_source": "caller supplied" if custom else "packaged prescribed NRLMSISE scenario",
                       "profile_sha256": None if custom else profile_sha,
                       "optical_inputs_sha256": screen.diagnostics["optical_inputs_sha256"],
                       "spectral_data_sha256": spectral_sha,
                       "represented_absorbers": list(ABSORBERS),
                       "spectral_source": data["provenance"],
                       "solar_background_indices_match": (None if custom else
                           f107_sfu == profile["model_inputs"]["f107_previous_day_sfu"] and
                           f107a_sfu == profile["model_inputs"]["f107_81_day_average_sfu"])},
        "limitations": [
            "37 integrated bins cover only 5-105 nm; no rebinning or interpolation onto neutral per-nm spectral data is performed.",
            "NO cross sections are sparse; atomic N, H, He, Ar and excited/ionic absorbers are not represented.",
            "No scattering, re-emission, secondary electrons, energy/chemistry feedback or density above the supplied profile is solved.",
            "The prescribed upper density scenario need not match the lower column, local solar time or chosen forcing indices.",
        ],
    })

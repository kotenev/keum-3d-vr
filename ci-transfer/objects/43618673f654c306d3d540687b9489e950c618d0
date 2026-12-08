"""Connected, bounded component experiments for the atmosphere UI.

Moist equilibrium sets cloud liquid mass; that same advected 3-D water field
sets Mie extinction and the Monte Carlo coefficients. Hydrostatic molecular
density sets Rayleigh scattering and the visible refractive-index gradient.
The upper-atmosphere EUV/ion experiment has its own declared MSIS profile.
This is a set of coupled component experiments, not a single weather model.
All 2-D UI fields use [z][x] order; returned values are JSON serializable.
"""
from __future__ import annotations

import numpy as np

from .dynamics import (
    CloudField, WATER_DRY_MASS_RATIO, cloud_droplet_properties, hydrostatic_column, make_cloud_field,
    saturation_adjustment, saturation_vapour_pressure,
)
from .ionosphere import run_reference_ionosphere, spherical_slant_path_lengths
from .mie import mie_phase_grid, water_data_provenance, water_refractive_index
from .monte_carlo import simulate_spherical
from .photodata import solar_spectrum
from .radiation import rayleigh_cross_section
from .refraction import column_index, trace_ray


SCHEMA = "keum.atmosphere-components.v1"
EARTH_RADIUS_M = 6371000.0
DRY_AIR_GAS_CONSTANT = 287.05


def _json_ready(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_ready(item) for item in value]
    return value


def _windowed_water(field, points):
    """Finite cloud window, avoiding periodic replicas in global ray transport."""
    points = np.asarray(points, float)
    bounds = field.extent_m
    inside = np.all((points >= bounds[0]) & (points <= bounds[1]), axis=-1)
    return np.where(inside, field.sample(points), 0.0)


def _direct_field(field, x, y, z, sun, extinction_per_kg_m3, air_tau_z, *, step_m=60.0):
    """Beer-Lambert rays through the actual water interpolant, mean over y.

    Molecular optical depth uses exact spherical layer intersections. The
    Cartesian cloud is the same finite window used by Monte Carlo. Midpoint
    integration of cloud extinction is bounded to the material window.
    """
    xyz = np.stack(np.meshgrid(x, y, z, indexing="ij"), axis=-1)
    shape = xyz.shape[:-1]
    points = xyz.reshape(-1, 3)
    upper = field.extent_m[1]
    distance = np.full(len(points), np.inf)
    for axis in (0, 2):
        if sun[axis] > 1e-14:
            distance = np.minimum(distance, (upper[axis]-points[:, axis])/sun[axis])
    count = max(1, int(np.ceil(float(distance.max())/step_m)))
    water_path = np.zeros(len(points))
    for step in range(count):
        trial = points + (distance*(step+.5)/count)[:, None]*sun
        water_path += _windowed_water(field, trial)*distance/count
    cloud_tau = (water_path*extinction_per_kg_m3).reshape(shape)
    transmission = np.exp(-cloud_tau-air_tau_z[None, None, :])
    return transmission.mean(axis=1).T, cloud_tau.mean(axis=1).T


def _refraction_from_column(hydrostatic, wavelength_nm):
    flat = column_index(hydrostatic["z_centres_m"], hydrostatic["number_density_m3"])

    def radial_index(position, wavelength):
        radius = float(np.linalg.norm(position))
        index, gradient = flat([0, 0, radius-EARTH_RADIUS_M], wavelength)
        return index, gradient[2]*np.asarray(position)/radius

    start_height = 500.0
    ray = trace_ray([0, 0, EARTH_RADIUS_M+start_height], [1, 0, 0], 150000,
                    radial_index, wavelength_nm=wavelength_nm,
                    max_step_m=1000, sample_step_m=1000)
    positions = ray["positions_m"]
    horizontal = positions[:, 0]
    height = np.linalg.norm(positions, axis=1)-EARTH_RADIUS_M
    straight = np.sqrt((EARTH_RADIUS_M+start_height)**2+horizontal**2)-EARTH_RADIUS_M
    if np.max(height) > hydrostatic["z_centres_m"][-1]:
        raise ArithmeticError("Reference ray left its supplied density profile")
    return {"distance_m": horizontal, "height_m": height,
            "straight_height_m": straight, "bending_m": height-straight,
            "arc_length_m": ray["arc_lengths_m"], "optical_paths_m": ray["optical_paths_m"],
            "optical_path_m": ray["optical_path_m"],
            "geometric_length_m": ray["geometric_length_m"],
            "excess_optical_path_m": ray["optical_path_m"]-ray["geometric_length_m"],
            "refractive_indices": ray["refractive_indices"],
            "momentum_constraint_max_error": ray["momentum_constraint_max_error"],
            "wavelength_nm": wavelength_nm, "termination": ray["termination"],
            "density_source": "The same hydrostatic column used for molecular scattering",
            "scope": "Spherical scalar dry-air phase index from Ciddor dispersion and density scaling; prescribed T, no humidity dispersion",
            "source": "https://emtoolbox.nist.gov/Wavelength/Documentation.asp"}


def run_components(*, n_packets=2000, seed=7, solar_elevation_deg=30.0,
                   wavelength_nm=550.0, ionosphere_duration_s=300.0,
                   cloud_times_s=(0.0, 60.0, 120.0), wind_m_s=(10.0, 4.0, 0.0),
                   initial_relative_humidity=1.01, droplet_radius_um=10.0):
    """Run the connected cloud/optics experiments and the separate ionosphere.

    The monochromatic MC map is an angle-integrated voxel actinic field with
    sampling error, averaged over the 4-km y extent. It is not a camera image
    of visible crepuscular beams. Cloud movies show three conservative water
    states and direct-beam attenuation; the expensive MC field is at time 0.
    """
    if isinstance(n_packets, bool) or int(n_packets) != n_packets or not 16 <= n_packets <= 100000:
        raise ValueError("n_packets must be an integer in [16,100000]")
    if isinstance(seed, bool) or int(seed) != seed or not 0 <= seed <= 2**32-1:
        raise ValueError("seed must be an integer in [0,2^32-1]")
    parameters = np.asarray([solar_elevation_deg, wavelength_nm, initial_relative_humidity, droplet_radius_um])
    if not np.isfinite(parameters).all() or not 3 <= solar_elevation_deg <= 85 or not 400 <= wavelength_nm <= 800 or not 1 <= initial_relative_humidity <= 1.05 or not 2 <= droplet_radius_um <= 20:
        raise ValueError("Require elevation 3-85 deg, wavelength 400-800 nm, initial RH 1-1.05, droplet radius 2-20 um")
    times = np.asarray(cloud_times_s, float)
    wind = np.asarray(wind_m_s, float)
    if times.ndim != 1 or not 1 <= len(times) <= 8 or not np.isfinite(times).all() or times[0] != 0 or np.any(np.diff(times) <= 0) or times[-1] > 600:
        raise ValueError("Cloud times must start at zero and increase to at most 600 s, with 1-8 frames")
    if wind.shape != (3,) or not np.isfinite(wind).all() or np.any(np.abs(wind) > 30) or wind[2] != 0:
        raise ValueError("Prescribe a horizontal wind of at most 30 m/s per axis; vertical wind must be zero")

    z_edges = np.arange(0., 4000.1, 200.)
    z = .5*(z_edges[:-1]+z_edges[1:])
    temperature = 288.15-.0065*z
    hydro = hydrostatic_column(z_edges, temperature)
    hydro["z_m"] = hydro["z_centres_m"]
    try:
        hydrostatic_column(z_edges, temperature, geometry="concave")
    except ValueError as error:
        hydro["symmetric_empty_shell_equilibrium"] = {"supported": False, "reason": str(error)}

    parcel_height = 1800.0
    parcel_temperature = float(np.interp(parcel_height, z, temperature))
    parcel_pressure = float(np.interp(parcel_height, z, hydro["pressure_Pa"]))
    saturation_pressure = float(saturation_vapour_pressure(parcel_temperature))
    saturation_ratio = WATER_DRY_MASS_RATIO*saturation_pressure/(parcel_pressure-saturation_pressure)
    # Convert the specified RH to partial pressure exactly; multiplying the
    # mixing ratio by RH would only approximately specify relative humidity.
    vapour_pressure = initial_relative_humidity*saturation_pressure
    vapour_ratio = WATER_DRY_MASS_RATIO*vapour_pressure/(parcel_pressure-vapour_pressure)
    equilibrium = saturation_adjustment(parcel_temperature, parcel_pressure, vapour_ratio)
    dry_density = parcel_pressure/(DRY_AIR_GAS_CONSTANT*float(equilibrium["temperature_K"])
                                  *(1+float(equilibrium["vapour_mixing_ratio"])/WATER_DRY_MASS_RATIO))
    water_mean = float(equilibrium["liquid_mixing_ratio"])*dry_density
    radius = droplet_radius_um*1e-6
    droplets = cloud_droplet_properties(water_mean, radius)
    moisture = {
        "before": {"height_m": parcel_height, "temperature_K": parcel_temperature,
                   "pressure_Pa": parcel_pressure, "relative_humidity": initial_relative_humidity,
                   "vapour_mixing_ratio_kg_kg_dry": vapour_ratio, "liquid_mixing_ratio_kg_kg_dry": 0.0,
                   "saturation_vapour_mixing_ratio_kg_kg_dry": saturation_ratio},
        "after": equilibrium,
        "budgets": {"water_residual_kg_kg_dry": float(equilibrium["water_residual_kg_kg"]),
                    "enthalpy_residual_J_kg_dry": float(equilibrium["enthalpy_change_J_kg_dry"])},
        "dry_air_density_after_kg_m3": dry_density,
        "mean_cloud_liquid_water_kg_m3": water_mean, "droplets": droplets,
        "coupling": "Equilibrium liquid water times parcel dry-air density sets the mean cloud liquid mass; seeded variability redistributes this specified mass",
        "source": "Murphy and Koop 2005 https://doi.org/10.1256/qj.04.94",
    }
    field = make_cloud_field(shape=(24, 16, 20), cell_size_m=(250., 250., 200.),
                             origin_m=(-3000., -2000., 0.), base_m=1200., thickness_m=1200.,
                             mean_in_layer_kg_m3=water_mean, variability=.7, correlation_cells=2.,
                             radius_m=radius, seed=int(seed))
    initial_cloud = CloudField(field.liquid_water_kg_m3, field.origin_m, field.cell_size_m, radius)
    x = field.origin_m[0]+(np.arange(24)+.5)*250
    y = field.origin_m[1]+(np.arange(16)+.5)*250
    solar_zenith = 90-solar_elevation_deg
    sun = np.array([np.sin(np.deg2rad(solar_zenith)), 0., np.cos(np.deg2rad(solar_zenith))])
    water_index = complex(water_refractive_index(np.array([wavelength_nm]))[0])
    phase = mie_phase_grid(radius, wavelength_nm, water_index)
    area_per_water = 3/(4*1000*radius)
    ext_per_water = area_per_water*phase["qext"]
    sca_per_water = area_per_water*phase["qsca"]
    abs_per_water = area_per_water*phase["qabs"]
    rayleigh = hydro["number_density_m3"]*float(rayleigh_cross_section(wavelength_nm))
    slant = spherical_slant_path_lengths(z_edges, solar_zenith)["path_lengths_m"]
    air_tau = slant @ rayleigh
    frames = []
    for time in times:
        budget = {"before_integral": field.total_water_kg, "after_integral": field.total_water_kg,
                  "integral_residual": 0., "substeps": 0, "boundary": "periodic horizontal advection; zero vertical wind"}
        if time > field.elapsed_s:
            budget = field.advect(wind, time-field.elapsed_s)
        transmission, cloud_tau = _direct_field(field, x, y, z, sun, ext_per_water, air_tau)
        # A separate z=0 ray bundle gives ground attenuation; do not relabel
        # the 100-m cell centre as the ground.
        ground_air_tau = float(np.sum(rayleigh*np.diff(z_edges))/sun[2])
        ground_transmission, _ = _direct_field(field, x, y, np.array([0.]), sun,
                                               ext_per_water, np.array([ground_air_tau]))
        frames.append({"time_s": float(time),
                       "water_slice_kg_m3": field.liquid_water_kg_m3.mean(axis=1).T,
                       "direct_transmission": transmission,
                       "mean_cloud_optical_depth": cloud_tau,
                       "ground_direct_transmission": ground_transmission[0],
                       "total_water_kg": field.total_water_kg, "advection_budget": budget})
    optics = {"wavelength_nm": wavelength_nm, "droplet_radius_m": radius,
              "water_refractive_index_real": water_index.real,
              "water_refractive_index_imag": water_index.imag,
              "Qext": phase["qext"], "Qsca": phase["qsca"], "Qabs": phase["qabs"],
              "asymmetry": phase["g"], "extinction_per_water_m2_kg": ext_per_water,
              "scattering_per_water_m2_kg": sca_per_water,
              "absorption_per_water_m2_kg": abs_per_water,
              "phase_points": phase["points"], "phase_normalization_error": phase["quadrature_absolute_error"],
              "water_data_provenance": water_data_provenance(),
              "droplet_distribution": "Prescribed monodisperse liquid spheres; no collision/coalescence growth"}
    clouds = {"x_m": x, "z_m": z, "y_slice_m": None,
              "y_average_bounds_m": [-2000., 2000.], "array_order": "[z][x]",
              "projection": "Mean over the 4-km y extent of the 3-D field",
              "frames": frames, "optics": optics,
              "advection_parameters": {"wind_m_s": wind, "shape_xyz": [24,16,20],
                                       "cell_size_m": [250.,250.,200.], "seed": int(seed),
                                       "base_m": 1200., "thickness_m": 1200.},
              "direct_beam_method": "Beer-Lambert integration of the same sampled cloud water at 60-m maximum steps; spherical molecular column, planar ground-only molecular approximation",
              "scope": "Seeded initial 3-D cloud mass then positive conservative upwind transport; no observed cloud field or numerical weather forecast"}

    # The radial-shell majorant is nonzero only where trilinearly interpolated
    # cloud water could occur. A 2-m Cartesian/radial-height margin covers this
    # finite 6x4-km window. The actual field is sampled at every null collision.
    vertical_maximum = np.max(initial_cloud.liquid_water_kg_m3, axis=(0,1))
    water_bound = np.zeros(len(z))
    for i, (lower, upper) in enumerate(zip(z_edges[:-1], z_edges[1:])):
        # A trilinear interpolant is bounded by the contributing nodal maxima.
        # Radial height exceeds local Cartesian z by at most 1.1 m in this box;
        # a2-m bound is conservative and does not change photon trajectories.
        first = max(0, int(np.floor((lower-2)/200-.5)))
        last = min(len(z)-1, int(np.floor(upper/200-.5))+1)
        water_bound[i] = np.max(vertical_maximum[first:last+1])
    majorant = rayleigh+water_bound*ext_per_water
    clear_optics = {"absorption_m_inv": 0., "particle_scattering_m_inv": 0.,
                    "asymmetry": phase["g"]}

    def local_optics(position, _wavelength):
        xlocal, ylocal, zlocal = position[0], position[1], position[2]-EARTH_RADIUS_M
        if abs(xlocal) > 3000 or abs(ylocal) > 2000 or zlocal < 0 or zlocal > 4000:
            return clear_optics
        water = float(initial_cloud.sample(np.array([xlocal, ylocal, zlocal])))
        return {"absorption_m_inv": water*abs_per_water,
                "particle_scattering_m_inv": water*sca_per_water,
                "asymmetry": phase["g"]}

    solar = solar_spectrum([wavelength_nm, wavelength_nm+.01])
    irradiance = float(solar["solar_irradiance_W_m2_nm"][0])
    bounds = np.array([[-3000.,-2000.,EARTH_RADIUS_M], [3000.,2000.,EARTH_RADIUS_M+4000.]])
    mc = simulate_spherical(z_edges_m=z_edges, wavelength_nm=wavelength_nm,
                            solar_irradiance_W_m2_nm=irradiance,
                            absorption_m_inv=0., rayleigh_m_inv=rayleigh,
                            n_packets=int(n_packets), seed=int(seed), solar_direction=sun,
                            earth_radius_m=EARTH_RADIUS_M, surface_albedo=0.,
                            optical_properties=local_optics, majorant_m_inv=majorant,
                            particle_phase_table=phase, polarized=True,
                            launch_disk_radius_m=4500., launch_disk_center_m=(0.,0.,EARTH_RADIUS_M+2000.),
                            voxel_detector={"bounds_xyz_m": bounds, "shape": [24,1,20]},
                            max_events=2500, minimum_weight=1e-8, max_recorded_escape=0)
    voxel = mc["voxel_detector"]
    values = voxel["actinic_photon_flux_m2_s_nm"][:,0,:].T
    errors = voxel["actinic_standard_error_m2_s_nm"][:,0,:].T
    sampled = voxel["sampled_mask"][:,0,:].T
    relative = np.divide(errors, values, out=np.zeros_like(errors), where=values > 0)
    mc_result = {"summary": {"n_packets": int(n_packets), "snapshot_time_s": 0.,
                              "wavelength_nm": wavelength_nm,
                              "incident_spectral_irradiance_W_m2_nm": irradiance,
                              "unvisited_voxels": voxel["unvisited_cells"],
                              "sampled_voxel_fraction": float(np.mean(sampled)),
                              "median_relative_standard_error_sampled": float(np.median(relative[sampled])) if sampled.any() else None,
                              "maximum_packet_closure_error": mc["budget"]["maximum_packet_closure_error"]},
                 "x_m": x, "z_m": z, "array_order": "[z][x]",
                 "y_average_bounds_m": [-2000.,2000.],
                 "actinic_xz_photons_m2_s_nm": values,
                 "standard_error_xz": errors, "relative_standard_error_xz": relative,
                 "sampled_mask_xz": sampled, "budget": mc["budget"],
                 "diagnostics": mc["diagnostics"], "uncertainty_note": voxel["uncertainty_note"],
                 "scope": voxel["scope"], "solar_source": solar["diagnostics"],
                 "illumination": "Parallel solar photons through a 4500-m-radius aperture; full 3-D spherical packet paths, finite cloud window; monochromatic experiment",
                 "coupling": "Cloud frame 0 liquid water sets absorption/scattering through measured water index and Mie Q; hydrostatic density sets molecular Rayleigh scattering"}
    refraction = _refraction_from_column(hydro, wavelength_nm)
    ionosphere = run_reference_ionosphere(duration_s=ionosphere_duration_s,
                                          solar_zenith_deg=solar_zenith, temperature_policy="clip")
    return _json_ready({
        "schema": SCHEMA,
        "parameters": {"n_packets": int(n_packets), "seed": int(seed),
                       "solar_elevation_deg": solar_elevation_deg, "wavelength_nm": wavelength_nm,
                       "ionosphere_duration_s": ionosphere_duration_s, "cloud_times_s": times,
                       "wind_m_s": wind, "initial_relative_humidity": initial_relative_humidity,
                       "droplet_radius_um": droplet_radius_um},
        "hydrostatic": hydro, "moisture": moisture, "clouds": clouds,
        "refraction": refraction, "monte_carlo": mc_result, "ionosphere": ionosphere,
        "limitations": [
            "Component experiments share explicitly stated inputs; they do not form a global coupled weather/ionosphere model.",
            "One parcel saturation equilibrium sets mean cloud mass; synthetic heterogeneity and prescribed wind are initial/boundary conditions.",
            "The cloud movie evolves water by first-order conservative advection; numerical diffusion is present, and no turbulence or precipitation is predicted.",
            "MC uses the initial cloud only; direct-beam maps are recalculated for every water frame.",
            "MC map is a noisy angle-integrated monochromatic actinic field averaged over y, not a directional colour camera image of crepuscular rays.",
            "Unvisited detector cells and zero sample errors do not establish darkness; packet count controls sampling precision.",
            "Cloud droplets are monodisperse, visible gas absorption and aerosols are omitted from this component experiment.",
            "The refracted ray is a separate eikonal experiment; MC photons follow straight segments.",
            "Upper-atmosphere MSIS/EUV/ion chemistry is a separate column with explicit prescribed plasma temperatures and documented reduced chemistry."
        ],
    })

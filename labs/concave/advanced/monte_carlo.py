"""Seeded 3-D spherical photon transport with optional heterogeneous optics.

This reference kernel follows straight rays through spherical shells, samples
all scattering orders, and uses null collisions for spatially varying clouds.
It transports Stokes polarisation for molecular Rayleigh or a supplied Mie
Mueller table. An HG particle approximation explicitly depolarises radiation.
The track-length actinic estimator is a spatial SHELL average, not the actinic
flux in the separate local column solver. Refraction, thermal emission, aerosol
non-sphericity and continuous chemistry feedback are outside this kernel.

Algorithmic references: Marchuk et al. (1980), The Monte Carlo Methods in
Atmospheric Optics; Emde et al. (2010), doi:10.5194/acp-10-383-2010 (vector
Monte Carlo transfer). This is an independent implementation, not MYSTIC.
"""
from __future__ import annotations

import math

import numpy as np

from .radiation import LIGHT_SPEED, PLANCK


def _unit(vector):
    value = np.asarray(vector, dtype=float)
    norm = np.linalg.norm(value)
    if value.shape != (3,) or not np.all(np.isfinite(value)) or norm <= 0:
        raise ValueError("A finite nonzero 3-vector is required")
    return value/norm


def _basis(direction):
    axis = np.array([0., 0, 1]) if abs(direction[2]) < .9 else np.array([1., 0, 0])
    first = np.cross(axis, direction)
    first /= np.linalg.norm(first)
    return first, np.cross(direction, first)


def rotate_stokes(stokes, angle):
    """Change the transverse reference axis by angle around the propagation ray."""
    s = np.asarray(stokes, dtype=float).copy()
    c, t = np.cos(2*angle), np.sin(2*angle)
    s[1], s[2] = s[1]*c+s[2]*t, -s[1]*t+s[2]*c
    return s


def rayleigh_mueller(cosine):
    """4π-normalised molecular matrix, Q=parallel minus perpendicular.

    Ideal dipole molecules; the molecular depolarisation ratio is zero here.
    The empirical air Rayleigh cross section can include a different effective
    depolarisation, so this vector phase remains an explicitly idealised limit.
    """
    mu = np.asarray(cosine, dtype=float)
    if np.any(~np.isfinite(mu)) or np.any(np.abs(mu) > 1):
        raise ValueError("Scattering cosines must lie in [-1, 1]")
    out = np.zeros(mu.shape+(4, 4))
    out[..., 0, 0] = out[..., 1, 1] = .75*(1+mu*mu)
    out[..., 0, 1] = out[..., 1, 0] = .75*(mu*mu-1)
    out[..., 2, 2] = out[..., 3, 3] = 1.5*mu
    return out


def _direction_in_plane(direction, first, cosine, azimuth):
    second = np.cross(direction, first)
    incoming_parallel = np.cos(azimuth)*first+np.sin(azimuth)*second
    sine = math.sqrt(max(0, 1-cosine*cosine))
    outgoing = cosine*direction+sine*incoming_parallel
    # This axis, its cross product with the outgoing ray, and the incoming
    # scattering-plane frame all obey the same right-handed convention.
    outgoing_parallel = cosine*incoming_parallel-sine*direction
    # Re-orthonormalise the frame after each rotation. Tiny drift is harmless
    # for phase probabilities but can accumulate in Earth-sized intersections.
    outgoing /= np.linalg.norm(outgoing)
    outgoing_parallel -= outgoing*np.dot(outgoing, outgoing_parallel)
    outgoing_parallel /= np.linalg.norm(outgoing_parallel)
    return outgoing, outgoing_parallel


class MiePhaseSampler:
    """Sample a verified, nonuniform Mie phase/Mueller interpolation table."""
    def __init__(self, table, tolerance=2e-3):
        self.cosine = np.asarray(table["cos_angles"], dtype=float)
        self.phase = np.asarray(table["phase_4pi"], dtype=float)
        self.mueller = np.asarray(table["mueller_4pi"], dtype=float)
        if (self.cosine.ndim != 1 or len(self.cosine) < 3 or self.phase.shape != self.cosine.shape
                or self.mueller.shape != self.cosine.shape+(4, 4)
                or not np.all(np.isfinite(self.mueller)) or np.any(self.phase < 0)
                or not np.all(np.isfinite(self.phase)) or np.any(np.diff(self.cosine) <= 0)
                or abs(self.cosine[0]+1) > 1e-12 or abs(self.cosine[-1]-1) > 1e-12):
            raise ValueError("Invalid Mie phase table")
        if not np.allclose(self.mueller[:, 0, 0], self.phase, rtol=1e-10, atol=1e-12) or np.any(np.abs(self.mueller[:, 0, 1]) > self.phase*(1+1e-12)):
            raise ValueError("Mie phase and Mueller intensity elements are inconsistent")
        areas = np.diff(self.cosine)*(self.phase[:-1]+self.phase[1:])/2
        self.integral = float(np.sum(areas)/2)
        if abs(self.integral-1) > tolerance:
            raise ValueError("Mie phase table has not resolved its angular normalisation")
        self.cumulative = np.r_[0, np.cumsum(areas)]

    def sample(self, rng):
        # Invert the integral of each LINEAR density segment; interpolating a
        # CDF would instead sample an unintended piecewise-constant density.
        target = rng.random()*self.cumulative[-1]
        j = min(len(self.cosine)-2, int(np.searchsorted(self.cumulative, target, side="right")-1))
        area = target-self.cumulative[j]
        width = self.cosine[j+1]-self.cosine[j]
        a = self.phase[j]
        slope = (self.phase[j+1]-a)/width
        discriminant = max(0, a*a+2*slope*area)
        denominator = a+math.sqrt(discriminant)
        offset = 0 if area == 0 else 2*area/denominator
        fraction = min(1., max(0., offset/width))
        mu = self.cosine[j]+width*fraction
        matrix = (1-fraction)*self.mueller[j]+fraction*self.mueller[j+1]
        return float(mu), matrix


def scatter_packet(direction, first, stokes, rng, *, phase="rayleigh",
                   asymmetry=0., mie_sampler=None, polarized=True):
    """Sample a physical scattering direction and its conditional Stokes vector.

    Rayleigh uses a uniform-direction rejection sampler; Mie uses its P11 CDF
    and a polarisation-dependent azimuth rejection sampler. Both preserve
    packet energy. HG has no physical Mueller matrix here and depolarises.
    """
    if phase == "hg":
        if not -1 < asymmetry < 1:
            raise ValueError("HG asymmetry must lie in (-1, 1)")
        uniform = rng.random()
        if abs(asymmetry) < 1e-8:
            mu = 2*uniform-1
        else:
            ratio = (1-asymmetry*asymmetry)/(1-asymmetry+2*asymmetry*uniform)
            mu = (1+asymmetry*asymmetry-ratio*ratio)/(2*asymmetry)
        outgoing, reference = _direction_in_plane(direction, first, float(np.clip(mu, -1, 1)), rng.uniform(0, 2*np.pi))
        return outgoing, reference, np.array([1., 0, 0, 0])
    if phase not in ("rayleigh", "mie") or (phase == "mie" and mie_sampler is None):
        raise ValueError("Rayleigh, HG, or a supplied Mie sampler is required")
    incoming = np.asarray(stokes, float) if polarized else np.array([1., 0, 0, 0])
    for _ in range(100000):
        if phase == "rayleigh":
            mu = rng.uniform(-1, 1)
            matrix = rayleigh_mueller(mu)
        else:
            mu, matrix = mie_sampler.sample(rng)
        phi = rng.uniform(0, 2*np.pi)
        changed = matrix @ rotate_stokes(incoming, phi)
        intensity = changed[0]
        probability = intensity/1.5 if phase == "rayleigh" else intensity/(2*matrix[0, 0])
        if probability < -1e-12 or probability > 1+1e-12:
            raise ArithmeticError("Invalid Mueller matrix or Stokes rejection bound")
        if rng.random() <= probability:
            outgoing, reference = _direction_in_plane(direction, first, mu, phi)
            state = changed/intensity if polarized else np.array([1., 0, 0, 0])
            if np.linalg.norm(state[1:]) > 1+1e-8:
                raise ArithmeticError("Scattering produced unphysical degree of polarisation")
            return outgoing, reference, state
    raise ArithmeticError("Scattering rejection sampler failed to accept")


def _sphere_distance(position, direction, radius, *, on_surface=False):
    """Nearest strictly positive intersection, with an explicit origin surface.

    After crossing an interface its zero root MUST be excluded by topology,
    not by an arbitrary small distance threshold. At Earth radius a nanometre
    coordinate error becomes a much larger spurious forward root for a grazing
    ray. ``on_surface`` identifies the exact interface just crossed and sets
    its analytically zero constant term to zero. The other root remains valid
    (an inward ray can cross the same sphere on its far side).
    """
    projection = float(position @ direction)
    radial = float(np.linalg.norm(position))
    a = float(direction @ direction)
    c = 0. if on_surface else (radial-radius)*(radial+radius)
    discriminant = projection*projection-a*c
    if discriminant < 0:
        return math.inf
    root = math.sqrt(discriminant)
    # Stable quadratic formula: avoid subtracting two nearly equal values for
    # the nearby root. This also handles a non-unit direction without a hidden
    # assumption in the geometry calculation.
    q = -projection-math.copysign(root, projection)
    distances = (q/a, c/q) if q != 0 else (0., 0.)
    return min((distance for distance in distances if distance > 0), default=math.inf)


def _standard_error(samples):
    value = np.asarray(samples, dtype=float)
    return np.std(value, axis=0, ddof=1)/math.sqrt(len(value)) if len(value) > 1 else np.full(value.shape[1:], np.nan)


def _voxel_segment(tally, start, direction, length, weight, bounds, shape):
    """Exact straight-segment intersection lengths with an axis-aligned grid."""
    lower, upper = 0., length
    planes = []
    for axis in range(3):
        if abs(direction[axis]) < 1e-15:
            if start[axis] < bounds[0, axis] or start[axis] >= bounds[1, axis]:
                return
        else:
            crossings = (bounds[:, axis]-start[axis])/direction[axis]
            lower, upper = max(lower, float(np.min(crossings))), min(upper, float(np.max(crossings)))
            planes.append((np.linspace(bounds[0, axis], bounds[1, axis], shape[axis]+1)-start[axis])/direction[axis])
    if lower >= upper:
        return
    values = np.concatenate(planes) if planes else np.empty(0)
    times = np.unique(np.r_[lower, values[(values > lower)&(values < upper)], upper])
    midpoints = start[None, :]+((times[:-1]+times[1:])/2)[:, None]*direction[None, :]
    cell = np.floor((midpoints-bounds[0])/(bounds[1]-bounds[0])*shape).astype(int)
    cell = np.minimum(shape-1, np.maximum(0, cell))
    np.add.at(tally, (cell[:, 0], cell[:, 1], cell[:, 2]), weight*np.diff(times))


def simulate_spherical(*, z_edges_m, wavelength_nm, solar_irradiance_W_m2_nm,
                       absorption_m_inv, rayleigh_m_inv,
                       particle_scattering_m_inv=0., asymmetry=0.,
                       n_packets=2000, seed=0, solar_direction=(0, 0, 1),
                       surface_albedo=0., earth_radius_m=6371000.,
                       optical_properties=None, majorant_m_inv=None,
                       particle_phase_table=None, polarized=True,
                       launch_disk_radius_m=None, launch_disk_center_m=(0, 0, 0),
                       max_events=10000, minimum_weight=1e-9,
                       max_recorded_escape=128, voxel_detector=None):
    """Monochromatic 3-D reference experiment and explicit photon budget.

    ``solar_direction`` points toward the Sun. Initial rays are parallel,
    uniform over a disk perpendicular to that vector. By default the disk
    covers the full atmospheric projected area. A smaller/offset disk defines
    an aperture experiment, not full planetary illumination.

    ``optical_properties(position_xyz_m, wavelength_nm)`` may override any of
    absorption_m_inv, rayleigh_m_inv, particle_scattering_m_inv, asymmetry at a
    collision. XYZ is planet-centred. If supplied, a valid upper bound on total
    extinction per radial layer must be supplied as majorant_m_inv; exceeding
    it raises. Phase composition is selected using the local coefficients.
    The optional Mie table applies to all particle collisions at this wavelength.

    ``voxel_detector`` optionally specifies ``bounds_xyz_m`` (2×3) and
    ``shape`` (three counts). Exact track-segment intersections produce a
    Cartesian actinic field plus independent-batch standard errors. It is an
    angle-integrated light field, not a directional camera radiance image.

    Survival-bias absorption deposits the absorbed packet weight at collisions.
    Unfinished packets at the event/weight cutoff are reported, never silently
    absorbed or redistributed to manufacture conservation. The reported
    standard errors use independent packet histories, not just closure error.
    """
    edges = np.asarray(z_edges_m, float)
    if edges.ndim != 1 or len(edges) < 2 or np.any(~np.isfinite(edges)) or np.any(np.diff(edges) <= 0):
        raise ValueError("A finite increasing altitude grid is required")
    if (not np.isfinite(earth_radius_m) or earth_radius_m+edges[0] <= 0
            or not np.isfinite(wavelength_nm) or wavelength_nm <= 0
            or not np.isfinite(solar_irradiance_W_m2_nm) or solar_irradiance_W_m2_nm < 0
            or not np.isfinite(surface_albedo) or not 0 <= surface_albedo <= 1):
        raise ValueError("Invalid geometry, wavelength, irradiance, or surface albedo")
    if (isinstance(n_packets, bool) or int(n_packets) != n_packets or n_packets < 2
            or int(max_events) != max_events or max_events < 1
            or not np.isfinite(minimum_weight) or not 0 <= minimum_weight < 1
            or int(max_recorded_escape) != max_recorded_escape or max_recorded_escape < 0):
        raise ValueError("Invalid packet count or stopping controls")
    n_packets, max_events = int(n_packets), int(max_events)
    radii, layers = earth_radius_m+edges, len(edges)-1
    coefficients = {}
    for name, value in (("absorption_m_inv", absorption_m_inv), ("rayleigh_m_inv", rayleigh_m_inv),
                        ("particle_scattering_m_inv", particle_scattering_m_inv), ("asymmetry", asymmetry)):
        v = np.broadcast_to(np.asarray(value, float), (layers,)).copy()
        if np.any(~np.isfinite(v)) or (name != "asymmetry" and np.any(v < 0)) or (name == "asymmetry" and np.any(np.abs(v) >= 1)):
            raise ValueError(f"Invalid {name}")
        coefficients[name] = v
    base_extinction = coefficients["absorption_m_inv"]+coefficients["rayleigh_m_inv"]+coefficients["particle_scattering_m_inv"]
    if optical_properties is not None and majorant_m_inv is None:
        raise ValueError("Heterogeneous optics require an explicit extinction majorant per shell")
    majorant = np.broadcast_to(np.asarray(base_extinction if majorant_m_inv is None else majorant_m_inv, float), (layers,))
    if np.any(~np.isfinite(majorant)) or np.any(majorant < 0) or np.any(majorant < base_extinction):
        raise ValueError("Invalid extinction majorant")
    sun = _unit(solar_direction)
    disk_first, disk_second = _basis(sun)
    aperture_radius = radii[-1] if launch_disk_radius_m is None else float(launch_disk_radius_m)
    center = np.asarray(launch_disk_center_m, float)
    if not np.isfinite(aperture_radius) or aperture_radius <= 0 or center.shape != (3,) or not np.all(np.isfinite(center)):
        raise ValueError("Invalid source aperture")
    center = center-sun*(center @ sun)
    source_power = float(solar_irradiance_W_m2_nm)*np.pi*aperture_radius**2
    sampler = None if particle_phase_table is None else MiePhaseSampler(particle_phase_table)
    rng = np.random.default_rng(seed)
    batch_count = min(8, n_packets//2)
    batch_owner = np.arange(n_packets)*batch_count//n_packets
    batch_sizes = np.bincount(batch_owner, minlength=batch_count)
    voxel_scores, bounds, grid_shape = None, None, None
    if voxel_detector is not None:
        bounds = np.asarray(voxel_detector["bounds_xyz_m"], dtype=float)
        shape_raw = np.asarray(voxel_detector.get("shape", (16, 16, 16)), dtype=float)
        if (bounds.shape != (2, 3) or np.any(~np.isfinite(bounds)) or np.any(bounds[1] <= bounds[0])
                or shape_raw.shape != (3,) or np.any(~np.isfinite(shape_raw))
                or np.any(shape_raw != np.floor(shape_raw)) or np.any(shape_raw < 1)
                or np.prod(shape_raw) > 262144):
            raise ValueError("Invalid detector bounds or grid (maximum 262144 voxels)")
        grid_shape = shape_raw.astype(int)
        voxel_scores = np.zeros((batch_count, *grid_shape))
    # Columns: escaped, ground absorbed, atmosphere absorbed, unresolved, missed.
    ledger = np.zeros((n_packets, 5))
    absorbed = np.zeros((n_packets, layers))
    track = np.zeros((n_packets, layers))
    collisions, null_collisions, surface_hits = 0, 0, 0
    maximum_degree, escape_records, scattering_orders = 0., [], []
    maximum_interface_projection = 0.
    for packet in range(n_packets):
        rho, phi = aperture_radius*math.sqrt(rng.random()), rng.uniform(0, 2*np.pi)
        position = center+rho*(math.cos(phi)*disk_first+math.sin(phi)*disk_second)+1.1*radii[-1]*sun
        direction = -sun.copy()
        entry = _sphere_distance(position, direction, radii[-1])
        if not np.isfinite(entry):
            ledger[packet, 4] = 1
            continue
        position += entry*direction
        boundary_radius = radii[-1]
        radial = np.linalg.norm(position)
        maximum_interface_projection = max(maximum_interface_projection, abs(radial-boundary_radius))
        position *= boundary_radius/radial
        first, _ = _basis(direction)
        stokes = np.array([1., 0, 0, 0])
        weight, layer, order = 1., layers-1, 0
        for event in range(max_events):
            inner = _sphere_distance(position, direction, radii[layer], on_surface=boundary_radius == radii[layer])
            outer = _sphere_distance(position, direction, radii[layer+1], on_surface=boundary_radius == radii[layer+1])
            to_boundary, crossing_inner = (inner, True) if inner < outer else (outer, False)
            if not np.isfinite(to_boundary):
                raise ArithmeticError("Ray lost its enclosing shell")
            free_path = rng.exponential()/majorant[layer] if majorant[layer] > 0 else math.inf
            distance = min(free_path, to_boundary)
            track[packet, layer] += weight*distance
            if voxel_scores is not None:
                _voxel_segment(voxel_scores[batch_owner[packet]], position, direction, distance, weight, bounds, grid_shape)
            position += distance*direction
            if free_path >= to_boundary:
                boundary_radius = radii[layer] if crossing_inner else radii[layer+1]
                radial = np.linalg.norm(position)
                maximum_interface_projection = max(maximum_interface_projection, abs(radial-boundary_radius))
                position *= boundary_radius/radial
                if crossing_inner and layer == 0:
                    surface_hits += 1
                    ledger[packet, 1] += weight*(1-surface_albedo)
                    weight *= surface_albedo
                    if weight == 0:
                        break
                    normal = position/np.linalg.norm(position)
                    a, b = _basis(normal)
                    mu, azimuth = math.sqrt(rng.random()), rng.uniform(0, 2*np.pi)
                    direction = mu*normal+math.sqrt(1-mu*mu)*(math.cos(azimuth)*a+math.sin(azimuth)*b)
                    direction /= np.linalg.norm(direction)
                    first, _ = _basis(direction)
                    stokes = np.array([1., 0, 0, 0])  # Depolarising Lambertian surface.
                elif not crossing_inner and layer == layers-1:
                    ledger[packet, 0] = weight
                    if len(escape_records) < max_recorded_escape:
                        escape_records.append({"position_xyz_m": position.copy(), "direction": direction.copy(),
                                               "reference_axis": first.copy(), "stokes_times_weight": weight*stokes,
                                               "scattering_order": order})
                    break
                else:
                    layer += -1 if crossing_inner else 1
                if weight < minimum_weight:
                    ledger[packet, 3] = weight
                    break
                continue
            boundary_radius = None  # A physical/null collision is inside a shell.
            local = {name: float(array[layer]) for name, array in coefficients.items()}
            if optical_properties is not None:
                local.update(optical_properties(position.copy(), float(wavelength_nm)))
            a, ray, particle, g = (float(local[name]) for name in ("absorption_m_inv", "rayleigh_m_inv", "particle_scattering_m_inv", "asymmetry"))
            if not np.all(np.isfinite([a, ray, particle, g])) or min(a, ray, particle) < 0 or abs(g) >= 1:
                raise ValueError("Heterogeneous callback returned invalid local optical properties")
            total = a+ray+particle
            if total > majorant[layer]*(1+1e-12):
                raise ValueError(f"Extinction majorant exceeded in shell {layer}: {total:g} > {majorant[layer]:g}")
            if rng.random()*majorant[layer] >= total:
                null_collisions += 1
                continue
            collisions += 1
            absorbed_weight = weight*a/total
            absorbed[packet, layer] += absorbed_weight
            ledger[packet, 2] += absorbed_weight
            weight -= absorbed_weight
            if weight <= 0:
                break
            if weight < minimum_weight:
                ledger[packet, 3] = weight
                break
            molecular = rng.random()*(ray+particle) < ray
            direction, first, stokes = scatter_packet(
                direction, first, stokes, rng, phase="rayleigh" if molecular else ("mie" if sampler else "hg"),
                asymmetry=g, mie_sampler=sampler, polarized=polarized)
            order += 1
            maximum_degree = max(maximum_degree, float(np.linalg.norm(stokes[1:])))
        else:
            ledger[packet, 3] = weight
        scattering_orders.append(order)
    closure_per_packet = 1-np.sum(ledger, axis=1)
    if np.max(np.abs(closure_per_packet)) > 1e-10:
        raise ArithmeticError("Photon ledger failed independent per-packet conservation")
    volume = 4*np.pi/3*np.diff(radii**3)
    actinic_samples = source_power*track/volume[None, :]
    photon_energy = PLANCK*LIGHT_SPEED/(float(wavelength_nm)*1e-9)
    names = ("escaped", "ground_absorbed", "atmosphere_absorbed", "unresolved", "missed_aperture")
    fractions = dict(zip(names, np.mean(ledger, axis=0)))
    fraction_error = dict(zip(names, _standard_error(ledger)))
    batches = [np.mean(batch, axis=0) for batch in np.array_split(ledger, batch_count)]
    voxel_output = None
    if voxel_scores is not None:
        cell_volume = float(np.prod((bounds[1]-bounds[0])/grid_shape))
        batch_mean = voxel_scores/batch_sizes[:, None, None, None]
        mean = np.sum(voxel_scores, axis=0)/n_packets
        standard_error = np.sqrt(np.sum(batch_sizes[:, None, None, None]*(batch_mean-mean[None, ...])**2, axis=0)/((batch_count-1)*n_packets)) if batch_count > 1 else np.full(tuple(grid_shape), np.nan)
        conversion = source_power/cell_volume/photon_energy
        voxel_output = {"bounds_xyz_m": bounds, "shape": grid_shape,
                        "actinic_photon_flux_m2_s_nm": conversion*mean,
                        "actinic_standard_error_m2_s_nm": conversion*standard_error,
                        "sampled_mask": mean > 0,
                        "unvisited_cells": int(np.count_nonzero(mean == 0)),
                        "cell_volume_m3": cell_volume, "batch_count": batch_count,
                        "scope": "Cartesian voxel mean of the angle-integrated track-length field; Monte Carlo noise is retained; not directional camera radiance",
                        "uncertainty_note": "Unvisited cells have zero sample mean and sample error, not proof of exactly zero physical illumination; refine packet count"}
    return {"wavelength_nm": float(wavelength_nm), "z_edges_m": edges.copy(),
            "actinic_photon_flux_m2_s_nm": np.mean(actinic_samples, axis=0)/photon_energy,
            "actinic_standard_error_m2_s_nm": _standard_error(actinic_samples)/photon_energy,
            "atmosphere_absorbed_W_nm": source_power*np.mean(absorbed, axis=0),
            "budget": {"source_aperture_power_W_nm": source_power,
                       "fractions": fractions, "fraction_standard_errors": fraction_error,
                       "batch_fraction_standard_errors": dict(zip(names, _standard_error(batches))),
                       "batch_count": batch_count,
                       "maximum_packet_closure_error": float(np.max(np.abs(closure_per_packet))),
                       "total_power_closure_W_nm": source_power*float(np.mean(closure_per_packet)),
                       "unfinished_included_in_budget": True},
            "escape_records": escape_records,
            "voxel_detector": voxel_output,
            "diagnostics": {"seed": seed, "n_packets": n_packets, "real_collisions": collisions,
                            "null_collisions": null_collisions, "surface_hits": surface_hits,
                            "maximum_degree_of_polarisation": maximum_degree,
                            "maximum_scattering_order": max(scattering_orders, default=0),
                            "mean_scattering_order": float(np.mean(scattering_orders)) if scattering_orders else 0.,
                            "maximum_interface_projection_m": float(maximum_interface_projection),
                            "mie_table_integral": None if sampler is None else sampler.integral,
                            "particle_phase": "Mie Mueller interpolation" if sampler else "depolarising HG approximation",
                            "polarisation": bool(polarized),
                            "actinic_spatial_scope": "Volume average over each entire spherical shell under the specified source aperture",
                            "geometry": "Three-dimensional straight rays; spherical interfaces and optional heterogeneous extinction",
                            "phase_rayleigh": "Ideal dipole Mueller matrix; zero molecular depolarisation",
                            "source_aperture_radius_m": aperture_radius,
                            "source_aperture_center_projected_m": center,
                            "finite_solar_disk": False, "refraction": False}}

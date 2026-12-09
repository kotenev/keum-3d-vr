"""Conservative, spectral discrete-ordinate transfer for a layered column.

This is an independent finite-volume/formal-solution implementation, not DISORT.
It solves all scattering orders of the *discretised scalar column equation*.
The angular redistribution is positive and normalised in its own quadrature.
Layer mean intensities determine the scattering source; increasing vertical and
angular resolution is necessary to assess accuracy. No 3-D diffuse, refraction,
or polarised transfer is implied by this module.

References: Stamnes et al. (1988), doi:10.1364/AO.27.002502 (discrete ordinates);
Emde et al. (2016), doi:10.5194/gmd-9-1647-2016 (radiative quantities).
SI inputs and outputs, wavelengths in nm. Altitude boundaries ascend from ground.
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np
from numpy.polynomial.legendre import leggauss, legvander
from scipy.linalg import solve
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

PLANCK = 6.62607015e-34
LIGHT_SPEED = 299792458.0


def rayleigh_cross_section(wavelengths_nm, *, uv_policy="error"):
    """Dry-air molecular Rayleigh cross section in m² per molecule.

    Nicolet (1984), doi:10.1016/0032-0633(84)90089-8, as used by WMO
    (1985) and NCAR TUV-X ``src/cross_sections/rayliegh.F90``. For wavelength
    L in micrometres, sigma=4.02e-28/L**p cm², with p=4.04 above .55 µm
    and p=3.6772+.389*L+.09426/L below it. The empirical formula is used
    only over 200–1000 nm here; it does not resolve UV resonances or changes
    in atmospheric composition. ``uv_policy='lambda4'`` explicitly extends
    the 200-nm value below that boundary with lambda**-4, an approximation
    that must be recorded separately from measured photochemical absorption.
    """
    waves = np.asarray(wavelengths_nm, dtype=float)
    if np.any(~np.isfinite(waves)) or np.any(waves <= 0) or uv_policy not in ("error", "lambda4"):
        raise ValueError("Invalid Rayleigh wavelengths or UV policy")
    if np.any(waves > 1000) or (np.any(waves < 200) and uv_policy == "error"):
        raise ValueError("Nicolet Rayleigh parameterisation is supported over 200–1000 nm; UV needs an explicit policy")
    micron = np.maximum(waves, 200)/1000
    exponent = np.where(micron <= .55, 3.6772+.389*micron+.09426/micron, 4.04)
    result = 4.02e-32/micron**exponent
    return result*np.where(waves < 200, (200/waves)**4, 1)


def mixture_phase_moments(rayleigh_m_inv, particle_scattering_m_inv, asymmetry,
                          n_moments=8):
    """Scattering-weighted Legendre moments of molecular Rayleigh + HG.

    These are the coefficients beta_l in P(cosθ)=sum((2l+1)beta_l P_l).
    They describe HG particles, not the independently implemented Mie phase.
    The leading moment is one even in a zero-scattering cell (irrelevant there).
    """
    if isinstance(n_moments, bool) or int(n_moments) != n_moments or n_moments < 1:
        raise ValueError("n_moments must be a positive integer")
    ray, particle, g = np.broadcast_arrays(np.asarray(rayleigh_m_inv, float),
                                           np.asarray(particle_scattering_m_inv, float),
                                           np.asarray(asymmetry, float))
    if np.any(~np.isfinite(ray+particle+g)) or np.any(ray < 0) or np.any(particle < 0) or np.any(np.abs(g) >= 1):
        raise ValueError("Invalid scattering coefficients or asymmetry")
    total = ray+particle
    denominator = np.where(total > 0, total, 1)
    moments = particle[..., None]*g[..., None]**np.arange(n_moments)
    moments[..., 0] += ray
    if n_moments > 2:
        moments[..., 2] += .1*ray
    moments /= denominator[..., None]
    moments[..., 0] = 1
    return moments


def _array(value, shape, name, *, nonnegative=True):
    result = np.broadcast_to(np.asarray(value, dtype=float), shape).copy()
    if not np.all(np.isfinite(result)) or (nonnegative and np.any(result < 0)):
        raise ValueError(f"{name} must be finite" + (" and nonnegative" if nonnegative else ""))
    return result


def angular_quadrature(n_streams=8):
    """Two Gauss-Legendre hemispheres; positive direction cosine is down.

    Hemisphere quadrature integrates Lambertian boundary flux exactly, while
    also resolving the grazing-angle discontinuity in directional boundary
    conditions. This is the usual double-Gauss discrete-ordinate convention.
    """
    if isinstance(n_streams, bool) or int(n_streams) != n_streams or n_streams < 2 or n_streams % 2:
        raise ValueError("n_streams must be an even integer >= 2")
    if n_streams > 128:
        raise ValueError("n_streams exceeds the supported resource bound of 128")
    positive, weights = leggauss(int(n_streams)//2)
    positive, weights = (positive+1)/2, weights/2
    return np.r_[-positive[::-1], positive], np.r_[weights[::-1], weights]


def _redistribution(mu, weights, mu0, phase, g, moments=None, phase_function=None):
    """Return conservative discrete 4π-normalised phase and direct-beam vector."""
    if moments is not None:
        moments = np.asarray(moments, dtype=float)
        if moments.ndim != 1 or len(moments) == 0 or not np.all(np.isfinite(moments)):
            raise ValueError("phase moments must be a nonempty finite vector")
        if not np.isclose(moments[0], 1, atol=1e-12):
            raise ValueError("phase moment zero must be one")
        if len(moments) > len(mu):
            raise ValueError("phase moments require at least as many streams as coefficients")
        p = legvander(mu, len(moments)-1)
        coeff = (2*np.arange(len(moments))+1)*moments
        matrix = (p*coeff) @ p.T
        direct = (p*coeff) @ legvander(np.array([mu0]), len(moments)-1)[0]
    elif phase == "isotropic":
        matrix, direct = np.ones((len(mu), len(mu))), np.ones(len(mu))
    elif phase == "rayleigh" and phase_function is None:
        def rayleigh(a, b):
            return .75*(1 + a*a*b*b + .5*(1-a*a)*(1-b*b))
        matrix = rayleigh(mu[:, None], mu[None, :])
        direct = rayleigh(mu, mu0)
    else:
        if phase not in ("hg", "rayleigh") and phase_function is None:
            raise ValueError("phase must be isotropic, rayleigh, hg, or a supplied phase_function")
        if not -1 < g < 1:
            raise ValueError("asymmetry must lie strictly between -1 and 1")
        phi = (np.arange(max(64, 4*len(mu)))+.5)*2*np.pi/max(64, 4*len(mu))
        def averaged(a, b):
            cosine = a[..., None]*b[..., None] + np.sqrt(np.maximum(0, 1-a*a))[..., None]*np.sqrt(np.maximum(0, 1-b*b))[..., None]*np.cos(phi)
            values = phase_function(cosine) if phase_function else (1-g*g)/(1+g*g-2*g*cosine)**1.5
            return np.mean(values, axis=-1)
        matrix = averaged(mu[:, None], mu[None, :])
        direct = averaged(mu, np.full_like(mu, mu0))
    if np.min(matrix) < -1e-12 or np.min(direct) < -1e-12:
        raise ValueError("Truncated phase moments produced negative probabilities; use more streams or a positive phase function")
    matrix, direct = np.maximum(0, matrix), np.maximum(0, direct)
    norms = weights @ matrix / 2
    direct_norm = weights @ direct / 2
    if np.min(norms) <= 0 or direct_norm <= 0 or not np.all(np.isfinite(matrix)):
        raise ValueError("Invalid scattering phase function")
    correction = max(float(np.max(np.abs(norms-1))), abs(float(direct_norm)-1))
    return matrix/norms[None, :], direct/direct_norm, correction


def _shell_length(radius, mu0, inner, outer, top):
    """Positive-ray path length through a concentric shell."""
    b2 = radius*radius*(1-mu0*mu0)
    end = -radius*mu0 + math.sqrt(max(0, top*top-b2))
    def interval(r):
        discr = r*r-b2
        if discr <= 0:
            return 0.0, 0.0
        q = math.sqrt(discr)
        return max(0.0, -radius*mu0-q), min(end, -radius*mu0+q)
    a, b = interval(outer)
    c, d = interval(inner)
    return max(0, b-a)-max(0, min(b, d)-max(a, c))


def spherical_direct_transmittance(z_m, z_edges_m, extinction_m_inv, solar_zenith_deg,
                                   earth_radius_m=6371000.0):
    """Exact straight slant path through piecewise-constant spherical shells.

    The angle is measured at this column's radial axis; the surrounding shells
    share its composition. This includes Earth occultation and the curved path,
    not horizontal inhomogeneity or atmospheric refraction.
    """
    edges = np.asarray(z_edges_m, dtype=float)
    beta = np.asarray(extinction_m_inv, dtype=float)
    points = np.atleast_1d(np.asarray(z_m, dtype=float))
    if (edges.ndim != 1 or len(edges) < 2 or not np.isfinite(edges).all()
            or np.any(np.diff(edges) <= 0) or beta.ndim < 1
            or beta.shape[0] != len(edges)-1):
        raise ValueError("Invalid shell grid")
    if np.any(~np.isfinite(beta)) or np.any(beta < 0) or not np.isfinite(earth_radius_m) or earth_radius_m <= 0:
        raise ValueError("Invalid extinction or Earth radius")
    radii = earth_radius_m + edges
    if not np.isfinite(radii).all() or radii[0] <= 0:
        raise ValueError("Shell radii must be finite and positive")
    if (points.ndim != 1 or not np.isfinite(points).all()
            or not 0 <= solar_zenith_deg <= 180
            or np.any(points < edges[0]) or np.any(points > edges[-1])):
        raise ValueError("Position or solar angle outside supported domain")
    mu0 = math.cos(math.radians(solar_zenith_deg))
    ground, top = earth_radius_m+edges[0], earth_radius_m+edges[-1]
    # Vectorized intersections use the same positive-ray interval equations as
    # _shell_length. Geometry is evaluated once for every point/edge, rather
    # than in a Python loop over each point and shell at every wavelength.
    radius = earth_radius_m+points[:, None]
    impact_squared = radius*radius*(1-mu0*mu0)
    end = -radius*mu0 + np.sqrt(np.maximum(0., top*top-impact_squared))
    discriminant = radii[None, :]**2-impact_squared
    root = np.sqrt(np.maximum(0., discriminant))
    lower = np.where(discriminant > 0, np.maximum(0., -radius*mu0-root), 0.)
    upper = np.where(discriminant > 0, np.minimum(end, -radius*mu0+root), 0.)
    a, b = lower[:, 1:], upper[:, 1:]
    c, d = lower[:, :-1], upper[:, :-1]
    lengths = np.maximum(0., b-a)-np.maximum(0., np.minimum(b, d)-np.maximum(a, c))
    result = np.exp(-np.tensordot(lengths, beta, axes=1))
    shadow = (mu0 < 0) & (impact_squared[:, 0] < ground*ground)
    result[shadow] = 0.
    return result


def _layer_response(tau, tau_scatter, phase_matrix, source_integral, mu, weights):
    """Cell-mean finite-volume source and exact exponential propagation."""
    absolute_mu = np.abs(mu)
    d = tau/absolute_mu
    transmission = np.exp(-d)
    if tau < 1e-6:
        a = 1-d/2+d*d/6-d**3/24
        b_over_tau = (1/(2*absolute_mu) - tau/(6*absolute_mu**2)
                      + tau*tau/(24*absolute_mu**3))
        f = 1/absolute_mu-tau/(2*absolute_mu**2)+tau*tau/(6*absolute_mu**3)
    else:
        a = -np.expm1(-d)/d
        b_over_tau = (1-a)/tau
        f = -np.expm1(-d)/tau
    redistribution = tau_scatter*.5*phase_matrix*weights[None, :]
    local = np.eye(len(mu))-b_over_tau[:, None]*redistribution
    response_and_source = solve(local, np.column_stack((np.diag(a), b_over_tau*source_integral)),
                                assume_a="gen")
    average_response, average_source = response_and_source[:, :-1], response_and_source[:, -1]
    out_response = np.diag(transmission)+f[:, None]*(redistribution @ average_response)
    out_source = f*(redistribution @ average_source+source_integral)
    return out_response, out_source, average_response, average_source


def _solve_wavelength(tau, tau_scatter, direct_mean, direct_ground_horizontal,
                      emission_integral, albedo, mu0, mu, weights, phases, asymmetry,
                      moments, phase_functions):
    layers, streams = len(tau), len(mu)
    down, up = np.flatnonzero(mu > 0), np.flatnonzero(mu < 0)
    flux_weights = 2*np.pi*weights*np.abs(mu)
    responses, sources, avg_responses, avg_sources = [], [], [], []
    corrections = []
    phase_cache = {}
    for i in range(layers):
        pm = None if moments is None else moments[i]
        pf = None if phase_functions is None else phase_functions[i]
        key = (str(phases[i]), float(asymmetry[i]), None if pm is None else tuple(pm), pf)
        if key not in phase_cache:
            phase_cache[key] = _redistribution(mu, weights, mu0, phases[i], asymmetry[i], pm, pf)
        phase_matrix, direct_phase, correction = phase_cache[key]
        q = tau_scatter[i]*direct_mean[i]/(4*np.pi)*direct_phase + emission_integral[i]/(4*np.pi)
        response = _layer_response(tau[i], tau_scatter[i], phase_matrix, q, mu, weights)
        for collection, value in zip((responses, sources, avg_responses, avg_sources), response):
            collection.append(value)
        corrections.append(correction)
    # Assemble the identical block-neighbour linear system directly in COO.
    # Sparse row slicing in a nested Python loop dominated fine-spectrum runs.
    responses, sources = np.asarray(responses), np.asarray(sources)
    count = layers*streams
    row_numbers = np.arange(count).reshape(layers, streams)
    neighbours = np.arange(layers)[:, None] + np.where(mu[None, :] > 0, -1, 1)
    internal = (neighbours >= 0) & (neighbours < layers)
    rows = row_numbers[internal]
    neighbour = neighbours[internal]
    ordinates = np.broadcast_to(np.arange(streams), (layers, streams))[internal]
    matrix_rows = [np.arange(count), np.repeat(rows, streams)]
    matrix_columns = [np.arange(count), (neighbour[:, None]*streams+np.arange(streams)).ravel()]
    matrix_values = [np.ones(count), -responses[neighbour, ordinates].ravel()]
    rhs = np.zeros(count)
    rhs[rows] = sources[neighbour, ordinates]
    reflection = albedo/np.pi
    bottom_rows = row_numbers[-1, up]
    reflected_response = reflection*(flux_weights[down] @ responses[-1, down])
    matrix_rows.append(np.repeat(bottom_rows, streams))
    matrix_columns.append(np.tile(row_numbers[-1], len(up)))
    matrix_values.append(-np.tile(reflected_response, len(up)))
    rhs[bottom_rows] = reflection*(direct_ground_horizontal+flux_weights[down] @ sources[-1, down])
    matrix = coo_matrix((np.concatenate(matrix_values),
                         (np.concatenate(matrix_rows), np.concatenate(matrix_columns))),
                        shape=(count, count)).tocsr()
    incoming = spsolve(matrix, rhs).reshape(layers, streams)
    average = np.array([c @ x+d for c, x, d in zip(avg_responses, incoming, avg_sources)])
    outgoing = np.array([b @ x+s for b, x, s in zip(responses, incoming, sources)])
    # Do not silently clamp a materially negative solution or conceal nonconvergence.
    scale = max(1.0, float(np.max(np.abs(average))), float(np.max(np.abs(incoming))))
    if not np.all(np.isfinite(average)) or np.min(average) < -1e-10*scale or np.min(incoming) < -1e-10*scale:
        raise ArithmeticError("Discrete-ordinate solve produced nonphysical intensities")
    residual = float(np.max(np.abs(matrix @ incoming.ravel()-rhs)))/max(1.0, float(np.max(np.abs(rhs))))
    boundary = np.zeros((layers+1, streams))
    boundary[0, up] = outgoing[0, up]
    boundary[-1, down] = outgoing[-1, down]
    boundary[-1, up] = incoming[-1, up]
    for i in range(1, layers):
        boundary[i, down] = outgoing[i-1, down]
        boundary[i, up] = outgoing[i, up]
    return (np.maximum(0, average), boundary[:, down] @ flux_weights[down],
            boundary[:, up] @ flux_weights[up], residual, max(corrections))


def solve_column(*, z_edges_m, wavelengths_nm, solar_irradiance_W_m2_nm,
                 absorption_m_inv, scattering_m_inv, solar_zenith_deg,
                 asymmetry=0.0, phase="hg", phase_moments=None,
                 phase_function: Callable | None = None, surface_albedo=0.0,
                 emission_photons_m3_s_nm=None, n_streams=8,
                 direct_geometry="plane_parallel", earth_radius_m=6371000.0,
                 max_layer_optical_depth=0.5, max_subdivisions=64,
                 direct_external_transmittance: Callable | None = None):
    """Solve all scattering orders for each spectral ordinate.

    ``solar_irradiance_W_m2_nm`` is irradiance normal to the solar beam, not
    horizontal irradiance. ``phase_function`` when provided is callable
    ``f(cos_scattering_angle, original_layer, wavelength_index)`` returning a
    nonnegative 4π-normalised phase. Arrays return in the input's bottom→top
    order. Boundary arrays have Nz+1 entries, layer quantities Nz entries.

    Spherical direct illumination is an explicitly hybrid approximation.
    Only the diffuse-volume-source budget closes in this mode: no false global
    plane-column energy claim is made for lateral/spherical twilight lighting.

    An optional external absorption screen is sampled on the same straight rays
    as the local direct beam. Its callable accepts (heights_m, zenith_deg,
    wavelength_index) and returns one transmission in [0,1] per height. It must
    describe only material outside this column; no diffuse return is supplied.
    A plane-parallel external screen must have height-independent transmission.
    """
    edges, waves = np.asarray(z_edges_m, dtype=float), np.asarray(wavelengths_nm, dtype=float)
    if edges.ndim != 1 or len(edges) < 2 or np.any(~np.isfinite(edges)) or np.any(np.diff(edges) <= 0):
        raise ValueError("z_edges_m must be a strictly increasing finite vector")
    if waves.ndim != 1 or len(waves) == 0 or np.any(~np.isfinite(waves)) or np.any(waves <= 0) or np.any(np.diff(waves) <= 0):
        raise ValueError("wavelengths_nm must be positive and strictly increasing")
    if not np.isfinite(solar_zenith_deg) or not 0 <= solar_zenith_deg <= 180:
        raise ValueError("solar_zenith_deg must lie in [0, 180]")
    if direct_geometry not in ("plane_parallel", "spherical"):
        raise ValueError("direct_geometry must be plane_parallel or spherical")
    if max_layer_optical_depth <= 0 or not np.isfinite(max_layer_optical_depth) or int(max_subdivisions) != max_subdivisions or not 1 <= max_subdivisions <= 512:
        raise ValueError("Invalid optical subdivision controls")
    nz, nw = len(edges)-1, len(waves)
    if direct_external_transmittance is not None and not callable(direct_external_transmittance):
        raise ValueError("direct_external_transmittance must be callable or None")

    def external(points, wave):
        points = np.atleast_1d(points)
        if direct_external_transmittance is None:
            return np.ones(len(points))
        values = np.asarray(direct_external_transmittance(points, solar_zenith_deg, wave), float)
        if values.shape != (len(points),) or not np.isfinite(values).all() or np.any((values < 0) | (values > 1)):
            raise ValueError("External direct transmission must have one finite value in [0,1] per height")
        return values
    absorption = _array(absorption_m_inv, (nz, nw), "absorption_m_inv")
    scattering = _array(scattering_m_inv, (nz, nw), "scattering_m_inv")
    solar = _array(solar_irradiance_W_m2_nm, (nw,), "solar irradiance")
    albedo = _array(surface_albedo, (nw,), "surface_albedo")
    g = _array(asymmetry, (nz, nw), "asymmetry", nonnegative=False)
    if np.any(albedo > 1) or np.any(np.abs(g) >= 1):
        raise ValueError("Albedo must be <=1 and asymmetry strictly inside (-1, 1)")
    phases = np.broadcast_to(np.asarray(phase), (nz, nw))
    moments = None
    if phase_moments is not None:
        pm = np.asarray(phase_moments, dtype=float)
        moments = np.broadcast_to(pm, (nz, nw, pm.shape[-1]))
    emission = _array(0 if emission_photons_m3_s_nm is None else emission_photons_m3_s_nm,
                      (nz, nw), "emission_photons_m3_s_nm")
    photon_energy = PLANCK*LIGHT_SPEED/(waves*1e-9)
    emission_watts = emission*photon_energy[None, :]
    mu, weights = angular_quadrature(n_streams)
    mu0 = math.cos(math.radians(solar_zenith_deg))
    dz = np.diff(edges)
    extinction = absorption+scattering
    actinic = np.zeros((nz, nw))
    direct_means = np.zeros((nz, nw))
    diffuse_absorbed, direct_absorbed = np.zeros((nz, nw)), np.zeros((nz, nw))
    down_diffuse, up_diffuse = np.zeros((nz+1, nw)), np.zeros((nz+1, nw))
    direct_boundary = np.zeros((nz+1, nw))
    residuals, phase_corrections, counts, unresolved = [], [], [], []
    direct_scattering_source = np.zeros(nw)
    external_top = np.ones(nw)
    for wave in range(nw):
        total_tau = extinction[:, wave]*dz
        subdivisions = np.maximum(1, np.minimum(max_subdivisions, np.ceil(total_tau/max_layer_optical_depth))).astype(int)
        # The sharp Earth-shadow boundary is a geometric discontinuity, not an
        # optical-depth feature. Split it explicitly so Gaussian integration
        # cannot light a whole coarse twilight cell from one quadrature point.
        shadow_height = None
        if direct_geometry == "spherical" and mu0 < 0 and abs(mu0) < 1:
            shadow_height = (earth_radius_m+edges[0])/math.sqrt(1-mu0*mu0)-earth_radius_m
        parts = []
        for i in range(nz):
            points = np.linspace(edges[i], edges[i+1], subdivisions[i]+1)
            if shadow_height is not None and edges[i] < shadow_height < edges[i+1]:
                points = np.unique(np.r_[points, shadow_height])
            subdivisions[i] = len(points)-1
            parts.append(points[:-1])
        owner = np.repeat(np.arange(nz), subdivisions)
        sub_edges = np.concatenate(parts+[edges[-1:]])
        sub_dz = np.diff(sub_edges)
        sub_tau = extinction[owner, wave]*sub_dz
        counts.append(len(owner))
        unresolved.append(float(np.max(sub_tau)))
        if len(owner)*n_streams > 200000:
            raise ValueError("Requested column exceeds the supported solver resource bound")
        if direct_geometry == "spherical":
            nodes, quadrature_weights = leggauss(8)
            positions = (sub_edges[:-1, None]+sub_edges[1:, None])/2 + sub_dz[:, None]*nodes[None, :]/2
            transmissions = spherical_direct_transmittance(positions.ravel(), edges, extinction[:, wave], solar_zenith_deg, earth_radius_m).reshape(-1, 8)
            transmissions *= external(positions.ravel(), wave).reshape(-1, 8)
            direct_mean = solar[wave]*(transmissions @ quadrature_weights)/2
            screen_boundary = external(sub_edges, wave)
            external_top[wave] = screen_boundary[-1]
            db = solar[wave]*spherical_direct_transmittance(sub_edges, edges, extinction[:, wave], solar_zenith_deg, earth_radius_m).ravel()*screen_boundary
        elif mu0 > 1e-12:
            screen_boundary = external(sub_edges, wave)
            if not np.allclose(screen_boundary, screen_boundary[-1], rtol=1e-12, atol=1e-15):
                raise ValueError("Plane-parallel external transmission must be independent of height")
            external_top[wave] = screen_boundary[-1]
            tau_above = np.r_[np.cumsum(sub_tau[::-1])[::-1], 0.0]
            db = solar[wave]*external_top[wave]*np.exp(-tau_above/mu0)
            d = sub_tau/mu0
            fraction = np.ones_like(d)
            np.divide(-np.expm1(-d), d, out=fraction, where=d > 0)
            direct_mean = db[1:]*fraction
        else:
            external_top[wave] = external(edges[-1:], wave)[0]
            direct_mean, db = np.zeros(len(owner)), np.zeros(len(owner)+1)
        original_boundaries = np.r_[0, np.cumsum(subdivisions)]
        direct_boundary[:, wave] = db[original_boundaries]
        if phase_function is None:
            pf = None
        else:
            original_phase_functions = [lambda cosine, i=i, w=wave: phase_function(cosine, i, w) for i in range(nz)]
            pf = [original_phase_functions[int(i)] for i in owner[::-1]]
        avg, fd, fu, residual, correction = _solve_wavelength(
            sub_tau[::-1], (scattering[owner, wave]*sub_dz)[::-1], direct_mean[::-1],
            max(mu0, 0)*db[0], (emission_watts[owner, wave]*sub_dz)[::-1], albedo[wave],
            mu0, mu, weights, phases[owner[::-1], wave], g[owner[::-1], wave],
            None if moments is None else moments[owner[::-1], wave], pf)
        avg = avg[::-1]
        scalar_diffuse = 2*np.pi*(avg @ weights)
        direct_scattering_source[wave] = np.sum(scattering[owner, wave]*sub_dz*direct_mean)
        for i in range(nz):
            sel = owner == i
            mean_direct = np.sum(direct_mean[sel]*sub_dz[sel])/dz[i]
            mean_diffuse = np.sum(scalar_diffuse[sel]*sub_dz[sel])/dz[i]
            direct_means[i, wave] = mean_direct
            actinic[i, wave] = (mean_direct+mean_diffuse)/photon_energy[wave]
            direct_absorbed[i, wave] = absorption[i, wave]*dz[i]*mean_direct
            diffuse_absorbed[i, wave] = absorption[i, wave]*dz[i]*mean_diffuse
        down_diffuse[:, wave] = fd[::-1][original_boundaries]
        up_diffuse[:, wave] = fu[::-1][original_boundaries]
        residuals.append(residual)
        phase_corrections.append(correction)
    direct_down = max(mu0, 0)*direct_boundary
    direct_up = max(-mu0, 0)*direct_boundary if direct_geometry == "spherical" else np.zeros_like(direct_boundary)
    volume_emission = np.sum(emission_watts*dz[:, None], axis=0)
    diffuse_input = direct_scattering_source+volume_emission+albedo*direct_down[0]
    diffuse_output = up_diffuse[-1]+(1-albedo)*down_diffuse[0]+np.sum(diffuse_absorbed, axis=0)
    diffuse_error = diffuse_input-diffuse_output
    total_absorption = direct_absorbed+diffuse_absorbed
    total_input = max(mu0, 0)*solar*external_top+volume_emission
    total_output = up_diffuse[-1]+(1-albedo)*(down_diffuse[0]+direct_down[0])+np.sum(total_absorption, axis=0)
    budget = {
        "units": "W m-2 nm-1", "diffuse_volume_source_input": diffuse_input,
        "diffuse_output_and_absorption": diffuse_output,
        "diffuse_closure_error": diffuse_error,
        "diffuse_relative_closure_error": np.abs(diffuse_error)/np.maximum(1e-300, np.maximum(diffuse_input, diffuse_output)),
        "direct_scattering_volume_source": direct_scattering_source,
        "emission_volume_source": volume_emission,
        "surface_absorption": (1-albedo)*(down_diffuse[0]+direct_down[0]),
        "plane_parallel_input": total_input if direct_geometry == "plane_parallel" else None,
        "plane_parallel_output_and_absorption": total_output if direct_geometry == "plane_parallel" else None,
        "plane_parallel_closure_error": total_input-total_output if direct_geometry == "plane_parallel" else None,
        "scope": ("Full discretised plane-column solar+emission energy balance" if direct_geometry == "plane_parallel"
                  else "Diffuse transport plus prescribed spherical direct-beam volume sources only; no closed 3-D/global solar energy claim"),
        "spherical_side_illumination": direct_geometry == "spherical",
        "external_screen_included_in_boundary_input": direct_external_transmittance is not None,
    }
    return {
        "z_edges_m": edges.copy(), "wavelengths_nm": waves.copy(),
        "actinic_photon_flux_m2_s_nm": actinic,
        "direct_actinic_photon_flux_m2_s_nm": direct_means/photon_energy[None, :],
        "down_flux_W_m2_nm": down_diffuse+direct_down,
        "up_flux_W_m2_nm": up_diffuse+direct_up,
        "diffuse_down_flux_W_m2_nm": down_diffuse, "diffuse_up_flux_W_m2_nm": up_diffuse,
        "direct_down_flux_W_m2_nm": direct_down, "direct_up_flux_W_m2_nm": direct_up,
        "absorbed_W_m2_nm": total_absorption,
        "direct_absorbed_W_m2_nm": direct_absorbed,
        "diffuse_absorbed_W_m2_nm": diffuse_absorbed, "budget": budget,
        "convergence": {"linear_relative_residual": np.array(residuals),
                        "quadrature_phase_normalization_correction": np.array(phase_corrections),
                        "n_streams": int(n_streams), "sub_layers_by_wavelength": counts,
                        "maximum_sub_layer_optical_depth": np.array(unresolved),
                        "requested_maximum_optical_depth": max_layer_optical_depth,
                        "resolution_convergence_tested": False,
                        "method": "positive scalar S_N, conservative cell-average source, exponential formal transport, sparse direct solve",
                        "direct_geometry": direct_geometry,
                        "spherical_direct_vertical_gauss_order": 8 if direct_geometry == "spherical" else None,
                        "earth_shadow_boundary_split": direct_geometry == "spherical",
                        "diffuse_geometry": "plane_parallel_column",
                        "polarization": False},
        "external_direct_screen": {"enabled": direct_external_transmittance is not None,
                                   "top_boundary_transmittance": external_top,
                                   "scope": "Prescribed absorption outside this column; external absorption is excluded from the local budget"},
    }

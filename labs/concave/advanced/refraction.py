"""Geometrical-optics rays in a prescribed real scalar refractive index.

The eikonal ray equations are dr/ds=p/n and dp/ds=grad(n), where p=n*u,
|u|=1 and s is geometrical arc length. The optical path satisfies dL/ds=n.
See Bourgoin et al. (2019), Analytical ray-tracing in planetary atmospheres,
https://doi.org/10.1051/0004-6361/201834962 . Adaptive integration computes a
physical curved ray, not a spherical coordinate inversion.

The optional dry-air dispersion helper uses Ciddor's standard-air coefficients
as documented by NIST, https://emtoolbox.nist.gov/Wavelength/Documentation.asp
and https://emtoolbox.nist.gov/wavelength/EquationA22.asp . Density scaling is
explicitly a dilute dry-air approximation, not the complete humid-air Ciddor
equation. Refractive optical path uses the phase index, not group delay.
"""
from __future__ import annotations

from collections.abc import Mapping

import numpy as np
from scipy.integrate import solve_ivp


def _vector(value, name):
    value = np.asarray(value, dtype=float)
    if value.shape != (3,) or not np.all(np.isfinite(value)):
        raise ValueError(f"{name} must be a finite three-vector")
    return value


def _positive(value, name, *, zero=False):
    value = float(value)
    if not np.isfinite(value) or value < 0 or (not zero and value == 0):
        raise ValueError(f"{name} must be finite and {'nonnegative' if zero else 'positive'}")
    return value


def _unit(value, name):
    value = _vector(value, name)
    length = np.linalg.norm(value)
    if not length:
        raise ValueError(f"{name} must have nonzero length")
    return value / length


def standard_dry_air_refractivity(wavelength_nm):
    """n-1 at 288.15 K, 101325 Pa, dry air, 450 ppm CO2 (Ciddor 1996).

    This standard-density dispersion formula is restricted here to 300--1690
    nm. It is not extrapolated into photodissociating ultraviolet wavelengths.
    """
    wavelength = np.asarray(wavelength_nm, dtype=float)
    if not np.all(np.isfinite(wavelength)) or np.any((wavelength < 300) | (wavelength > 1690)):
        raise ValueError("Standard dry-air dispersion is restricted to 300--1690 nm")
    inverse_um_squared = (1000.0 / wavelength) ** 2
    return 1e-8 * (5792105 / (238.0185 - inverse_um_squared)
                   + 167917 / (57.362 - inverse_um_squared))


def spherical_exponential_index(*, radius_m=6371000.0, scale_height_m=8000.0,
                                density_ratio_surface=1.0):
    """Return n(position, wavelength), grad(n) for a spherical dry-air profile.

    n-1 scales with a prescribed exp(-altitude/H) molecular density. No terrain,
    humidity or measured density profile is inferred. All directions are real
    world Cartesian directions; the centre is excluded.
    """
    radius = _positive(radius_m, "radius_m")
    scale_height = _positive(scale_height_m, "scale_height_m")
    ratio = _positive(density_ratio_surface, "density_ratio_surface", zero=True)

    def profile(position_m, wavelength_nm):
        position = _vector(position_m, "position_m")
        r = float(np.linalg.norm(position))
        if r <= 0:
            raise ValueError("A spherical refractive profile is undefined at its centre")
        exponent = -(r - radius) / scale_height
        if exponent > 100:
            raise ValueError("Ray leaves the valid altitude range of the exponential profile")
        refractivity = float(standard_dry_air_refractivity(wavelength_nm)) * ratio * np.exp(exponent)
        return 1 + refractivity, -refractivity / scale_height * position / r

    return profile


def column_index(z_m, number_density_m3, *, reference_number_density_m3=None):
    """Plane-stratified dry-air index from a supplied molecular density profile.

    Density is linearly interpolated and held constant beyond the end points.
    The gradient is the exact derivative of that interpolation, including zero
    outside. For a finite atmosphere append a zero-density top point explicitly.
    """
    heights = np.asarray(z_m, dtype=float)
    density = np.asarray(number_density_m3, dtype=float)
    if heights.ndim != 1 or len(heights) < 2 or density.shape != heights.shape:
        raise ValueError("z_m and number_density_m3 must be matching vectors of length at least two")
    if not np.all(np.isfinite(heights)) or np.any(np.diff(heights) <= 0):
        raise ValueError("z_m must be finite and strictly increasing")
    if not np.all(np.isfinite(density)) or np.any(density < 0):
        raise ValueError("number_density_m3 must be finite and nonnegative")
    reference = (101325 / (1.380649e-23 * 288.15) if reference_number_density_m3 is None
                 else _positive(reference_number_density_m3, "reference_number_density_m3"))
    slopes = np.diff(density) / np.diff(heights)

    def profile(position_m, wavelength_nm):
        z = _vector(position_m, "position_m")[2]
        spectral = float(standard_dry_air_refractivity(wavelength_nm)) / reference
        local_density = float(np.interp(z, heights, density))
        if z <= heights[0] or z >= heights[-1]:
            slope = 0.0
        else:
            interval = np.searchsorted(heights, z, side="right") - 1
            slope = float(slopes[interval])
        return 1 + spectral * local_density, np.array([0.0, 0.0, spectral * slope])

    return profile


def trace_ray(origin_m, direction, max_length_m, index_and_gradient, *,
              wavelength_nm=550.0, max_step_m=1000.0, sample_step_m=None,
              rtol=1e-9, position_atol_m=1e-5, momentum_atol=1e-11,
              events=None):
    """Trace an adaptive eikonal ray with an optical-path integral.

    index_and_gradient(position_m, wavelength_nm) returns (real n>0, grad_n/m).
    Optional events map names to scalar position functions; the first zero
    crossing terminates integration. Directions and optical-path values are
    returned together with the |p|=n constraint error and actual termination.
    """
    origin = _vector(origin_m, "origin_m")
    unit_direction = _unit(direction, "direction")
    length = _positive(max_length_m, "max_length_m", zero=True)
    wavelength = _positive(wavelength_nm, "wavelength_nm")
    max_step = _positive(max_step_m, "max_step_m")
    relative_tolerance = _positive(rtol, "rtol")
    position_tolerance = _positive(position_atol_m, "position_atol_m")
    momentum_tolerance = _positive(momentum_atol, "momentum_atol")
    if events is not None and not isinstance(events, Mapping):
        raise ValueError("events must map event names to position functions")

    def medium(position):
        n, gradient = index_and_gradient(np.asarray(position), wavelength)
        return _positive(n, "refractive index"), _vector(gradient, "index gradient")

    initial_index, _ = medium(origin)
    initial = np.r_[origin, initial_index * unit_direction, 0.0]

    def rhs(_, state):
        n, gradient = medium(state[:3])
        return np.r_[state[3:6] / n, gradient, n]

    event_names, wrapped_events = [], []
    for name, function in ({} if events is None else events).items():
        if not callable(function):
            raise ValueError("An event must be a callable scalar position function")

        def wrapped(_, state, callback=function):
            result = float(callback(state[:3]))
            if not np.isfinite(result):
                raise ValueError("Ray boundary event returned a nonfinite value")
            return result

        wrapped.terminal = True
        wrapped.direction = 0
        event_names.append(str(name))
        wrapped_events.append(wrapped)
    termination = "maximum_length"
    if length == 0:
        distances, states, evaluations = np.array([0.0]), initial[:, None], 0
    else:
        result = solve_ivp(rhs, (0.0, length), initial, method="DOP853", rtol=relative_tolerance,
                           atol=np.r_[np.full(3, position_tolerance), np.full(3, momentum_tolerance), position_tolerance],
                           max_step=max_step, dense_output=sample_step_m is not None,
                           events=wrapped_events or None)
        if not result.success:
            raise RuntimeError("Eikonal integration failed: " + result.message)
        distances, states, evaluations = result.t, result.y, result.nfev
        for name, found in zip(event_names, result.t_events or []):
            if len(found):
                termination = name
                break
        if sample_step_m is not None:
            step = _positive(sample_step_m, "sample_step_m")
            count = max(2, int(np.ceil(distances[-1] / step)) + 1)
            if count > 100000:
                raise ValueError("Ray sampling would create more than 100000 points")
            distances = np.linspace(0, distances[-1], count)
            states = result.sol(distances)
    positions, momenta = states[:3].T, states[3:6].T
    indices = np.array([medium(position)[0] for position in positions])
    norms = np.linalg.norm(momenta, axis=1)
    directions = momenta / norms[:, None]
    optical_paths = states[6]
    constraint_error = float(np.max(np.abs(norms - indices)))
    if not np.all(np.isfinite(states)) or constraint_error > max(1e-7, 1000 * relative_tolerance):
        raise RuntimeError("The numerical ray violates the eikonal momentum constraint")
    return {"positions_m": positions, "directions": directions, "momenta": momenta,
            "arc_lengths_m": distances, "optical_paths_m": optical_paths,
            "refractive_indices": indices, "geometric_length_m": float(distances[-1]),
            "optical_path_m": float(optical_paths[-1]), "termination": termination,
            "momentum_constraint_max_error": constraint_error,
            "function_evaluations": evaluations, "wavelength_nm": wavelength,
            "method": "Adaptive DOP853 eikonal integration; scalar phase index"}


def refract_direction(direction, normal_from_medium1_to2, n1, n2):
    """Snell transmission or total internal reflection at a lossless plane.

    The supplied normal points toward medium 2, and the incident direction must
    point toward that normal. Fresnel Rs/Rp are power reflectances. This helper
    handles a discontinuity; trace_ray itself assumes a differentiable medium.
    """
    incident = _unit(direction, "direction")
    normal = _unit(normal_from_medium1_to2, "normal")
    first, second = _positive(n1, "n1"), _positive(n2, "n2")
    cosine_i = float(np.dot(incident, normal))
    if cosine_i < -1e-13:
        raise ValueError("Incident direction must approach medium 2 along the supplied normal")
    cosine_i = max(0.0, cosine_i)
    tangent = first / second * (incident - cosine_i * normal)
    sine_squared_t = float(np.dot(tangent, tangent))
    if sine_squared_t > 1 + 1e-13:
        reflected = incident - 2 * cosine_i * normal
        return {"direction": reflected, "transmitted": False,
                "total_internal_reflection": True, "reflectance_s": 1.0,
                "reflectance_p": 1.0, "power_transmission_unpolarized": 0.0}
    cosine_t = np.sqrt(max(0.0, 1 - sine_squared_t))
    transmitted = tangent + cosine_t * normal
    if first == second:
        rs, rp = 0.0, 0.0
    else:
        rs = ((first * cosine_i - second * cosine_t) / (first * cosine_i + second * cosine_t)) ** 2
        rp = ((first * cosine_t - second * cosine_i) / (first * cosine_t + second * cosine_i)) ** 2
    return {"direction": transmitted, "transmitted": True,
            "total_internal_reflection": False, "reflectance_s": float(rs),
            "reflectance_p": float(rp),
            "power_transmission_unpolarized": float(1 - (rs + rp) / 2)}

"""Batched implementation of the existing scalar discrete-ordinate equations.

The archived v2.2 solver remains byte-for-byte unchanged. This opt-in backend
uses its original validated column function in an isolated globals dictionary,
replacing only the per-wavelength kernel. No global module is monkey-patched.
The local layer systems are solved as a NumPy batch; the sparse global system,
phase quadrature, source terms, positivity bound and residual are unchanged.
This is a performance implementation, not an independent physical algorithm.
"""
from __future__ import annotations

from dataclasses import asdict
from collections import OrderedDict
import hashlib
import math
from pathlib import Path
from types import FunctionType, SimpleNamespace

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from labs.concave.advanced import coupled, radiation
from labs.concave.advanced.settings import Experiment


# Only quantities independent of evolving absorber concentrations are cached.
# Finite budgets prevent refinement studies from accumulating unbounded arrays.
_geometry_cache = OrderedDict()
_geometry_bytes = 0
_phase_objects = OrderedDict()
GEOMETRY_CACHE_BYTES = 192 * 1024 * 1024


def spherical_direct_transmittance(z_m, z_edges_m, extinction_m_inv,
                                    solar_zenith_deg, earth_radius_m=6371000.0):
    """Reuse exact shell lengths; always recompute attenuation with current gas."""
    global _geometry_bytes
    edges = np.asarray(z_edges_m, dtype=float)
    points = np.atleast_1d(np.asarray(z_m, dtype=float))
    beta = np.asarray(extinction_m_inv, dtype=float)
    # Keep the original public input validation, even on a cache hit.
    if (edges.ndim != 1 or len(edges) < 2 or not np.isfinite(edges).all()
            or np.any(np.diff(edges) <= 0) or beta.ndim < 1
            or beta.shape[0] != len(edges)-1 or not np.isfinite(beta).all()
            or np.any(beta < 0) or not np.isfinite(earth_radius_m) or earth_radius_m <= 0
            or points.ndim != 1 or not np.isfinite(points).all()
            or not 0 <= solar_zenith_deg <= 180 or np.any(points < edges[0])
            or np.any(points > edges[-1]) or np.any(earth_radius_m+edges <= 0)):
        return radiation.spherical_direct_transmittance(
            z_m, z_edges_m, extinction_m_inv, solar_zenith_deg, earth_radius_m)
    key = (edges.tobytes(), points.tobytes(), float(solar_zenith_deg), float(earth_radius_m))
    cached = _geometry_cache.pop(key, None)
    if cached is None:
        mu0 = math.cos(math.radians(solar_zenith_deg))
        radii = earth_radius_m+edges
        radius = earth_radius_m+points[:, None]
        impact_squared = radius*radius*(1-mu0*mu0)
        end = -radius*mu0+np.sqrt(np.maximum(0., radii[-1]**2-impact_squared))
        discriminant = radii[None, :]**2-impact_squared
        root = np.sqrt(np.maximum(0., discriminant))
        lower = np.where(discriminant > 0, np.maximum(0., -radius*mu0-root), 0.)
        upper = np.where(discriminant > 0, np.minimum(end, -radius*mu0+root), 0.)
        a, b = lower[:, 1:], upper[:, 1:]
        c, d = lower[:, :-1], upper[:, :-1]
        lengths = np.maximum(0., b-a)-np.maximum(0., np.minimum(b, d)-np.maximum(a, c))
        shadow = (mu0 < 0) & (impact_squared[:, 0] < radii[0]**2)
        cached = (lengths, shadow)
        size = lengths.nbytes+shadow.nbytes
        if size <= GEOMETRY_CACHE_BYTES:
            while _geometry_cache and _geometry_bytes+size > GEOMETRY_CACHE_BYTES:
                _, removed = _geometry_cache.popitem(last=False)
                _geometry_bytes -= sum(v.nbytes for v in removed)
            _geometry_bytes += size
            _geometry_cache[key] = cached
    else:
        _geometry_cache[key] = cached
    lengths, shadow = cached
    result = np.exp(-np.tensordot(lengths, beta, axes=1))
    result[shadow] = 0.
    return result


class _PhaseCache:
    """Cache phase quadrature only; absorption and source never enter this cache."""
    def __init__(self, function, layers, waves):
        self.function, self.layers, self.waves = function, layers, waves
        self.quadratures = {}

    def __call__(self, cosine, layer, wave):
        return self.function(cosine, layer, wave)

    def redistribution(self, layer, wave, mu, weights, mu0, phase, g, moments, function):
        key = (mu.tobytes(), weights.tobytes(), float(mu0), str(phase), float(g),
               None if moments is None else tuple(moments))
        if key not in self.quadratures:
            self.quadratures[key] = (np.empty((self.layers,self.waves,len(mu),len(mu))),
                np.empty((self.layers,self.waves,len(mu))),np.empty((self.layers,self.waves)),
                np.zeros((self.layers,self.waves), dtype=bool))
        matrices, vectors, errors, ready = self.quadratures[key]
        if not ready[layer,wave]:
            matrix, vector, error = radiation._redistribution(mu,weights,mu0,phase,g,moments,function)
            matrices[layer,wave],vectors[layer,wave],errors[layer,wave]=matrix,vector,error
            ready[layer,wave]=True
        return matrices[layer,wave],vectors[layer,wave],float(errors[layer,wave])


def _redistribution(mu, weights, mu0, phase, g, moments=None, phase_function=None):
    # The original solve_column deliberately creates this layer/wavelength
    # adapter. Detect our own wrapped phase object; generic callbacks fall back.
    if phase_function is not None and getattr(phase_function,'__closure__',None):
        objects = [cell.cell_contents for cell in phase_function.__closure__]
        cached = next((v for v in objects if isinstance(v,_PhaseCache)),None)
        defaults = phase_function.__defaults__
        if cached is not None and defaults is not None and len(defaults)==2:
            return cached.redistribution(*defaults,mu,weights,mu0,phase,g,moments,phase_function)
    return radiation._redistribution(mu,weights,mu0,phase,g,moments,phase_function)


def build_optics(config, z_edges_m, wavelengths_nm, temperature_K,
                 air_number_density_m3, concentrations_m3):
    optics = coupled.build_optics(config,z_edges_m,wavelengths_nm,temperature_K,
                                  air_number_density_m3,concentrations_m3)
    # In the original build_optics phase weights depend only on prescribed air,
    # aerosol and droplets, never on gas absorption or evolving concentrations.
    key = (repr(sorted(config.to_dict().items())),np.asarray(z_edges_m).tobytes(),
           np.asarray(wavelengths_nm).tobytes(),np.asarray(air_number_density_m3).tobytes())
    cached = _phase_objects.pop(key,None)
    if cached is None:
        cached = _PhaseCache(optics['phase_function'],len(z_edges_m)-1,len(wavelengths_nm))
    _phase_objects[key]=cached
    while len(_phase_objects)>2:
        _phase_objects.popitem(last=False)
    optics['phase_function']=cached
    return optics


def _bind(function, **overrides):
    """Explicit dependency injection into a copy; never change module globals."""
    result = FunctionType(function.__code__, {**function.__globals__, **overrides},
                          function.__name__, function.__defaults__, function.__closure__)
    result.__kwdefaults__ = function.__kwdefaults__
    return result


def _solve_wavelength(tau, tau_scatter, direct_mean, direct_ground_horizontal,
                      emission_integral, albedo, mu0, mu, weights, phases,
                      asymmetry, moments, phase_functions):
    layers, streams = len(tau), len(mu)
    down, up = np.flatnonzero(mu > 0), np.flatnonzero(mu < 0)
    flux_weights = 2*np.pi*weights*np.abs(mu)
    matrices, vectors, corrections, cache = [], [], [], {}
    for i in range(layers):
        pm = None if moments is None else moments[i]
        pf = None if phase_functions is None else phase_functions[i]
        key = (str(phases[i]), float(asymmetry[i]), None if pm is None else tuple(pm), pf)
        if key not in cache:
            cache[key] = _redistribution(mu, weights, mu0, phases[i], asymmetry[i], pm, pf)
        matrix, vector, correction = cache[key]
        matrices.append(matrix); vectors.append(vector); corrections.append(correction)
    phase = np.asarray(matrices)
    q = tau_scatter[:, None]*direct_mean[:, None]/(4*np.pi)*np.asarray(vectors)
    q = q + emission_integral[:, None]/(4*np.pi)
    absolute_mu = np.abs(mu)[None, :]
    depth = tau[:, None]
    d = depth/absolute_mu
    transmission = np.exp(-d)
    small = tau < 1e-6
    a, b_over_tau, f = np.empty_like(d), np.empty_like(d), np.empty_like(d)
    a[small] = 1-d[small]/2+d[small]**2/6-d[small]**3/24
    b_over_tau[small] = (1/(2*absolute_mu)-depth[small]/(6*absolute_mu**2)
                         + depth[small]**2/(24*absolute_mu**3))
    f[small] = 1/absolute_mu-depth[small]/(2*absolute_mu**2)+depth[small]**2/(6*absolute_mu**3)
    a[~small] = -np.expm1(-d[~small])/d[~small]
    b_over_tau[~small] = (1-a[~small])/depth[~small]
    f[~small] = -np.expm1(-d[~small])/depth[~small]
    eye = np.eye(streams)
    redistribution = tau_scatter[:, None, None]*.5*phase*weights[None, None, :]
    local = eye[None, :, :]-b_over_tau[:, :, None]*redistribution
    rhs_local = np.concatenate((eye[None, :, :]*a[:, :, None], (b_over_tau*q)[:, :, None]), axis=2)
    response_and_source = np.linalg.solve(local, rhs_local)
    avg_responses, avg_sources = response_and_source[:, :, :-1], response_and_source[:, :, -1]
    responses = (eye[None, :, :]*transmission[:, :, None]
                 + f[:, :, None]*(redistribution @ avg_responses))
    sources = f*((redistribution @ avg_sources[:, :, None])[:, :, 0]+q)
    count = layers*streams
    row_numbers = np.arange(count).reshape(layers, streams)
    neighbours = np.arange(layers)[:, None]+np.where(mu[None, :] > 0, -1, 1)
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
    average = (avg_responses @ incoming[:, :, None])[:, :, 0]+avg_sources
    outgoing = (responses @ incoming[:, :, None])[:, :, 0]+sources
    scale = max(1.0, float(np.max(np.abs(average))), float(np.max(np.abs(incoming))))
    if (not np.all(np.isfinite(average)) or np.min(average) < -1e-10*scale
            or np.min(incoming) < -1e-10*scale):
        raise ArithmeticError("Discrete-ordinate solve produced nonphysical intensities")
    residual = float(np.max(np.abs(matrix @ incoming.ravel()-rhs)))/max(1.0, float(np.max(np.abs(rhs))))
    boundary = np.zeros((layers+1, streams))
    boundary[0, up] = outgoing[0, up]
    boundary[-1, down] = outgoing[-1, down]
    boundary[-1, up] = incoming[-1, up]
    boundary[1:-1, down] = outgoing[:-1, down]
    boundary[1:-1, up] = outgoing[1:, up]
    return (np.maximum(0, average), boundary[:, down] @ flux_weights[down],
            boundary[:, up] @ flux_weights[up], residual, max(corrections))


solve_column = _bind(radiation.solve_column, _solve_wavelength=_solve_wavelength,
                     spherical_direct_transmittance=spherical_direct_transmittance)


def _radiation_state(*args, **kwargs):
    return _bind(coupled._radiation_state, build_optics=build_optics,
                 radiation=SimpleNamespace(solve_column=solve_column))(*args, **kwargs)


class ResearchExperiment(Experiment):
    """Same physical contract with explicit opt-in research resolution bounds.

    This class changes resource bounds, never the numerical acceptance policy.
    Existing production configurations and their hashes remain unchanged.
    """
    def validate(self):
        value = asdict(self)
        for name, low, high in (("vertical_refinement", 1, 64), ("chemistry_rtol", 1e-11, 1e-3)):
            number = value[name]
            if (isinstance(number, bool) or not isinstance(number, (int, float))
                    or not math.isfinite(number) or not low <= number <= high):
                raise ValueError(f"Research {name} must be finite in [{low}, {high}]")
        if not isinstance(self.vertical_refinement, int):
            raise ValueError("Research vertical_refinement must be an integer")
        value["vertical_refinement"] = min(8, self.vertical_refinement)
        value["chemistry_rtol"] = max(1e-8, self.chemistry_rtol)
        Experiment(**value).validate()


def run_experiment(value, *, progress=None):
    config = value if isinstance(value, ResearchExperiment) else ResearchExperiment.from_dict(value)
    result = _bind(coupled.run_experiment, _radiation_state=_radiation_state)(config, progress=progress)
    result["execution_backend"] = {
        "name": "batched_scalar_discrete_ordinates.v2_cached_geometry_and_phase",
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "physical_algorithm_changed": False,
        "independent_physical_validation": False,
        "maximum_research_vertical_refinement": 64,
        "minimum_research_chemistry_rtol": 1e-11,
    }
    return result

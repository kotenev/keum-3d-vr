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
import hashlib
import math
from pathlib import Path
from types import FunctionType, SimpleNamespace

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from labs.concave.advanced import coupled, radiation
from labs.concave.advanced.settings import Experiment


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
            cache[key] = radiation._redistribution(mu, weights, mu0, phases[i], asymmetry[i], pm, pf)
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


solve_column = _bind(radiation.solve_column, _solve_wavelength=_solve_wavelength)


def _radiation_state(*args, **kwargs):
    return _bind(coupled._radiation_state,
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
        "name": "batched_scalar_discrete_ordinates.v1",
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "physical_algorithm_changed": False,
        "independent_physical_validation": False,
        "maximum_research_vertical_refinement": 64,
        "minimum_research_chemistry_rtol": 1e-11,
    }
    return result

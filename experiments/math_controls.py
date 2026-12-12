"""Finite numerical cross-checks for the four partially formalized statements."""
import json

import numpy as np
from scipy.integrate import solve_ivp
from scipy.linalg import expm
from scipy.sparse.csgraph import connected_components


def graph_checks(weights):
    w = np.asarray(weights, float)
    if not np.allclose(w, w.T, atol=0, rtol=0) or not np.isfinite(w).all() or np.min(w) < 0:
        raise ValueError("Expected finite nonnegative symmetric weights")
    degree = w.sum(axis=1)
    lap = np.diag(degree)-w
    n = len(w)
    count, labels = connected_components(w, directed=False)
    inds = np.eye(count)[labels]
    projection = (inds / inds.sum(axis=0)) @ inds.T
    h = .9/degree.max() if degree.max() else 1.
    update = np.eye(n)-h*lap
    diff = expm(-lap)
    rate = np.linalg.norm(update-projection, 2)
    if (update.min() < 0 or diff.min() < -1e-13 or rate >= 1 or
            not np.allclose(diff.sum(axis=0), 1, atol=1e-12, rtol=0)):
        raise ArithmeticError("Positivity, mass or contraction check failed")
    for operator in (diff, update):
        if not np.allclose(np.linalg.matrix_power(operator, 2048), projection, atol=1e-10, rtol=0):
            raise ArithmeticError("Component average not reached on test graph")
    return dict(components=count, step=float(h), euler_contraction=float(rate))


def ring(n, d, tp=1.):
    if n < 5 or d < 0 or tp <= 0:
        raise ValueError("Outside the registered ring model")
    shifts = np.roll(np.eye(n), 1, axis=1)
    operator = ((-2*d-tp/2)*np.eye(n) + (d+tp/2)*(shifts+shifts.T)
                - (tp/4)*(shifts@shifts + shifts.T@shifts.T))
    modes = np.arange(n)*2*np.pi/n
    fourier = np.exp(1j*np.outer(np.arange(n), modes))/np.sqrt(n)
    c = np.cos(modes)
    rates = (1-c)*(tp*c-2*d)
    error = max(np.max(abs(operator@fourier-fourier*rates)),
                np.max(abs(fourier.conj().T@fourier-np.eye(n))),
                np.max(abs(np.linalg.eigvalsh(operator)-np.sort(rates))))
    if error > 1e-12 or (max(rates[1:]) > 1e-12) != (d/tp < np.cos(2*np.pi/n)/2-1e-12):
        raise ArithmeticError("Fourier or threshold disagreement")
    return float(error)


def kuramoto():
    errors = []
    for omega in (-1.5, -1., -.4, 0., .4, 1., 1.5):
        for delta in (-2., .1, 2.8):
            # Projective lift of tan(delta/2) for K=1, including its pole.
            matrix = np.array([[-.5, omega/2], [-omega/2, .5]])
            v = np.array([np.sin(delta/2), np.cos(delta/2)])
            sol = solve_ivp(lambda t, y: omega-np.sin(y), [0, 10], [delta],
                            method="DOP853", rtol=1e-12, atol=1e-13, t_eval=np.linspace(0, 10, 101))
            if not sol.success:
                raise ArithmeticError(sol.message)
            for t, angle in zip(sol.t, sol.y[0]):
                a, b = expm(t*matrix)@v
                errors.append(abs(np.exp(1j*angle)-(b+1j*a)**2/(a*a+b*b)))
    if max(errors) > 1e-9:
        raise ArithmeticError("Phase disagreement")
    return float(max(errors))


def check():
    rng = np.random.default_rng(42)
    a = rng.uniform(.25, 1., (8, 8))
    w = np.triu(a, 1)
    w[:4, 4:] = w[:, 7] = 0
    sizes = [5, 6, 7, 8, 13, 21, 34, 55, 89]
    errors = [ring(n, d) for n in sizes for d in (0., .3, .5, np.cos(2*np.pi/n)/2)]
    return dict(kernel_checked=False, ring_sizes=sizes, ring_cases=len(errors),
                max_ring_residual=max(errors), phase_cases=21, max_phase_error=kuramoto(),
                weighted_graph=graph_checks(w+w.T), zero_graph=graph_checks(np.zeros((3, 3))))


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))

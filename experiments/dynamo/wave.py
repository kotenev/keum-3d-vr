"""Axisymmetric E_phi Maxwell sector in a conducting annulus, coupled transverse modes."""
import argparse
from pathlib import Path
import numpy as np
from scipy.constants import c, mu_0
from scipy.sparse import coo_matrix, diags
from scipy.sparse.linalg import splu
from scipy.special import hankel1e, hankel2e, kve, ive
from experiments.horizons.optics import F0, RADIUS, INNER, WALL, gap
from . import ROOT, save

A, B = INNER*RADIUS, RADIUS


def shape(r, flat, offset, tilt):
    if flat:
        d, deriv = .0032+0*r, 0*r
    else:
        d = gap(r/B)
        n = WALL*(B/r)**2
        deriv = -2*d*n*n/(r*(1-n*n))
    return d+offset+tilt*(r-(A+B)/2)/(B-A), deriv+tilt/(B-A)


def port(r, d, k, modes, side):
    # Outgoing radial log derivative for sqrt(r) H_1, and regular/decaying evanescent modes.
    beta = k*k-(np.pi*modes/d)**2
    if not (beta[0] > 0 and np.all(beta[1:] < 0)):
        raise ValueError("Port must have exactly one propagating transverse mode")
    a = np.sqrt(beta[0])
    h = hankel1e if side == 1 else hankel2e
    z = a*r
    active = side*(a*h(0, z)/h(1, z)-.5/r)
    b = np.sqrt(-beta[1:])
    f = kve if side == 1 else ive
    closed = -b*f(0, b*r)/f(1, b*r)-side*.5/r
    return np.r_[active, closed]


def basis(modes):
    u, weights = np.polynomial.legendre.leggauss(64)
    t = (.5+.5*u)[:, None]
    angle = t*np.pi*modes
    s = np.sin(angle)
    # Derivative in r of the normalized moving basis at fixed physical z.
    derivative = -.5*s-angle*np.cos(angle)
    return (s.T*weights) @ derivative, (derivative.T*weights) @ derivative


def solve(elements=192, count=4, frequency=F0, flat=False, offset=0., tilt=0., conductivity=None):
    if elements < 1 or count < 1 or count > 16:
        raise ValueError("Invalid mesh")
    m = np.arange(1, count+1)
    k = 2*np.pi*frequency/c
    length = (B-A)/elements
    nodes = np.linspace(0., 1., 4)
    t, w = np.polynomial.legendre.leggauss(6)
    t, w = .5*(1+t), .5*length*w
    poly = [np.poly1d(np.poly(np.delete(nodes, i))) for i in range(4)]
    v = np.stack([p(t)/p(x) for p, x in zip(poly, nodes)], axis=1)
    dv = np.stack([p.deriv()(t)/p(x)/length for p, x in zip(poly, nodes)], axis=1)
    r = A+length*(np.arange(elements)[:, None]+t)
    d, dr = shape(r, flat, offset, tilt)
    if d.min() <= 0:
        raise ValueError("Gap must be positive")
    a, b = basis(m)
    base = np.eye(count)
    # u = sqrt(r) E_phi. The radial curvature potential is +3/(4 r^2).
    blocks = np.zeros((elements, 4, count, 4, count), complex)
    def add(factor, left, right, matrix):
        values = np.einsum("eq,qi,qj,q->eij", factor, left, right, w)
        blocks[:] += values[:, :, None, :, None]*matrix[None, None, :, None, :]
    add(np.ones_like(r), dv, dv, base)
    add(.75/r**2-k*k, v, v, base)
    add(1/d**2, v, v, np.diag((m*np.pi)**2))
    add(dr/d, dv, v, a)
    add(dr/d, v, dv, a.T)
    add((dr/d)**2, v, v, b)
    if conductivity is not None:
        # First-order complex wall displacement of half a skin depth per face.
        skin = np.sqrt(2/(2*np.pi*frequency*mu_0*conductivity))
        wall = np.pi**2*np.outer(m, m)*(1+(-1.)**np.add.outer(m, m))
        add(-(1+1j)*skin/d**3, v, v, wall)
    ids = np.arange(4*count)[None, :]+np.arange(elements)[:, None]*3*count
    i, j = np.broadcast_arrays(ids[:, :, None], ids[:, None, :])
    size = (3*elements+1)*count
    mat = coo_matrix((blocks.ravel(), (i.ravel(), j.ravel())), shape=(size, size)).tocsc()
    adm = np.zeros(size, complex)
    for radius, side, sl in [(A, -1, slice(0, count)), (B, 1, slice(-count, None))]:
        adm[sl] = port(radius, shape(radius, flat, offset, tilt)[0], k, m, side)
    idx = np.array([0, size-count])
    power = adm[idx].imag
    rhs = np.zeros((size, 2), complex)
    rhs[idx, [0, 1]] = -2j*np.sqrt(power)
    u = splu(mat-diags(adm, format="csc"), permc_spec="NATURAL").solve(rhs)
    s = np.sqrt(power[:, None])*u[idx]-np.eye(2)
    if (not np.isfinite(s).all() or abs(s[1, 0]-s[0, 1]) > 1e-8 or
            np.linalg.norm(s, 2) > 1+1.e-8 or
            (conductivity is None and np.max(abs(s.conj().T @ s-np.eye(2))) > 1.e-8)):
        raise ArithmeticError("Wave reciprocity or passivity")
    return s


def record(**args):
    s = solve(**args)
    r, t = s[0, 0], s[1, 0]
    return dict(parameters=args, reflection=abs(r)**2, transmission=abs(t)**2,
                phase_rad=float(np.angle(t)), S_real=s.real.tolist(), S_imag=s.imag.tolist(),
                reciprocity=float(abs(t-s[0, 1])), absorbed=1-abs(r)**2-abs(t)**2)


def report():
    mesh = [record(elements=n) for n in (48, 96, 192, 384, 768)]
    modes = [record(elements=384, count=j) for j in (1, 2, 4, 8, 12)]
    frequency = [record(frequency=float(f), flat=k) for f in np.linspace(.99*F0, 1.01*F0, 25)
                 for k in (False, True)]
    errors = [record(offset=a*1.e-6, tilt=b*1.e-6, conductivity=5.8e7)
              for a in (-10, 0, 10) for b in (-10, 0, 10)]
    return dict(mesh=mesh, modes=modes, frequency=frequency, tolerances=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"bench")
    save(parser.parse_args().folder/"waves.json", report())

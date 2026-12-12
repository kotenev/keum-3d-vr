"""Thin-shell wind dynamo with collisional ion mobility and a skew Hall block."""
import numpy as np
from scipy.constants import e, m_e, atomic_mass
from scipy.sparse import csr_matrix, diags, vstack
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve
from experiments.coupled import upper
from experiments.horizons.sphere import advance


def gradients(g):
    """Four collocated one-sided stencils. Polar exterior faces are closed."""
    n = g.n
    ids = np.arange(2*n*n).reshape(n, 2*n)
    cols = ids.ravel()
    parts = []
    for axis, dx in ((1, g.dx), (0, g.dy)):
        pair = []
        for sign in (-1, 1):
            neighbor = np.roll(ids, -sign, axis)
            if axis == 0:
                i = -1 if sign == 1 else 0
                neighbor[i] = ids[i]
            w = np.broadcast_to(sign/dx, ids.shape).ravel()
            pair.append(csr_matrix((np.r_[-w, w], (np.tile(cols, 2),
                                   np.r_[cols, neighbor.ravel()])), shape=(ids.size, ids.size)))
        parts.append(pair)
    return (vstack([parts[0][i] for i in (0, 0, 1, 1)]),
            vstack([parts[1][i] for i in (0, 1, 0, 1)]))


def solve(g, grad, p, h, mx, my, scaled=True):
    """Solve G^T W J = 0. Fix one gauge per electrically connected component."""
    gx, gy = grad
    shape = (g.n, 2*g.n)
    def repeat(field):
        return np.tile(np.broadcast_to(field, shape).ravel(), 4)

    a = repeat(g.area)/4
    if np.min(p) < 0 or np.any((p == 0) & (h != 0)):
        raise ValueError("Invalid conductivity")
    wp, wh = diags(a*repeat(p)), diags(a*repeat(h))
    symmetric = gx.T @ wp @ gx + gy.T @ wp @ gy
    cross = gx.T @ wh @ gy
    matrix = symmetric+cross-cross.T
    tx, ty = repeat(mx), repeat(my)
    source = gx.T @ (wp @ tx+wh @ ty)+gy.T @ (wp @ ty-wh @ tx)
    _, components = connected_components(symmetric, directed=False)
    keep = np.ones(p.size, dtype=bool)
    anchors = np.unique(components, return_index=True)[1]
    if scaled:
        # A first-cell gauge in the dark polar cap can be effectively disconnected.
        diagonal = symmetric.diagonal()
        order = np.argsort(-diagonal, kind="stable")
        anchors = order[np.unique(components[order], return_index=True)[1]]
    keep[anchors] = False
    phi = np.zeros(p.size)
    if keep.any():
        sub = matrix[keep][:, keep]
        if scaled:
            scale = 1/np.sqrt(diagonal[keep])
            norm = diags(scale)
            phi[keep] = scale*spsolve((norm @ sub @ norm).tocsc(), scale*source[keep])
        else:
            phi[keep] = spsolve(sub, source[keep])
    ex, ey = -gx @ phi, -gy @ phi
    x, y = ex+tx, ey+ty
    jx, jy = repeat(p)*x+repeat(h)*y, repeat(p)*y-repeat(h)*x
    imbalance = np.max(abs(gx.T @ (a*jx)+gy.T @ (a*jy)))
    residual = float(imbalance/max(np.max(abs(source)), 1.e-12))
    heating = repeat(p)*(x*x+y*y)
    work = tx*jx+ty*jy
    error = float(abs(a @ (heating-work))/max(a @ heating, a @ abs(work), 1.e-12))
    if not (residual < 1.e-8 and error < 1.e-7 and np.all(np.isfinite(phi))):
        raise ArithmeticError(("Dynamo balance", residual, error))
    def avg(v):
        return v.reshape(4, *shape).mean(0)
    return dict(potential=phi.reshape(shape), Ex=avg(ex), Ey=avg(ey), Jx=avg(jx), Jy=avg(jy),
                joule=avg(heating), mechanical=avg(work), pedersen=p, hall=h), residual, error


def mobility(neutrals, magnetic, collision_scale=1.):
    """Phenomenological momentum-transfer rates in m^3/s, including electron sign."""
    masses = np.array([upper.MASS[k]*atomic_mass for k in upper.ion.IONS]+[m_e])
    charge = np.array([e]*4+[-e])
    rate = np.array([1.e-15]*4+[5.e-14])*collision_scale
    if np.min(neutrals) <= 0 or collision_scale <= 0:
        raise ValueError("Collision frequency")
    specific = (charge/masses)[:, None, None, None]
    nu = neutrals*rate[:, None, None, None]
    omega = specific*magnetic
    coeff = specific/(nu*nu+omega*omega)
    return coeff*nu, coeff*omega


def step(g, grad, density, neutrals, wind, dt, field=5.e-5, collision_scale=1., hall=True, scaled=True):
    if g.n % 2:
        raise ValueError("Even latitude count for the radial-field approximation")
    magnetic = -field*np.sin(g.lat)
    u, v = wind
    mx, my = magnetic*v, -magnetic*u
    mp, mh = mobility(neutrals, magnetic, collision_scale)
    if not hall:
        mh = mh*0
    charge = e*np.concatenate((density, -density.sum(0, keepdims=True)), axis=0)
    def integrate(m):
        return np.einsum("szij,z->ij", m*charge, upper.DZ)
    maps, residual, power = solve(g, grad, integrate(mp), integrate(mh), mx, my, scaled)
    fx, fy = maps["Ex"]+mx, maps["Ey"]+my
    east = u+mp[:-1]*fx+mh[:-1]*fy
    north = v+mp[:-1]*fy-mh[:-1]*fx
    flows = (.5*g.east*(east+np.roll(east, -1, -1)),
             .5*g.north*(north+np.roll(north, -1, -2)))
    new, diag = advance(g, density, flows, dt, 1.e4)
    diag.update(current_residual=residual, work_residual=power, joule_W_m2=float(g.mean(maps["joule"])),
                max_velocity=float(np.max(np.hypot(east, north))),
                potential_span_V=float(np.ptp(maps["potential"])))
    return new, maps, diag

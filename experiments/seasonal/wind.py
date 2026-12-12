"""Hydrostatic pressure gradients and conservative finite-volume tracer advection."""
import numpy as np
from experiments.continuum.globe import G, R, DAY, CP
from experiments.coupled.tiles import WATER


def coupling(g, u, v, freq):
    """Staggered rotation. North tendency is the negative area adjoint."""
    # v lives on north faces. Both boundary velocities vanish.
    mid = .5*(v+np.roll(v, 1, -2))
    du = freq*.5*(mid+np.roll(mid, -1, -1))
    w = g.area*freq*u
    west = .5*(w+np.roll(w, 1, -1))
    dv = -.5*(west+np.roll(west, -1, -2))/g.area
    dv[:, -1] = 0.
    return du, dv


def rotate(g, a, b, dt):
    b = b.copy()
    b[:, -1] = 0.
    freq = g.f+a*np.tan(g.lat)/R
    # Implicit midpoint in face velocities with the metric frozen per step.
    u, v = a, b
    for _ in range(16):
        du, dv = coupling(g, .5*(a+u), .5*(b+v), freq)
        x, y = a+dt*du, b+dt*dv
        if max(abs(x-u).max(), abs(y-v).max()) < 2.e-12:
            return x, y
        u, v = x, y
    raise ArithmeticError("Rotation iteration did not converge")


def advance(p, dt):
    g = p.grid
    shape = (len(p.mass), g.n, 2*g.n)
    mass = p.mass[:, None, None]
    air = p.air[:, None, None]
    gas = p.gas.transpose(2, 1, 0).reshape(22, *shape)
    water = p.water.transpose(0, 2, 1).reshape(3, *shape)
    temp = p.t.T.reshape(shape)
    virtual = temp*(1+.61*gas[12]*WATER*p.dz[:, None, None]/mass-water.sum(0)/mass)
    thick = G*p.dz[:, None, None]*(virtual/p.ref[:, None, None]-1.)
    gx, gy = g.gradient(np.cumsum(thick, axis=0)-.5*thick)
    u, v = p.u, p.v
    drag = np.exp(-dt/(5*DAY))
    u, v = rotate(g, drag*u-dt*gx, drag*v-dt*gy, dt)
    # Remove barotropic divergence. Integrate the remaining divergence into
    # vertical air mass fluxes, with impermeable lower and upper boundaries.
    mean = lambda q: np.sum(q*mass, axis=0, keepdims=True)/mass.sum()
    a, b = mean(u), mean(v)
    x, y = g.project(a.copy(), b.copy())
    p.u, p.v = u+(x-a), v+(y-b)
    u, v = p.u, p.v
    div = g.divergence(u*g.east, v*g.north)
    w = -np.cumsum(div*mass, axis=0)
    if abs(w[-1]).max() > 1.e-10:
        raise ArithmeticError("Mass flux through lid")
    w[-1] = 0.
    out = (np.maximum(u, 0)+np.maximum(-np.roll(u, 1, -1), 0))*g.east
    out += np.maximum(v, 0)*g.north+np.maximum(-np.roll(v*g.north, 1, -2), 0)
    cfl = dt*np.max(out/g.area+(np.maximum(w, 0)+np.maximum(-np.roll(w, 1, 0), 0))/mass)
    if not cfl < .9:
        raise ArithmeticError(("Advection CFL", cfl))

    def advect(q):
        # Vertical is always axis -3, also for arrays with a leading species axis.
        def donor(flow, axis):
            return flow*np.where(flow > 0, q, np.roll(q, -1, axis))
        fx = donor(u*mass*g.east, -1)
        fy = donor(v*mass*g.north, -2)
        fz = donor(w, -3)
        return q+dt*(-g.divergence(fx, fy)-fz+np.roll(fz, 1, -3))/mass

    gas[:] = advect(gas/air)*air
    water[:] = advect(water/mass)*mass
    if p.scheme == "sensible":
        temp[:] = advect(temp)
    else:
        height = .5*(p.z[1:]+p.z[:-1])[:, None, None]
        # Transport dry static energy. Potential energy gained on ascent comes
        # from local sensible heat. The fixed reference masses close its budget.
        if getattr(p, "face_height", False):
            # Geopotential is known exactly on the mass-flux faces. Reconstruct
            # only temperature by upwinding. The lid and bottom have zero flux.
            work = -.5*G/CP*p.dz[:, None, None]*(w+np.roll(w, 1, 0))
            temp[:] = advect(temp)+dt*work/mass
        else:
            temp[:] = advect(temp+G*height/CP)-G*height/CP
        east, north = advect(u), advect(v)
        north[:, -1] = 0.
        p.u, p.v = east, north
    return cfl

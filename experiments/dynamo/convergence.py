"""Simultaneous 3-axis consistency tests on a smooth conservative circulation."""
import numpy as np
from experiments.horizons.sphere import Shell, R


def flux(q, flow, axis):
    forward = np.roll(q, -1, axis)-q
    back = q-np.roll(q, 1, axis)
    if axis != -1:
        head, tail = [slice(None)]*q.ndim, [slice(None)]*q.ndim
        head[axis], tail[axis] = 0, -1
        back[tuple(head)] = forward[tuple(tail)] = 0.
    # Monotonized central slope. Reconstruction is bounded by the adjacent cell values.
    slope = np.sign(forward)*np.minimum(.25*abs(forward+back), np.minimum(abs(back), abs(forward)))
    slope = np.where(np.sign(forward) == np.sign(back), slope, 0.)
    return flow*np.where(flow > 0, q+slope, np.roll(q-slope, -1, axis))


class Limited(Shell):
    def transport(self, q, u, v, w):
        x = flux(q, u*self.east, -1)
        y = flux(q, v*self.north, -2)
        z = flux(q, w, 0)
        return -self.divergence(x, y)-z+np.roll(z, 1, 0)


def transport(n):
    g = Shell(n)
    height = 100000.
    dz = height/n
    z = ((np.arange(n)+.5)/n)[:, None, None]
    a, b = g.lat, g.lon
    cp, sp, cz, sz = np.cos(a), np.sin(a), np.cos(np.pi*z), np.sin(np.pi*z)
    q = 2+cp*np.cos(b)*cz
    u0, v0 = 30., 10.
    u = u0*cp*(1+.25*sz)
    v = v0*cp*cz
    w = 2*v0*height/(np.pi*R)*sp*sz
    exact = (u*np.sin(b)*cz+v*sp*np.cos(b)*cz)/R + w*np.pi/height*cp*np.cos(b)*sz
    # Analytic face integrals. The meridional and vertical flux divergences cancel.
    north = v0*np.cos(a+g.d/2)*cz*np.sinc(.5/n)
    mean_sine = sp*np.cos(g.d/2)
    top = 2*v0*height/(np.pi*R)*mean_sine*np.sin(np.pi*(z+.5/n))
    top[-1] = 0.
    east = u0*cp*np.sinc(.5/n)*(1+.25*sz*np.sinc(.5/n))
    num = g.transport(q, east, north, top/dz)
    zero = g.transport(np.ones_like(q), east, north, top/dz)
    error = float(np.sqrt(g.mean((num-exact)**2).mean()/g.mean(exact**2).mean()))
    second = Limited.transport(g, q, east, north, top/dz)
    high = np.sqrt(g.mean((second-exact)**2).mean()/g.mean(exact**2).mean())
    return dict(n=n, relative_L2=error, limited_L2=high, limited_mass=float(abs(g.mean(second).mean())), max_constant_tendency=float(abs(zero).max()),
                mass_residual=float(abs(g.mean(num).mean())))


def report():
    rows = [transport(n) for n in (8, 12, 16, 24, 32, 48, 64)]
    for a, b in zip(rows, rows[1:]):
        b["order"] = float(np.log(a["relative_L2"]/b["relative_L2"])/np.log(b["n"]/a["n"]))
        b["limited_order"] = float(np.log(a["limited_L2"]/b["limited_L2"])/np.log(b["n"]/a["n"]))
    return rows

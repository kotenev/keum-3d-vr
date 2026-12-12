"""Isolate spatial quadrature of the cloud closure with smooth prescribed initial fields."""
from types import SimpleNamespace
import numpy as np
from experiments.continuum.weather import LV, LF, CP
from experiments.diurnal.run import Model
from experiments.persistent import save
from . import ROOT, cloud

LEVELS = (4, 8, 16, 32, 64, 128, 256)
LABELS = ["vapor", "liquid", "ice", "rain", "precipitation", "cloud_fraction"]


def initial(n, model):
    # Exact area means of y=sin(latitude) and h=(1-y^2)cos(2 longitude).
    edges = np.sin(np.linspace(-np.pi/2, np.pi/2, n+1))
    a, b = edges[:-1, None], edges[1:, None]
    lon = np.linspace(-np.pi, np.pi, 2*n+1)
    h = (1-(a*a+a*b+b*b)/3)*np.diff(np.sin(2*lon))/(2*np.diff(lon))
    weights = np.repeat(np.diff(edges)/(4*n), 2*n)
    y = np.broadcast_to((a+b)*.5, h.shape).reshape(-1, 1)
    h = h.reshape(-1, 1)
    k = np.count_nonzero(model.z[1:] <= 15000.)
    z, dz, mass = model.z[:k+1], model.dz[:k], model.mass[:k]
    sat = cloud.capacity(model.ref[:k], dz)[0]
    gas = np.zeros((len(weights), k, 13))
    gas[:, :, 12] = sat*(.98+.32*h+.08*y)/(cloud.WATER*dz)
    p = SimpleNamespace(z=z, dz=dz, mass=mass, t=model.ref[:k]+5*y+3*h,
                        gas=gas, water=np.zeros((3, len(weights), k)), width=.2,
                        number=175+115*h, cover=np.zeros((len(weights), k)),
                        store=np.zeros(len(weights)), ground=np.full(len(weights), 285.), heat=2.e7)
    return p, weights


def budget(p):
    vapor = p.gas[:, :, 12] @ p.dz*cloud.WATER
    mass = vapor+p.water.sum((0, 2))+p.store
    energy = p.heat*p.ground+CP*(p.t @ p.mass)+LV*vapor-LF*p.water[1].sum(1)
    return mass, energy


def calculate(n, model):
    # Integrate independent columns in latitude batches to bound memory.
    p, weights = initial(n, model)
    total = np.zeros(len(LABELS))
    worst = np.zeros(2)
    for i in range(0, len(weights), 2048):
        s = slice(i, i+2048)
        block = SimpleNamespace(**vars(p))
        for name in ("t", "gas", "number", "cover", "store", "ground"):
            setattr(block, name, getattr(p, name)[s])
        block.water = p.water[:, s]
        before = budget(block)
        for _ in range(8):
            cloud.phases(block, 450.)
        after = budget(block)
        residual = np.array([np.max(abs(x-y)) for x, y in zip(before, after)])
        worst = np.maximum(worst, residual)
        vals = np.vstack((block.gas[:, :, 12] @ block.dz*cloud.WATER, block.water.sum(-1),
                          block.store, 1-(1-block.cover).prod(1)))
        total += vals @ weights[s]
    if worst[0] > 1.e-10 or worst[1] > 1.e-4:
        raise ArithmeticError(worst)
    return dict(mean=total.tolist(), max_error=worst.tolist())


def evaluate():
    model = Model("inverse")
    return dict(labels=LABELS, grids={str(n): calculate(n, model) for n in LEVELS})


if __name__ == "__main__":
    save(ROOT/"column.json", evaluate())

"""Measure impact of fitting near-horizontal directions before selecting an angular grid."""
from types import SimpleNamespace
import numpy as np
from experiments.continuum import joint, linked
from . import light, column, ROOT, save


def nodes(order, kind):
    gauss = np.polynomial.legendre.leggauss
    if kind == "quadratic":
        x, w = gauss(order)
        s = (1+x)/2
        return 2*s*s-1, 2*w*s
    if kind == "split":
        cut = .08
        a, b = gauss(order//2)
        u, v = gauss(order-order//2)
        return np.r_[cut*(a+1)-1, cut+(1-cut)*u], np.r_[cut*b, (1-cut)*v]
    raise ValueError(kind)


def transport(kind):
    rule = SimpleNamespace(leggauss=lambda n: nodes(n, kind))
    proxy = SimpleNamespace(**dict(vars(np), polynomial=SimpleNamespace(legendre=rule)))
    return joint.bind(light.solve, np=proxy)


def spectrum(kind):
    class Spectrum(light.Spectrum):
        short = joint.bind(light.Spectrum.short, solve=transport(kind))
    return Spectrum


def probe():
    config, base, seed, *_ = joint.instant.initial(2)
    z = joint.split(np.unique(np.r_[base, np.arange(0., 8001., 400.)]), 3)
    t, air, x = column.atmosphere(z)
    dz = np.diff(z)
    liquid, ice = linked.paths(z)
    records = []
    for kind in ("quadratic", "split"):
        spec = spectrum(kind)(joint.split(seed, 3))
        for order in range(6, 13):
            rates, net, _ = spec.short(config, z, t, air, x, liquid, ice, np.sin(np.deg2rad(35)), {}, order, 5)
            gross = x["O3"]*sum(rates[k] for k in joint.instant.CHANNELS)
            rates_by_layer = np.histogram(z[:-1], bins=[0, 30000, 40000, 50000, 70000, 100000],
                                          weights=gross*dz)[0].tolist()
            records.append(dict(kind=kind, order=order, O3=rates_by_layer, sw_ground=net[0]))
            print(kind, order, rates_by_layer[2], net[0], flush=True)
    return records


if __name__ == "__main__":
    save(ROOT/"ordinates.json", probe())

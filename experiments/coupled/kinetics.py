"""Vectorized mass action with independent sparse blocks and checked BDF integration."""
import numpy as np
from scipy.integrate import solve_ivp
from scipy.sparse import bsr_matrix

from labs.concave.advanced import chemistry

MECH = chemistry._default()
NS = len(MECH.species)
INDICES = np.full((len(MECH.reactions), 3), NS, dtype=int)
for i, powers in enumerate(MECH.reactant_orders.T):
    reactants = np.repeat(np.arange(NS), powers.astype(int))
    INDICES[i, :len(reactants)] = reactants
A, B, C = INDICES.T


class Blocks:
    def __init__(self, t, j):
        if not np.isfinite(t).all() or min(t) <= 0 or any(
                np.shape(v) != t.shape or not np.isfinite(v).all() or v.min() < 0 for v in j.values()):
            raise ValueError("Invalid temperature or photolysis")
        d = {"temperature_clipping": []}
        self.layers = [chemistry._LayerRates(MECH, temp, j, i, "clip", d, {}, None)
                       for i, temp in enumerate(t)]
        self.base, self.high, self.fc, self.water = (
            np.stack([getattr(layer, name) for layer in self.layers])
            for name in ("base", "high", "fc", "water"))
        self.third = self.layers[0].third
        self.fall = self.layers[0].fall
        self.wet = self.layers[0].water_index
        self.logfc = np.log10(self.fc[:, self.fall])
        self.width = .75 - 1.27*self.logfc

    def rates(self, n):
        bath = n @ MECH.collider_matrix.T
        k = self.base.copy()
        k[:, self.third] *= bath[:, self.third]
        f = self.fall
        pr = self.base[:, f]*bath[:, f]/self.high[:, f]
        if pr.min() < 0:
            raise FloatingPointError("Negative bath")
        g = 1 + (np.log10(np.maximum(pr, 1.e-300))/self.width)**2
        k[:, f] = self.high[:, f]*(pr/(1+pr))*10**(self.logfc/g)
        k *= 1 + self.water*n[:, self.wet, None]
        extended = np.column_stack((n, np.ones(len(n))))
        return k*extended[:, A]*extended[:, B]*extended[:, C]

    def jacobian(self, n):
        blocks = np.stack([MECH.stoichiometry @ layer.evaluate(row, True)[1]
                           for layer, row in zip(self.layers, n, strict=True)])
        return bsr_matrix((blocks, np.arange(len(n)), np.arange(len(n)+1)),
                          shape=(n.size, n.size)).tocsc()


def advance(state, temperature, rates, seconds, rtol=2e-9, size=160):
    if set(state) != set(MECH.species) or seconds <= 0:
        raise ValueError("Invalid state or interval")
    start = np.column_stack([state[k] for k in MECH.species])
    if not np.isfinite(start).all() or start.min() < 0:
        raise ValueError("Invalid concentrations")
    final = np.empty_like(start)
    for i in range(0, len(start), size):
        ix = slice(i, i+size)
        initial = start[ix]
        model = Blocks(temperature[ix], {k: v[ix] for k, v in rates.items()})

        def rhs(time, y):
            return (model.rates(y.reshape(initial.shape)) @ MECH.stoichiometry.T).ravel()

        def jac(time, y):
            return model.jacobian(y.reshape(initial.shape))

        sol = solve_ivp(rhs, (0., seconds), initial.ravel(), method="BDF",
                        jac=jac, rtol=rtol, atol=1e-2)
        if not sol.success or sol.t[-1] != seconds or sol.y.min() < -.1 or not np.isfinite(sol.y).all():
            raise ArithmeticError((sol.message, sol.t[-1], sol.y.min()))
        final[ix] = np.maximum(0., sol.y[:, -1].reshape(initial.shape))
    before = start @ MECH.element_matrix.T
    after = final @ MECH.element_matrix.T
    if np.max(abs(after-before)/np.maximum(before, 1.)) > 1e-8:
        raise ArithmeticError("Element drift")
    return dict(zip(MECH.species, final.T))

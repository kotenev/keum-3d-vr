"""Adaptive integration of tabulated spectral products, independent of solver.

On each interval between native knots the two factors are linear, so their
product is quadratic and Simpson integration is exact for that representation.
No claim is made about unresolved structure between native measurements.
"""
from bisect import bisect_right
from math import isfinite, fsum

def integrate_product(x, a, y, b):
    """Integrate two piecewise linear nonnegative spectra over common support."""
    for grid, values in ((x,a),(y,b)):
        if len(grid)<2 or len(grid)!=len(values):
            raise ValueError("invalid shape")
        if not all(isfinite(v) for v in (*grid,*values)):
            raise ValueError("nonfinite input")
        if any(v<0 for v in values) or any(t<=s for s,t in zip(grid,grid[1:])):
            raise ValueError("invalid spectrum")
    lo,hi=max(x[0],y[0]),min(x[-1],y[-1])
    if hi<=lo:
        raise ValueError("no overlapping support")
    knots=sorted({lo,hi}|{v for v in (*x,*y) if lo<v<hi})
    def interp(g,v,t):
        i=min(len(g)-2,bisect_right(g,t)-1)
        return v[i]+(v[i+1]-v[i])*(t-g[i])/(g[i+1]-g[i])
    terms=[]
    for l,r in zip(knots,knots[1:]):
        al,ar=interp(x,a,l),interp(x,a,r)
        bl,br=interp(y,b,l),interp(y,b,r)
        terms.append((r-l)*(2*al*bl+al*br+ar*bl+2*ar*br)/6)
    return {"integral":fsum(terms),"intervals":len(terms),
            "support":[lo,hi],"representation":"piecewise_linear",
            "coupled_solver_validated":False}

"""Controlled radial ablations. The angular trajectory and reflector
rotation always come from the analytic theory. These are not new fitted
three-dimensional Keplerian orbits. Fit observations from 2006-2015 only.
"""
import math
from datetime import datetime, timezone

import numpy as np
from scipy.optimize import least_squares

from . import analytic

EPOCH = datetime(2010, 1, 1, tzinfo=timezone.utc)


def kepler_radius(days, axis, e, period_days, phase):
    """Eccentric anomaly, Kepler's equation, and a(1-e cos(E))."""
    if not (0 <= e < .2 and axis > 0 and period_days > 0):
        raise ValueError('Invalid lunar radius parameters')
    M = (np.asarray(days)*math.tau/period_days+phase) % math.tau
    E = M.copy()
    for _ in range(6):
        E -= (E-e*np.sin(E)-M)/(1-e*np.cos(E))
    if np.max(np.abs(E-e*np.sin(E)-M)) > 1e-12:
        raise ArithmeticError('Kepler iteration')
    return axis*(1-e*np.cos(E))


def compare(points, predictions):
    from datetime import timedelta
    # Change only the radial coordinate at the analytic bounce. Keep original
    # direction, rotational offsets and event times for this diagnostic.
    bounces = [p.utc+timedelta(seconds=a.out_s) for p,a in zip(points,predictions,strict=True)]
    days = np.array([(b-EPOCH).total_seconds()/86400 for b in bounces])
    center = np.array([analytic.moon(b).xyz_km for b in bounces])
    u = center/np.linalg.norm(center,axis=1)[:,None]
    offset = np.array([a.target_km for a in predictions])-center
    inter = [offset-np.array([getattr(a,k) for a in predictions]) for k in ('tx_km','rx_km')]
    terms = [((q*q).sum(axis=1), 2*(q*u).sum(axis=1)) for q in inter]
    all_rows = np.ones(len(points), bool)
    train = np.array([p.subset=='early' for p in points])
    if not train.any() or any(p.utc.year >= 2016 and t for p,t in zip(points,train)):
        raise ValueError('Temporal split')
    obs = np.array([p.km for p,t in zip(points,train) if t])
    def topocentric(r, mask):
        return sum(np.sqrt(r*r+b[mask]*r+a[mask]) for a,b in terms)*.5
    def loss(x):
        return topocentric(kepler_radius(days[train],*x),train)-obs
    const = least_squares(lambda x:topocentric(x[0],train)-obs,[384400.],bounds=(300000,450000))
    # Search anomalistic periods independently over 20-35 d. Refine the
    # strongest harmonic with all four Kepler parameters free in that basin.
    tt = days[train]
    y = obs-topocentric(384400.,train)
    best = None
    for f in np.linspace(1/35,1/20,1025):
        h = f*math.tau*tt
        U = np.column_stack((np.ones(len(tt)),np.cos(h),np.sin(h)))
        k = np.linalg.lstsq(U,y,rcond=None)[0]
        score = np.mean((y-U@k)**2)
        if best is None or score < best[0]:
            best = (score,1/f,k)
    _,P,(mean,a,b) = best
    phase = np.arctan2(b,-a)
    fit = least_squares(loss,[384400+mean,.055,P,phase],
                        bounds=([300000,0,20,-10],[450000,.18,35,10]),x_scale='jac',
                        ftol=1e-12, xtol=1e-12, gtol=1e-12)
    if not const.success or not fit.success:
        raise ArithmeticError('Radial least-squares fit did not converge')
    axis,e,period,phase = fit.x
    params = dict(n=int(train.sum()),constant_km=float(const.x[0]),axis_km=float(axis),
                  eccentricity=float(e),period_days=float(period),phase_rad=float(phase),
                  epoch_utc=EPOCH.isoformat())
    return (params,topocentric(const.x[0],all_rows),topocentric(kepler_radius(days,*fit.x),all_rows))

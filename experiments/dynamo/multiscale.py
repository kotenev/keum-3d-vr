"""Seasonal ocean model with a temperature-dependent ozone radiative response from 3D windows."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import numpy as np
from scipy.sparse import diags
from scipy.sparse.linalg import splu
from experiments.horizons import seasons
from experiments.horizons.climate import YEAR, A, B, EXCHANGE, CD, insolation
from experiments.horizons.audit import overlap
from experiments.coupled import tiles, replay_pairs
from experiments.continuum.joint import bind
from . import ROOT, save, read, sha, atmosphere
from .atmosphere import KINDS

MONTHS = (3, 6, 9, 12)


def response(data):
    rad = data["ozone_forcing"].sum(-1)
    loss = np.einsum("z,zij->ij", tiles.DZ, tiles.REF["O3"][:, None, None]-data["n_O3"][-1])
    return np.stack((rad, loss))


def window(kind, month, delta, folder=ROOT/"windows"):
    name = f"{kind}_4_{month}_{delta}_1_20"
    path = folder/(name+".npz")
    if sha(path.read_bytes()) != read(name+".json", folder)["sha256"]:
        raise ValueError(name)
    with np.load(path) as data:
        return response(data)


def table(n, steps, folder=ROOT/"windows"):
    """Longitude means approximate local-time averaging. Interpolate periodically in season."""
    rings = overlap(np.sin(np.linspace(-np.pi/2, np.pi/2, n+1)),
                    np.sin(np.linspace(-np.pi/2, np.pi/2, 5)))
    raw = np.array([[[window(k, m, d, folder).mean(-1) for k in KINDS]
                     for d in (0, 4)] for m in MONTHS])
    # Each latitude band carries net TOA flux and a diagnostic 60-second column loss.
    fine = np.einsum("nl,mdkfl->mdfnk", rings, raw)
    phase = (np.arange(steps)+.5)/steps*4-4*79.5/365.2422
    slot = np.floor(phase).astype(int)
    frac = (phase-slot)[:, None, None, None, None]
    cycle = (1-frac)*fine[slot % 4]+frac*fine[(slot+1) % 4]
    return np.repeat(cycle, 2*n, axis=3)


def simulate(n, steps, windows=ROOT/"windows", years=300):
    if n < 4 or steps % 12 or years < 100:
        raise ValueError("Invalid macro grid")
    lookup = table(n, steps, windows)
    frac = seasons.inputs(n)[0].ravel()
    area, lap = seasons.operator(n)
    weights = area/area.sum()
    heat = 1.5e7*frac+8.e7*(1-frac)
    dt, theta = YEAR/steps, .55
    k = EXCHANGE/(1+theta*dt*EXCHANGE/CD)
    exchange = k*(1-frac)
    solver = splu(lap+diags(area*(heat/(theta*dt)+B+exchange), format="csc"))
    x = np.sin((np.arange(n)+.5)*np.pi/n-np.pi/2)
    bare = .29+.08*(1.5*np.repeat(x, 2*n)**2-.5)
    light = np.stack([insolation(x, steps, kind) for kind in KINDS], axis=2)
    light = np.repeat(light, 2*n, axis=1)
    light *= 340.25/np.einsum("sik,i->sk", light, weights)[:, None, :]
    base, h, ocean, w = [a[:, None] for a in (bare, heat/(theta*dt), exchange, area)]
    t = np.full((len(area), 2), 14.)
    prev = deep = t
    cycle = np.empty_like(light)
    worst = 0.

    def year(forcing, active):
        nonlocal t, prev, deep, worst
        old, bottom = t, deep
        total = np.zeros_like(t)
        incoming = np.zeros((2, 2))
        edge = np.zeros(2)
        for i, sun in enumerate(light):
            estimate = t+theta*(t-prev)
            ice = .5-.5*np.tanh((estimate+10.)/3.)
            heating = sun*(1-base-(.60-base)*ice)-A+forcing
            if active:
                # Endpoint extension is explicit and monitored outside the training interval.
                change = estimate-reference[i]
                blend = np.clip(change/4, 0., 1.)
                delta = (lookup[i, 1]-lookup[i, 0])*blend
                heating += delta[0]
                incoming += np.einsum("i,fij->fj", weights, delta)
                edge += weights @ ((change < -1.e-6) | (change > 4.))
            mid = solver.solve(w*(heating+h*t+ocean*deep))
            cycle[i] = mid
            prev, t = t, t+(mid-t)/theta
            deep = deep+dt*k/CD*(mid-deep)
            total += heating-B*mid
        net = weights @ total/steps
        storage = weights @ (heat[:, None]*(t-old)+CD*(1-frac[:, None])*(deep-bottom))/YEAR
        residual = float(np.max(abs(storage-net)))
        if not (residual < 1.e-8 and np.max(abs(t)) < 100):
            raise ArithmeticError("Energy balance")
        worst = max(worst, residual)
        return net, incoming/steps, edge/steps

    for j in range(250):
        start, bottom, prior = t, deep, prev
        net, *_ = year(0., False)
        drift = max(np.max(abs(t-start)), np.max(abs(prev-prior)), np.max(abs(deep-bottom)))
        if drift < 1.e-8 and np.max(abs(net)) < 1.e-7:
            break
        deep = bottom+(deep-bottom)/(-np.expm1(steps*np.log1p(-dt*k/CD)))
    else:
        raise ArithmeticError("Periodic iteration")
    initial = t, prev, deep
    baseline = cycle.copy()
    reference = np.empty_like(baseline)
    # Reconstruct the actual extrapolated state for each reference step, including December.
    t, prev, deep = initial
    for i, mid in enumerate(baseline):
        reference[i] = t+theta*(t-prev)
        prev, t = t, t+(mid-t)/theta
    history = []
    for coupled in (False, True):
        t, prev, deep = initial
        series = []
        for i in range(years):
            net, flux, saturated = year(4. if i < 100 else 0., coupled)
            anomaly = cycle-baseline
            if i == 99 and coupled:
                peak = anomaly.reshape(steps, n, 2*n, 2).copy()
            series.append([weights @ anomaly.mean(0), net, *flux, saturated])
        history.append(series)
    return dict(n=n, steps=steps, years=years, worst_W_m2=worst, drift=drift,
                labels=["temperature_K", "net_W_m2", "ozone_W_m2", "loss_change_per_60s_m2", "edge_fraction"],
                kinds=KINDS), dict(history=np.array(history), peak=peak, reference=baseline)


def checkpoint(peak, n, kind):
    """Average March anomaly over the 4x8 atmospheric cells including periodic seam."""
    t = peak[len(peak)//6:len(peak)//4, :, :, KINDS.index(kind)].mean(0)
    y = overlap(np.sin(np.linspace(-np.pi/2, np.pi/2, 5)), np.sin(np.linspace(-np.pi/2, np.pi/2, n+1)))
    dx = np.linspace(-1.25, 358.75, 2*n+1)
    x = sum(overlap(np.linspace(-180., 180., 9), dx+shift) for shift in (-360., 0.))
    np.testing.assert_allclose(x.sum(1), 1.)
    return y @ t @ x.T


def run(folder, levels, steps, jobs, windows):
    folder.mkdir(exist_ok=True, parents=True)
    for n in levels:
        record, data = simulate(n, steps, windows)
        name = f"climate_{n}_{steps}"
        with (folder/(name+".npz")).open("xb") as f:
            np.savez_compressed(f, **data)
        h = data["history"]
        save(folder/(name+".json"), dict(record, at100=h[:, 99].tolist(), at300=h[:, -1].tolist()))
        print(name, h[:, 99, 0], h[1, 99, 2], flush=True)
        if n == 12 and steps == 48:
            with ProcessPoolExecutor(jobs, initializer=replay_pairs.initialize) as pool:
                for kind in KINDS:
                    warming = checkpoint(data["peak"], n, kind)
                    def surface(g, k, m):
                        return atmosphere.surface(g, k, m)+warming
                    bind(atmosphere.run, surface=surface)(folder/"return", pool, kind, 4, 3, 0, scaled=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    parser.add_argument("--windows", type=Path, default=ROOT/"windows")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--steps", type=int, default=48)
    parser.add_argument("--levels", type=int, nargs="+", default=[12, 24])
    args = parser.parse_args()
    run(args.folder, args.levels, args.steps, args.jobs, args.windows)

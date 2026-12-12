"""Small-gap inverse problem. Synthetic controls and explicit nuisance-phase sensitivity."""
from pathlib import Path
import argparse
import csv
import numpy as np
from scipy.optimize import least_squares
from . import ROOT, measure, save, wave


def spectrum(freq, shift, tilt):
    return np.array([wave.solve(frequency=f, offset=shift*1.e-6, tilt=tilt*1.e-6,
                                 conductivity=5.8e7)[:, 0].conjugate() for f in freq])


def model(freq):
    # Fit the complex log of S21 to avoid phase wrapping. S11 may cross zero.
    nodes = np.linspace(-10, 10, 5)
    raw = np.array([[spectrum(freq, x, y) for y in nodes] for x in nodes])
    base = raw[2, 2, :, 1].copy()
    raw[..., 1] = np.log(raw[..., 1]/base)
    v = np.vander(nodes/10, increasing=True)
    coef = np.einsum("ai,bj,ijfc->abfc", np.linalg.inv(v), np.linalg.inv(v), raw)
    def predict(x):
        powers = (np.array(x)[:, None]/10)**np.arange(5)
        z = np.einsum("a,b,abfc->fc", *powers, coef)
        z[:, 1] = base*np.exp(z[:, 1])
        return z
    return predict


def fit(predict, measured, phase_free=False):
    if not np.all(np.isfinite(measured)):
        raise ValueError("Nonfinite measurement")
    def residual(x):
        target = predict(x[:2])
        if phase_free:
            target[:, 1] *= np.exp(1j*x[2])
        d = (target-measured)/np.array([1.e-4, 1.e-3])
        return np.r_[d.real.ravel(), d.imag.ravel()]
    size = 3 if phase_free else 2
    limits = np.array([10., 10., .1][:size])
    solution = least_squares(residual, np.zeros(size), bounds=(-limits, limits), x_scale=limits)
    if not solution.success:
        raise ArithmeticError(solution.message)
    cov = np.linalg.pinv(solution.jac.T @ solution.jac)
    return dict(shift_um=solution.x[0], tilt_um=solution.x[1],
                phase_rad=solution.x[-1] if phase_free else 0.,
                rms_standardized=np.sqrt(np.mean(solution.fun**2)),
                linearized_sigma=np.sqrt(np.diag(cov)).tolist(),
                at_limit=bool(np.any(solution.active_mask)),
                condition=float(np.linalg.cond(solution.jac*limits)))


def synthetic(freq, predict):
    rng = np.random.default_rng(20261212)
    cases = []
    for a, b in ((-6.3, 5.2), (2.7, -7.4), (7.2, 3.8)):
        truth = spectrum(freq, a, b)
        discrepancy = np.max(abs(predict([a, b])-truth), axis=0)
        noise = (rng.normal(size=truth.shape)+1j*rng.normal(size=truth.shape))*[1.e-4, 1.e-3]
        for phase in (0., .02):
            target = truth.copy()
            target[:, 1] *= np.exp(1j*phase)
            cases.append(dict(shift_um=a, tilt_um=b, phase_rad=phase, surrogate_error=discrepancy.tolist(),
                              fixed=fit(predict, target+noise), free=fit(predict, target+noise, True)))
    return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"bench")
    parser.add_argument("--measured", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    reference = measure.targets(args.folder)
    freq = reference[:, 0]
    predict = model(freq)
    if args.measured:
        if not args.output:
            parser.error("--output is required for measurement comparisons")
        with args.measured.open() as f:
            reader = csv.reader(f)
            if next(reader) != measure.HEADER:
                raise ValueError("Header mismatch")
            table = np.array(list(reader), float)
        summary = measure.compare(reference, table)
        values = table[:, [1, 3]]+1j*table[:, [2, 4]]
        save(args.output, dict(comparison=summary, fixed=fit(predict, values), free=fit(predict, values, True)))
    else:
        save(args.folder/"synthetic.json", synthetic(freq, predict))

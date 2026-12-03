"""Conditional two-oscillator mathematics and prospective plant-study metrics.

This module does not validate any physical interpretation of the KEUM catalog.
The ODE uses K/N normalization with N=2, positive attractive coupling, constant
natural frequencies, and no noise or delay. Numerical integration illustrates
the theorem proved in mkdocs/research-dynamics-and-phyllotaxis.md; it is not its
proof. Plant functions analyze supplied measurements, never manufacture data.
"""

from dataclasses import dataclass
import math
import random
from collections.abc import Mapping, Sequence


GOLDEN_ANGLE_DEGREES = 360.0 / ((1.0 + math.sqrt(5.0)) / 2.0) ** 2
BOOTSTRAP_SEED = 20261203


def _finite(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite real number")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{name} must be a finite real number") from error
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite real number")
    return value


def _parameters(delta_omega, coupling):
    delta_omega = _finite(delta_omega, "delta_omega")
    coupling = _finite(coupling, "coupling")
    if coupling < 0:
        raise ValueError("this theorem covers attractive coupling K >= 0 only")
    return delta_omega, coupling


@dataclass(frozen=True)
class PhaseLock:
    regime: str
    stable_phase: float | None = None
    unstable_phase: float | None = None
    critical_phase: float | None = None
    stable_linear_rate: float | None = None


def phase_rates(theta1, theta2, omega1, omega2, coupling):
    """Return the N=2 mean-field rates; each directed pair has coefficient K/2."""
    t1 = _finite(theta1, "theta1")
    t2 = _finite(theta2, "theta2")
    w1 = _finite(omega1, "omega1")
    w2 = _finite(omega2, "omega2")
    _, coupling = _parameters(0, coupling)
    delta = _finite(t1 - t2, "theta1 - theta2")
    interaction = (coupling / 2.0) * math.sin(delta)
    return (_finite(w1 - interaction, "first rate"),
            _finite(w2 + interaction, "second rate"))


def phase_difference_rate(delta, delta_omega, coupling):
    """d(theta1-theta2)/dt = (omega1-omega2) - K*sin(theta1-theta2)."""
    delta = _finite(delta, "delta")
    delta_omega, coupling = _parameters(delta_omega, coupling)
    return _finite(delta_omega - coupling * math.sin(delta), "difference rate")


def classify_phase_lock(delta_omega, coupling):
    """Classify exact supplied floats, with no tolerance that hides a bifurcation.

Phases are representatives modulo 2*pi. The stable rate is a local linear
rate, not a global convergence bound. Equality is a one-sided semistable
equilibrium, not a Lyapunov-stable relative phase. K=0 needs its own case.
"""
    delta_omega, coupling = _parameters(delta_omega, coupling)
    if coupling == 0:
        return PhaseLock("neutral_continuum" if delta_omega == 0 else "drifting")
    if abs(delta_omega) > coupling:
        return PhaseLock("drifting")
    if abs(delta_omega) == coupling:
        return PhaseLock("critical_semistable", critical_phase=math.copysign(math.pi / 2, delta_omega))
    stable = math.asin(delta_omega / coupling)
    # This form avoids squaring large K, which could overflow.
    rate = -coupling * math.sqrt((1 - delta_omega / coupling) * (1 + delta_omega / coupling))
    return PhaseLock("locked", stable_phase=stable,
                     unstable_phase=(math.pi - stable) % math.tau,
                     stable_linear_rate=rate)


def evolve_difference(delta, delta_omega, coupling, duration, max_step=0.01):
    """Fixed-step RK4 illustration on the unwrapped real phase; no data fitting."""
    delta = _finite(delta, "delta")
    delta_omega, coupling = _parameters(delta_omega, coupling)
    duration = _finite(duration, "duration")
    max_step = _finite(max_step, "max_step")
    if duration < 0 or max_step <= 0:
        raise ValueError("duration must be nonnegative and max_step positive")
    if duration == 0:
        return delta
    if duration / max_step > 1_000_000:
        raise ValueError("requested illustration exceeds one million integration steps")
    count = max(1, math.ceil(duration / max_step))
    step = duration / count
    for _ in range(count):
        k1 = phase_difference_rate(delta, delta_omega, coupling)
        k2 = phase_difference_rate(delta + step * k1 / 2, delta_omega, coupling)
        k3 = phase_difference_rate(delta + step * k2 / 2, delta_omega, coupling)
        k4 = phase_difference_rate(delta + step * k3, delta_omega, coupling)
        delta = _finite(delta + step * (k1 + 2 * k2 + 2 * k3 + k4) / 6, "integrated phase")
    return delta


def scale_charge_assuming_calibration(label, *, coulombs_per_unit=None):
    """Apply a supplied positive scale, without inferring or verifying that scale.

No default turns a diagram number into SI charge. Choosing this parameter is
an additional dimensional assumption; only external measurement can calibrate it.
"""
    if coulombs_per_unit is None:
        raise ValueError("no physical charge calibration supplied")
    scale = _finite(coulombs_per_unit, "coulombs_per_unit")
    if scale <= 0:
        raise ValueError("the unit scale must be positive; the label carries the sign")
    return _finite(_finite(label, "label") * scale, "hypothetical charge in coulombs")


def circular_distance_degrees(angle, target):
    """Smallest unsigned angular distance, in [0, 180] degrees."""
    angle = _finite(angle, "angle")
    target = _finite(target, "target")
    return abs(math.remainder(_finite(angle - target, "angle difference"), 360.0))


def plant_golden_error(angles_degrees: Sequence[float], *, chirality: int):
    """Mean circular error for one plant and a previously fixed handedness.

Handedness must come from the separate baseline, not be selected afresh for
each angle: alternating +golden/-golden steps are not one persistent spiral.
"""
    if isinstance(chirality, bool) or chirality not in (-1, 1):
        raise ValueError("chirality must be -1 or +1 fixed before outcome measurement")
    angles = list(angles_degrees)
    if not angles:
        raise ValueError("a plant with no measured angles cannot count as zero error")
    return math.fsum(circular_distance_degrees(x, chirality * GOLDEN_ANGLE_DEGREES)
                     for x in angles) / len(angles)


def equal_plant_mean(errors: Mapping[str, float]):
    """Give every independent plant one vote, regardless of its organ count."""
    if not errors:
        raise ValueError("no plants supplied")
    values = [_finite(x, "plant error") for x in errors.values()]
    if any(x < 0 or x > 180 for x in values):
        raise ValueError("plant circular errors must be in [0, 180]")
    return math.fsum(values) / len(values)


def _quantile(sorted_values, fraction):
    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    weight = position - lower
    return (1 - weight) * sorted_values[lower] + weight * sorted_values[upper]


def sector_contrast(sector_intensities: Sequence[float]):
    """Prospective DR5 image metric, not a direct auxin-concentration estimate.

Exactly 24 predeclared angular sectors, with a fixed segmentation/calibration.
P10 and P90 use linear interpolation of order statistics. All-zero images are
unmeasurable, not perfect biological uniformity, and therefore raise an error.
"""
    values = sorted(_finite(x, "sector intensity") for x in sector_intensities)
    if len(values) != 24 or any(x < 0 for x in values):
        raise ValueError("24 nonnegative calibrated sector intensities are required")
    low, high = _quantile(values, 0.1), _quantile(values, 0.9)
    if high == 0:
        raise ValueError("insufficient signal for a normalized contrast")
    ratio = low / high
    return (1 - ratio) / (1 + ratio)


def bootstrap_mean_interval(unit_values: Mapping[str, float], *, resamples=10000,
                            confidence=0.95, seed=BOOTSTRAP_SEED, strata=None):
    """Independent-unit percentile bootstrap, optionally within fixed blocks.

    This computes an approximate interval, not guaranteed finite-sample coverage.
    The frozen protocol fixes arguments before data. It requires a complete cohort;
    this generic metric utility alone does not establish protocol compliance.

    A unit is one plant for the angle cohort or one randomized pair of plants
    for the paired treatment contrast. Organs/cells are not independent units.
    """
    ids = sorted(unit_values)
    values = [_finite(unit_values[key], "unit value") for key in ids]
    if len(values) < 2:
        raise ValueError("at least two independent units are required")
    if isinstance(resamples, bool) or not isinstance(resamples, int) or resamples < 2:
        raise ValueError("resamples must be an integer >= 2")
    confidence = _finite(confidence, "confidence")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between zero and one")
    if strata is not None and set(strata) != set(ids):
        raise ValueError("strata must specify exactly the supplied independent units")
    groups = {}
    for key in ids:
        stratum = strata[key] if strata is not None else "all"
        groups.setdefault(stratum, []).append(_finite(unit_values[key], "unit value"))
    generator = random.Random(seed)
    n = len(values)
    draws = sorted(math.fsum(value for group in groups.values()
                            for value in generator.choices(group, k=len(group))) / n
                   for _ in range(resamples))
    tail = (1 - confidence) / 2
    return {"mean": math.fsum(values) / n, "lower": _quantile(draws, tail),
            "upper": _quantile(draws, 1 - tail), "n_units": n,
            "resamples": resamples, "confidence": confidence, "seed": seed,
            "stratified": strata is not None, "n_strata": len(groups)}


def interval_decision(lower, upper, threshold, *, direction):
    """Classify a complete preregistered cohort's interval; equality is inconclusive.

These are statistical decisions within the proposed experiment, not proofs of
biology and not automatic updates of catalog verification flags.
"""
    lower, upper = _finite(lower, "lower"), _finite(upper, "upper")
    threshold = _finite(threshold, "threshold")
    if lower > upper or direction not in ("at_most", "at_least"):
        raise ValueError("invalid interval or target direction")
    if direction == "at_most":
        return "supported_in_scope" if upper < threshold else (
            "falsified_in_scope" if lower > threshold else "inconclusive")
    return "supported_in_scope" if lower > threshold else (
        "falsified_in_scope" if upper < threshold else "inconclusive")

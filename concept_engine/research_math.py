"""Exact checks for the bounded mathematical statements in the research note.

Proofs and source-reading scope live in research-mathematical-foundations.md.
Finite program checks are regression evidence, not proofs of universal claims.
This module reads or changes no catalog, claim or bibliography records.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
import json
import math


def _integer(value, name, minimum=0):
    if type(value) is not int:
        raise TypeError(name + " must be an integer, not a float or bool")
    if value < minimum:
        raise ValueError(name + " must be at least " + str(minimum))
    return value


def _rational(value):
    if type(value) not in (int, Fraction):
        raise TypeError("Exact coefficients must be integers or Fractions")
    return Fraction(value)


@dataclass(frozen=True)
class Quadratic5:
    """The exact real number rational + radical * sqrt(5), over Q."""

    rational: Fraction = Fraction(0)
    radical: Fraction = Fraction(0)

    def __post_init__(self):
        object.__setattr__(self, "rational", _rational(self.rational))
        object.__setattr__(self, "radical", _rational(self.radical))

    @staticmethod
    def _coerce(value):
        return value if isinstance(value, Quadratic5) else Quadratic5(_rational(value))

    def __add__(self, other):
        other = self._coerce(other)
        return Quadratic5(self.rational + other.rational, self.radical + other.radical)

    __radd__ = __add__

    def __neg__(self):
        return Quadratic5(-self.rational, -self.radical)

    def __sub__(self, other):
        return self + -self._coerce(other)

    def __rsub__(self, other):
        return self._coerce(other) + -self

    def __mul__(self, other):
        other = self._coerce(other)
        a, b, c, d = self.rational, self.radical, other.rational, other.radical
        return Quadratic5(a * c + 5 * b * d, a * d + b * c)

    __rmul__ = __mul__

    def __truediv__(self, other):
        other = self._coerce(other)
        norm = other.rational ** 2 - 5 * other.radical ** 2
        if norm == 0:
            raise ZeroDivisionError("Division by zero in Q(sqrt(5))")
        return self * Quadratic5(other.rational / norm, -other.radical / norm)

    def __rtruediv__(self, other):
        return self._coerce(other) / self

    def __pow__(self, exponent):
        exponent = _integer(exponent, "exponent")
        result, base = Quadratic5(1), self
        while exponent:
            if exponent & 1:
                result *= base
            base *= base
            exponent //= 2
        return result

    def sign(self):
        """Exact sign, using rational comparisons; no rounded square root."""
        a, b = self.rational, self.radical
        if not b:
            return (a > 0) - (a < 0)
        if not a or (a > 0) == (b > 0):
            return (b > 0) - (b < 0)
        difference = a * a - 5 * b * b
        return ((difference > 0) - (difference < 0)) * ((a > 0) - (a < 0))

    def decimal(self, precision=50):
        """Approximation for display only; exact comparisons use coefficients."""
        precision = _integer(precision, "precision", 2)
        with localcontext() as context:
            context.prec = precision
            a = Decimal(self.rational.numerator) / Decimal(self.rational.denominator)
            b = Decimal(self.radical.numerator) / Decimal(self.radical.denominator)
            return a + b * Decimal(5).sqrt()

    def as_dict(self):
        return {"rational": str(self.rational), "sqrt5_coefficient": str(self.radical)}


SQRT5 = Quadratic5(0, 1)
PHI = Quadratic5(Fraction(1, 2), Fraction(1, 2))
PSI = Quadratic5(Fraction(1, 2), Fraction(-1, 2))


def fibonacci(n):
    """F_0=0, F_1=1 and F_(n+2)=F_(n+1)+F_n, with integer arithmetic."""
    n = _integer(n, "n")
    previous, current = 0, 1
    for _ in range(n):
        previous, current = current, previous + current
    return previous


def binet_exact(n):
    """Evaluate the closed form independently in Q(sqrt(5)), without rounding."""
    n = _integer(n, "n")
    value = (PHI ** n - PSI ** n) / SQRT5
    if value.radical or value.rational.denominator != 1:
        raise ArithmeticError("Binet expression unexpectedly failed to be an integer")
    return value.rational.numerator


def fibonacci_ratio(n):
    """F_(n+1)/F_n for n >= 1; n=0 is undefined and rejected."""
    n = _integer(n, "n", 1)
    return Fraction(fibonacci(n + 1), fibonacci(n))


def ratio_error(n):
    """The exact nonzero difference F_(n+1)/F_n - phi."""
    return Quadratic5(fibonacci_ratio(n)) - PHI


def golden_angle_turns():
    """Minor angle as a fraction of a turn, assuming a golden division."""
    return Quadratic5(Fraction(3, 2), Fraction(-1, 2))


def golden_angle_degrees():
    return 360 * golden_angle_turns()


def golden_split_residual(major, minor):
    """Return (major+minor)*minor-major^2 for two positive ordered lengths.

    Zero is exactly Euclid's extreme-and-mean condition, not a tolerance test
    for noisy observations. An empirical measurement needs its own error model.
    """
    major, minor = Quadratic5._coerce(major), Quadratic5._coerce(minor)
    if minor.sign() <= 0 or (major - minor).sign() <= 0:
        raise ValueError("The lengths must satisfy major > minor > 0")
    return (major + minor) * minor - major ** 2


def binary64_binet_rounded(n):
    """Deliberately inexact counterexample; never use as the exact evaluator."""
    n = _integer(n, "n")
    root = math.sqrt(5)
    return round((((1 + root) / 2) ** n - ((1 - root) / 2) ** n) / root)


def finite_checks(max_n=200):
    """Report bounded checks and explicit limitations, without writing files."""
    max_n = _integer(max_n, "max_n", 1)
    binet_failures, error_failures = [], []
    for n in range(max_n + 1):
        if binet_exact(n) != fibonacci(n):
            binet_failures.append(n)
        if n and ratio_error(n) != (PSI ** n) / fibonacci(n):
            error_failures.append(n)
    angle = golden_angle_turns()
    checked = not binet_failures and not error_failures and angle * PHI ** 2 == Quadratic5(1)
    return {
        "schema": "keum.research.mathematical-checks.v1",
        "all_finite_checks_pass": checked,
        "finite_checks_are_universal_proof": False,
        "binet_checked_range": [0, max_n],
        "ratio_error_checked_range": [1, max_n],
        "binet_failures": binet_failures,
        "ratio_error_failures": error_failures,
        "golden_angle_turns_exact": angle.as_dict(),
        "golden_angle_degrees_approximate": str(golden_angle_degrees().decimal(40)),
        "counterexamples": {
            "binary64_binet_n80": {"exact": str(fibonacci(80)), "rounded_binary64": str(binary64_binet_rounded(80)),
                                   "equal": fibonacci(80) == binary64_binet_rounded(80)},
            "recurrence_without_initial_conditions": {"sequence": "u_n = psi^n", "ratio": PSI.as_dict(),
                                                       "ratio_equals_phi": PSI == PHI},
            "finite_ratio_n10": {"rational": str(fibonacci_ratio(10)), "exact_error": ratio_error(10).as_dict(),
                                 "equals_phi": ratio_error(10).sign() == 0},
        },
        "scope": "Exact algebraic identities with stated assumptions; no physical, biological or esoteric efficacy inference",
        "canonical_records_changed": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-n", type=int, default=200)
    args = parser.parse_args(argv)
    if args.max_n < 1:
        parser.error("--max-n must be positive")
    report = finite_checks(args.max_n)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["all_finite_checks_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

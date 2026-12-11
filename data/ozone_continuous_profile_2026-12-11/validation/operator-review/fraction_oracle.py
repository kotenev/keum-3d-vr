"""Reproduce the 250-case read-only operator review with an independent oracle.

The seed, grids, densities, midpoint/Fraction oracle, coefficients and tested
inequalities are the same as the original in-session analytical check.
"""
from bisect import bisect_right
from fractions import Fraction
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from research_tools import independent_ozone_continuous_profile as continuous
from research_tools import independent_ozone_refinement_audit as fixed


def oracle(profiles, coefficients):
    edges = sorted({x for profile in profiles for x in profile["edges"]})
    result, signed = Fraction(0), Fraction(0)
    for left, right in zip(edges, edges[1:]):
        midpoint = (left + right) / 2
        value = sum((Fraction.from_float(float(profile["values"][
            bisect_right(profile["edges"], midpoint) - 1])) * coefficient
            for profile, coefficient in zip(profiles, coefficients)), Fraction(0))
        contribution = value * (Fraction.from_float(float(right)) - Fraction.from_float(float(left)))
        result += abs(contribution)
        signed += contribution
    return float(result), float(signed)


def run():
    if not __debug__:
        raise RuntimeError("Run this review without Python's -O option")
    rng = random.Random(20261211)
    cases = 250
    for _ in range(cases):
        profiles = []
        for _ in range(4):
            boundaries = sorted([0., 16.] + [x / 8 for x in rng.sample(range(1, 128), rng.randint(2, 20))])
            profiles.append({"edges": boundaries,
                "values": [float(rng.randint(0, 10000)) * 2**20 for _ in boundaries[1:]]})
        for coefficients in ([1, -1], [1, -1, -1, 1]):
            subset = profiles[:len(coefficients)]
            expected, signed = oracle(subset, coefficients)
            actual = continuous.linear_combination_norm(subset, coefficients)
            assert actual["L1_m2"] == expected and actual["signed_integral_m2"] == signed
        common = [0., 2., 4., 8., 12., 16.]
        left = fixed.common_columns(profiles[0]["edges"], profiles[0]["values"], common)
        right = fixed.common_columns(profiles[1]["edges"], profiles[1]["values"], common)
        projected = sum(abs(a - b) for a, b in zip(left, right))
        union = continuous.linear_combination_norm(profiles[:2], [1, -1])
        assert float(projected) <= union["L1_m2"]
        nominal = continuous.linear_combination_norm(profiles[:2], [1, -1])["L1_m2"]
        controlled = continuous.linear_combination_norm(profiles[2:], [1, -1])["L1_m2"]
        perturbation = continuous.linear_combination_norm(profiles, [1, -1, -1, 1])["L1_m2"]
        assert abs(controlled - nominal) <= perturbation
    return {"deterministic_cases": cases,
        "union_L1_and_signed_integral_match_independent_Fraction_midpoint_oracle": True,
        "fixed_projection_norm_does_not_exceed_union_norm": True,
        "difference_of_differences_bounds_change_in_difference_norm": True,
        "files_written": False}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))

from decimal import Decimal
from fractions import Fraction
import unittest

from concept_engine.research_math import (PHI, PSI, SQRT5, Quadratic5, binet_exact,
    binary64_binet_rounded, fibonacci, fibonacci_ratio, finite_checks,
    golden_angle_degrees, golden_angle_turns, golden_split_residual, ratio_error)


class ResearchMathematicsTest(unittest.TestCase):
    def test_exact_roots_and_conjugation(self):
        self.assertEqual(PHI + PSI, Quadratic5(1))
        self.assertEqual(PHI * PSI, Quadratic5(-1))
        self.assertEqual(PHI - PSI, SQRT5)
        for root in (PHI, PSI):
            self.assertEqual(root ** 2, root + 1)
            self.assertEqual(root / root, Quadratic5(1))
            self.assertEqual(root ** 0, Quadratic5(1))

    def test_closed_form_independent_of_recurrence_and_binary64(self):
        for n in range(201):
            with self.subTest(n=n):
                self.assertEqual(binet_exact(n), fibonacci(n))
        self.assertEqual(binet_exact(1000), fibonacci(1000))
        self.assertEqual(binet_exact(100), 354224848179261915075)
        self.assertEqual(fibonacci(80), 23416728348467685)
        self.assertNotEqual(binary64_binet_rounded(80), fibonacci(80))

    def test_exact_ratio_error_sign_and_bound(self):
        for n in range(1, 101):
            error = ratio_error(n)
            self.assertEqual(error, PSI ** n / fibonacci(n))
            self.assertEqual(error.sign(), 1 if n % 2 == 0 else -1)
            absolute_error = error if error.sign() > 0 else -error
            bound = 1 / PHI ** n
            self.assertLessEqual((absolute_error - bound).sign(), 0)
        self.assertEqual(fibonacci_ratio(10), Fraction(89, 55))
        self.assertEqual((Quadratic5(1) - PHI).sign(), -1)
        self.assertEqual((Quadratic5(2) - PHI).sign(), 1)

    def test_recurrence_alone_does_not_force_fibonacci_or_phi(self):
        # A nonzero real solution of the same recurrence has the other root
        # as its exact ratio. It violates the Fibonacci initial conditions.
        for n in range(10):
            self.assertEqual(PSI ** (n + 2), PSI ** (n + 1) + PSI ** n)
            self.assertEqual(PSI ** (n + 1) / PSI ** n, PSI)
        self.assertNotEqual(PSI, PHI)
        self.assertNotEqual(PSI ** 0, Quadratic5(fibonacci(0)))
        # Positive integer seeds also do not identify the Fibonacci sequence.
        previous, current = 2, 1
        lucas = [previous, current]
        for _ in range(4):
            previous, current = current, previous + current
            lucas.append(current)
        self.assertEqual(lucas, [2, 1, 3, 4, 7, 11])
        self.assertNotEqual(lucas, [fibonacci(n) for n in range(6)])

    def test_golden_angle_is_the_minor_arc_from_the_assumed_ratio(self):
        minor = golden_angle_turns()
        major = 1 - minor
        self.assertEqual(minor, 1 / PHI ** 2)
        self.assertEqual(minor, 2 - PHI)
        self.assertEqual(major / minor, PHI)
        self.assertEqual(1 / major, PHI)
        self.assertEqual(minor.sign(), 1)
        self.assertEqual((minor - Fraction(1, 2)).sign(), -1)
        self.assertEqual(golden_angle_degrees(), Quadratic5(540, -180))
        approximation = golden_angle_degrees().decimal(40)
        self.assertLess(abs(approximation - Decimal("137.507764050037854646348739628370277621")), Decimal("1e-35"))
        self.assertNotEqual(golden_angle_degrees(), Quadratic5(Fraction(275, 2)))

    def test_golden_rotation_cannot_close_at_tested_nonzero_integers(self):
        # The universal statement is proved by irrationality in the note.
        # These checks ensure that the implementation never rounds it away.
        for n in (1, 2, 10, 100, 1000000):
            self.assertEqual((n * golden_angle_turns()).radical, Fraction(-n, 2))
            self.assertNotEqual((n * golden_angle_turns()).radical, 0)

    def test_generic_unequal_partition_need_not_be_golden(self):
        self.assertEqual(golden_split_residual(PHI, 1), Quadratic5(0))
        self.assertEqual(golden_split_residual(3, 2), Quadratic5(1))
        for major, minor in ((1, 1), (1, 2), (0, 0), (1, -1)):
            with self.subTest(major=major, minor=minor), self.assertRaises(ValueError):
                golden_split_residual(major, minor)

    def test_domains_and_zero_denominators_are_enforced(self):
        for function in (fibonacci, binet_exact, fibonacci_ratio, ratio_error, binary64_binet_rounded):
            for value in (True, 1.0, Fraction(1, 1), "1"):
                with self.subTest(function=function.__name__, value=value), self.assertRaises(TypeError):
                    function(value)
            with self.assertRaises(ValueError):
                function(-1)
        with self.assertRaises(ValueError):
            fibonacci_ratio(0)
        with self.assertRaises(ZeroDivisionError):
            PHI / Quadratic5(0)
        with self.assertRaises(TypeError):
            Quadratic5(0.1)
        with self.assertRaises(ValueError):
            PHI ** -1

    def test_report_separates_finite_checks_from_universal_proof(self):
        report = finite_checks(50)
        self.assertTrue(report["all_finite_checks_pass"])
        self.assertFalse(report["finite_checks_are_universal_proof"])
        self.assertFalse(report["canonical_records_changed"])
        self.assertFalse(report["counterexamples"]["binary64_binet_n80"]["equal"])
        self.assertFalse(report["counterexamples"]["finite_ratio_n10"]["equals_phi"])


if __name__ == "__main__":
    unittest.main()

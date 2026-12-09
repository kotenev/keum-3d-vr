import unittest
from research_tools.atmosphere_v22_quadrature import integrate_product

class QuadratureTests(unittest.TestCase):
    def test_quadratic_exact(self):
        self.assertAlmostEqual(integrate_product([0,1],[0,1],[0,1],[0,1])["integral"],1/3)
    def test_distinct_knots(self):
        r=integrate_product([0,.5,1],[0,1,0],[0,.25,1],[1,1,1])
        self.assertAlmostEqual(r["integral"],.5)
        self.assertEqual(r["intervals"],3)
    def test_overlap(self):
        r=integrate_product([0,2],[2,2],[1,3],[3,3])
        self.assertEqual(r["support"],[1,2])
        self.assertAlmostEqual(r["integral"],6)
        self.assertFalse(r["coupled_solver_validated"])
    def test_invalid(self):
        for args in [([0,0],[1,1],[0,1],[1,1]),([0,1],[-1,1],[0,1],[1,1]),([0,1],[1,1],[2,3],[1,1]),([0,1],[1,float("nan")],[0,1],[1,1])]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                integrate_product(*args)

class StrictQuadratureTests(unittest.TestCase):
    def test_explicit_interval_requires_full_support_and_integrates_exactly(self):
        args = ([0, 2], [1, 3], [0, 1, 2], [0, 2, 4])
        result = integrate_product(*args, interval=[.5, 1.5])
        # integral (1+x)*(2*x) dx = x^2 + 2*x^3/3.
        expected = 1.5**2 + 2*1.5**3/3 - .5**2 - 2*.5**3/3
        self.assertAlmostEqual(result['integral'], expected)
        self.assertTrue(result['requested_interval_complete'])
        with self.assertRaisesRegex(ValueError, 'complete requested interval'):
            integrate_product(*args, interval=[-1, 1])

    def test_boolean_nonreal_bad_interval_and_overflow_are_rejected(self):
        for args in (([0, 1], [True, 1], [0, 1], [1, 1]),
                     ([0, 1], [1, 1j], [0, 1], [1, 1]),
                     ([0, 1], [1e308, 1e308], [0, 1], [1e308, 1e308])):
            with self.subTest(args=args), self.assertRaises(ValueError):
                integrate_product(*args)
        for interval in ([0, 1, 2], [1, 1], [True, 1], 'bad'):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                integrate_product([0, 2], [1, 1], [0, 2], [1, 1], interval=interval)

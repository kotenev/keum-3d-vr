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

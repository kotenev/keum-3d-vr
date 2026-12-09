import unittest
import tempfile
from pathlib import Path
from research_tools.atmosphere_v22_validation import (
    convergence, metrics, clear_candidate, verify_sha256, energy_residual)

class ValidationTests(unittest.TestCase):
    def test_second_order(self):
        r=convergence([4,2,1],[116,104,101])
        self.assertAlmostEqual(r["order"],2)
        self.assertAlmostEqual(r["extrapolated"],100)
        self.assertTrue(r["accepted"] is False) # 1.25/101 > 1%
    def test_fine(self):
        self.assertTrue(convergence([4,2,1],[100.16,100.04,100.01])["accepted"])
    def test_oscillation(self):
        self.assertFalse(convergence([4,2,1],[3,1,2])["accepted"])
    def test_constant(self):
        self.assertFalse(convergence([4,2,1],[1,1,1])["accepted"])
    def test_bad_grid(self):
        with self.assertRaises(ValueError): convergence([5,2,1],[3,2,1])
    def test_metrics(self):
        m=metrics([(1,2),(3,2)])
        self.assertEqual((m["bias"],m["mae"],m["rmse"]),(0,1,1))
        self.assertFalse(m["observational_validation"])
    def test_empty(self):
        with self.assertRaises(ValueError): metrics([])
    def test_nan(self):
        with self.assertRaises(ValueError): metrics([(1,float("nan"))])
    def test_screen(self):
        kw=dict(min_ghi=100,max_diffuse=.2,max_closure=.05)
        self.assertTrue(clear_candidate(800,100,900,0,True,**kw))
        self.assertFalse(clear_candidate(26,463.7,486.6,21.4,True,**kw))
        self.assertFalse(clear_candidate(800,100,900,0,False,**kw))
        self.assertFalse(clear_candidate(800,100,500,0,True,**kw))
    def test_energy(self):
        self.assertAlmostEqual(energy_residual(100,20,30,50),0)
        self.assertAlmostEqual(energy_residual(100,20,30,40),.1)
    def test_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x"; p.write_bytes(b"abc")
            self.assertTrue(verify_sha256(p,"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"))
            self.assertFalse(verify_sha256(p,"0"*64))

if __name__=="__main__":
    unittest.main()

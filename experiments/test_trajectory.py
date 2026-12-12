"""Numerics, memory and checkpoint regression tests for the trajectory experiment."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from experiments.persistent import model, read
from experiments.persistent.run import Planet
from experiments.trajectory import ROOT, audit, optics, validation
from experiments.trajectory.run import Recorder, simulate

native = unittest.skipUnless(model.LIB.exists() and optics.LIB.exists(), "Run sh experiments/trajectory/build.sh")


class Trajectory(unittest.TestCase):
    def test_annual_records(self):
        summary, csv = audit.report()
        self.assertEqual(summary, read("summary.json", ROOT))
        self.assertEqual(csv, audit.CSV.read_text())
        self.assertEqual(len(csv.splitlines()), 1801)

    @native
    def test_python_oracle(self):
        p = validation.restore(ROOT/"m48", 2)
        self.assertLess(max(validation.check_transfer(p)), 1.e-9)
        split = validation.attribute_water(p)
        np.testing.assert_allclose(np.array(split["water"])+split["other"], split["full"], atol=1.e-12)

    @native
    def test_invalid_flux_inputs(self):
        c = validation.restore(ROOT/"m48", 2).chem
        v = np.ones((4, c.cells))
        for bad in (v[:, 1:], v*400., v*np.nan):
            with self.assertRaises(ValueError):
                optics.flux(c, bad, v*.3, v*.5, v*.5)

    @native
    def test_identical_and_dark(self):
        c = validation.restore(ROOT/"m48", 2).chem
        c.state[1::2] = c.state[::2]
        v = np.ones((4, c.cells))
        result = optics.flux(c, v*280, v*.29, v*.5, v*0.)
        np.testing.assert_array_equal(result[::2], result[1::2])
        np.testing.assert_array_equal(result[..., 0], 0.)
        c.state[1, :, :, 12] *= .5
        after = optics.flux(c, v*280, v*.29, v*.5, v*0.)
        self.assertGreater(abs(after[1]-result[1]).max(), .01)
        np.testing.assert_array_equal(result[[0, 2, 3]], after[[0, 2, 3]])

    @native
    def test_no_window_dependency(self):
        # The old response lookup must never be reached, including spin-up.
        with patch("experiments.dynamo.multiscale.table", side_effect=AssertionError("Window lookup")):
            p = Planet(4, 12, 20, 12, 2, rain=True, detailed=True)
            p.spinup()
            p.chem = Recorder(p, "mixture")
            p.year()
            p.year()
            p.chem.sample()
            self.assertEqual(len(set(p.chem.hashes)), 25)
            p.step += 2
            with self.assertRaises(ArithmeticError):
                p.chem.sample()

    @native
    def test_ozone_mode_matches_previous_solution(self):
        p = Planet(4, 24, 20, 12, 2, rain=True, detailed=True)
        p.spinup()
        p.chem = Recorder(p, "ozone")
        row = p.year()[0]
        from experiments.persistent import ROOT as previous
        with np.load(previous/"ir24/annual.npz") as data:
            np.testing.assert_allclose(row, data["history"][0], rtol=1.e-11, atol=1.e-11)

    @native
    def test_restart_and_oxygen_challenge(self):
        result = validation.challenge(ROOT/"m48", workers=2)
        self.assertLess(result["annual_change_DU"], 0.)
        self.assertLess(result["atom_drift"], 1.e-9)
        self.assertNotEqual(result["annual_change_K"], 0.)

    @native
    def test_reject_mode_and_grid_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for opts in (dict(mode="ozone"), dict(steps=24)):
                with self.assertRaises(ValueError):
                    simulate(Path(tmp)/"bad", restart=ROOT/"m48/100.npz", workers=1, **opts)
            self.assertFalse((Path(tmp)/"bad").exists())

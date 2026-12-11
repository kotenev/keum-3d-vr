"""Independent coordinate, averaging-measure and provenance controls for NOAA v2."""
import copy
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from numpy.polynomial.legendre import leggauss

from . import atmosphere_ozonesonde_coordinates as coordinates
from .test_atmosphere_ozonesonde import sounding


class CoordinateOperatorTests(unittest.TestCase):
    def test_primary_standard_reference_and_inverse(self):
        # ITU-R P.835-6 gives 84.852 geopotential km for 86 geometric km,
        # with the printed geopotential value rounded to three decimals.
        mapping = coordinates.HeightMapping(0., coordinates.MODES[1])
        self.assertAlmostEqual(mapping.reported(86_000), 84_852., delta=.05)
        self.assertAlmostEqual(mapping.geometric(84_852.), 86_000., delta=.05)
        for z in (0., 1_743., 10_000., 30_000., 80_000.):
            self.assertAlmostEqual(mapping.geometric(mapping.reported(z)), z, delta=3e-10)

    def test_native_launch_anchor_is_preserved_instead_of_shifted(self):
        anchored = coordinates.HeightMapping(1743.)
        absolute = coordinates.HeightMapping(1743., coordinates.MODES[1])
        self.assertAlmostEqual(anchored.geometric(1743.), 1743., delta=1e-10)
        self.assertGreater(absolute.geometric(1743.), 1743.4)
        self.assertGreater(anchored.geometric(30_000), 30_000)
        self.assertLess(anchored.geometric(30_000), absolute.geometric(30_000))

    def test_jacobian_matches_independent_derivative_and_monotonicity(self):
        mapping = coordinates.HeightMapping(1743.)
        for h in (2000., 10_000., 30_000.):
            derivative = (mapping.geometric(h + .1) - mapping.geometric(h - .1)) / .2
            self.assertAlmostEqual(derivative / mapping.jacobian(h), 1., delta=5e-11)
            self.assertGreater(mapping.jacobian(h), 1.)
            self.assertAlmostEqual(mapping.reported_width(mapping.geometric(h), mapping.geometric(h + 100)), 100., delta=1e-10)

    def test_constant_number_density_does_not_acquire_a_jacobian(self):
        mapping = coordinates.HeightMapping(1743.)
        result = coordinates.model_projection([0., 50_000.], [2e18], 20_000., 20_100., mapping)
        self.assertAlmostEqual(result["mean_in_reported_height_m3"] / 2e18, 1., delta=5e-14)
        width = mapping.geometric(20_100.) - mapping.geometric(20_000.)
        self.assertAlmostEqual(result["geometric_column_m2"] / (2e18 * width), 1., delta=5e-14)
        self.assertGreater(width, 100.)

    def test_model_means_match_independent_geometric_quadrature_with_measure(self):
        mapping = coordinates.HeightMapping(1743.)
        edges, values = [0., 2000., 2800., 4000., 50_000.], [1., 8., 2., 4.]
        lo_h, hi_h = 1900., 3300.
        result = coordinates.model_projection(edges, values, lo_h, hi_h, mapping)
        nodes, weights = leggauss(32)
        lo, hi = mapping.geometric(lo_h), mapping.geometric(hi_h)
        pieces, columns = [], []
        for a, b, density in zip(edges, edges[1:], values):
            left, right = max(a, lo), min(b, hi)
            if left < right:
                z = (left + right) / 2 + nodes * (right - left) / 2
                inverse_jacobian = (coordinates.R_STANDARD_M / (coordinates.R_STANDARD_M + z)) ** 2
                pieces.append(density * float(weights @ inverse_jacobian) * (right - left) / 2)
                columns.append(density * (right - left))
        self.assertAlmostEqual(result["mean_in_reported_height_m3"], math.fsum(pieces) / (hi_h - lo_h), delta=3e-14)
        self.assertAlmostEqual(result["geometric_column_m2"], math.fsum(columns), delta=3e-11)
        # Different measures are not silently replaced by the geometric mean.
        self.assertGreater(abs(result["mean_in_reported_height_m3"] - math.fsum(columns) / (hi - lo)), 1e-5)

    def test_geometric_observation_bounds_cover_nonconstant_positive_density(self):
        mapping = coordinates.HeightMapping(1000.)
        low, high, mean = 20_000., 20_100., 2e18
        nodes, weights = leggauss(48)
        h = (low + high) / 2 + nodes * (high - low) / 2
        n = mean * (1 + .8 * nodes)  # Known H-bin mean, varying sub-bin profile.
        jacobian = np.asarray([mapping.jacobian(float(v)) for v in h])
        actual = float(weights @ (n * jacobian)) * (high - low) / 2
        lower = mean * (high - low) * mapping.jacobian(low)
        upper = mean * (high - low) * mapping.jacobian(high)
        reconstructed = mean * (mapping.geometric(high) - mapping.geometric(low))
        self.assertLess(lower, actual)
        self.assertLess(actual, upper)
        self.assertLess(lower, reconstructed)
        self.assertLess(reconstructed, upper)
        self.assertGreater(abs(actual - reconstructed) / reconstructed, 1e-6)

    def test_identity_operator_reproduces_legacy_bin_averaging(self):
        profile = coordinates.pilot.parse_l100(sounding())
        edges, values = [0., 1150., 1250., 2000.], [.5e17, 1e17, 1.5e17]
        old = coordinates.pilot.compare_profile(profile, edges, values)
        new = coordinates.compare_profile(profile, edges, values, coordinates.MODES[2])
        self.assertEqual(new["used_bins"], old["used_bins"])
        self.assertEqual(new["geometric_partial_columns"]["model_exact_piecewise_constant_DU"], old["model_partial_column_DU"])
        self.assertAlmostEqual(new["profile_metrics_in_reported_height"]["normalized_L1_difference"], old["normalized_L1_profile_difference"])
        self.assertFalse(new["observational_validation"])

    def test_missing_bins_and_uncertainty_are_not_invented(self):
        profile = coordinates.pilot.parse_l100(sounding([(i, f"{i / 10:.3f}", 999.9 if i == 12 else 1., 1.) for i in range(10, 15)]))
        result = coordinates.compare_profile(profile, [0., 2000.], [1e17])
        self.assertEqual(result["used_bins"], 2)
        self.assertEqual(result["compared_reported_depth_m"], 200.)
        self.assertGreater(result["missing_geometric_depth_inside_extent_m"], 100.)
        self.assertFalse(result["geometric_partial_columns"]["bounds_include_measurement_uncertainty"])
        self.assertFalse(result["geodetic_datum_established"])
        self.assertFalse(result["total_column_comparison"])

    def test_invalid_mapping_and_extrapolation_fail_closed(self):
        for arguments in ((float("nan"),), (-1.,), (True,), (1000., "unknown"), (1000., coordinates.MODES[0], float("inf"))):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                coordinates.HeightMapping(*arguments)
        mapping = coordinates.HeightMapping(1000.)
        for low, high in ((1000., 2000.), (1100., 1100.), (-10., 100.), (90_000., 90_100.)):
            with self.subTest(bounds=(low, high)), self.assertRaises(ValueError):
                coordinates.model_projection([1050., 1300.], [1.], low, high, mapping)

    def test_native_coordinate_and_launch_identity_are_checked(self):
        profile = coordinates.pilot.parse_l100(sounding())
        header = "\n".join(["Date [GMT] = 01-04-2020", "Time [GMT] = 21:23:51",
            "Flight number = SYNTHETIC", "Altitude data source = Radiosonde Geopot Altitude",
            "Geo alt anchoring method = First Row Set to Launch Altitude", "Launch altitude (km) = 1.000",
            "Latitude = 0", "Longitude = 0"])
        with tempfile.TemporaryDirectory() as temporary, patch.object(coordinates, "PARENT", Path(temporary)):
            target = Path(temporary) / "native-header-audit/prefix.txt"
            target.parent.mkdir()
            for text, accepted in ((header, True), (header.replace("1.000", "1.010"), False),
                                   (header.replace("Radiosonde Geopot Altitude", "GPS"), False),
                                   (header.replace("SYNTHETIC", "WRONG-FLIGHT"), False)):
                raw = text.encode(); target.write_bytes(raw)
                item = {"prefix_filename": "prefix.txt", "bytes": len(raw), "sha256": coordinates.sha(raw)}
                if accepted:
                    self.assertEqual(coordinates.checked_metadata(profile, item)["launch_m"], 1000.)
                else:
                    with self.assertRaisesRegex(ValueError, "identity"):
                        coordinates.checked_metadata(profile, item)

    def test_existing_evidence_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)
            (target / "keep.txt").write_text("preserved")
            with self.assertRaisesRegex(ValueError, "empty directory"):
                coordinates.execute(target)
            self.assertEqual((target / "keep.txt").read_text(), "preserved")

    def test_incomplete_or_relabelled_evidence_cannot_verify(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)
            (target / "manifest.json").write_text(json.dumps({"files_sha256": {"../../outside": "fake"}}))
            with self.assertRaisesRegex(ValueError, "inventory"):
                coordinates.verify(target)


if __name__ == "__main__":
    unittest.main()

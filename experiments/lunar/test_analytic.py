"""Numerical, geometric and end-to-end validations, no remote access."""
import gzip
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
import unittest

from experiments.lunar.observations import apache, european
from experiments.lunar import analytic as alg


UTC = timezone.utc
NASA = Path(__file__).resolve().parents[2] / 'data/lunar/mooninfo_2020.txt.gz'


class AnalyticGeometry(unittest.TestCase):
    def test_reference_epoch(self):
        # Meeus 47.a, 1992-04-12 00:00:00 TT. His mean longitude includes
        # ~0.74 arcsec of light-time correction, unlike our geometric state.
        ref = datetime(1992, 4, 11, 23, 59, 1, 816000, tzinfo=UTC)
        lunar = alg.moon(ref)
        self.assertAlmostEqual(lunar.distance_km, 368409.7, delta=.06)
        self.assertAlmostEqual(lunar.lon_deg, 133.162655, delta=.00022)
        self.assertAlmostEqual(lunar.lat_deg, -3.229126, delta=.000002)
        self.assertAlmostEqual(math.hypot(*lunar.xyz_km), lunar.distance_km)
        self.assertEqual(alg.moon(ref.astimezone(timezone(timedelta(hours=3)))), lunar)

    def test_clock_and_input_domain(self):
        for year, offset in [(2005, 64.184), (2006, 65.184), (2009, 66.184),
                             (2013, 67.184), (2016, 68.184), (2017, 69.184)]:
            days, tt = alg._times(datetime(year, 1, 1, tzinfo=UTC))
            self.assertAlmostEqual((tt-days)*86400, offset, delta=.000001)
        for t in (datetime(2010, 1, 1), datetime(2027, 1, 1, tzinfo=UTC)):
            with self.assertRaises(ValueError):
                alg.moon(t)
        t = datetime(2019, 1, 21, 6, 39, 5, tzinfo=UTC)
        for key in (-1, 5, True, 2.0):
            with self.assertRaises(ValueError):
                alg.predict(t, key)
        with self.assertRaises(ValueError):
            alg.predict(t, 3, 'UNKNOWN')

    def test_event_closure_and_rotation(self):
        dt = datetime(2017, 7, 4, 6, 49, 5, tzinfo=UTC)
        p = alg.predict(dt, 2)
        self.assertAlmostEqual(math.dist(p.tx_km, p.target_km), p.out_s*alg.C)
        self.assertAlmostEqual(math.dist(p.rx_km, p.target_km), p.back_s*alg.C)
        self.assertGreater(math.dist(p.rx_km, p.tx_km), .5)
        self.assertAlmostEqual(math.hypot(*p.rx_km), math.hypot(*p.tx_km))
        bounce = alg.moon(dt+timedelta(seconds=p.out_s))
        self.assertAlmostEqual(math.dist(bounce.xyz_km, p.target_km),
                               math.hypot(*alg._PA_KM[2]), delta=2e-6)
        self.assertAlmostEqual(bounce.distance_km, p.geocentric_km, delta=2e-6)
        self.assertGreater(abs(p.out_s-p.back_s), 1e-8)
        self.assertAlmostEqual(alg.predict(dt, 2, 'APOL').range_km,
                               (p.out_s+p.back_s)*alg.C/2)
        self.assertGreater(abs(p.center_altitude_deg-p.altitude_deg), .02)
        self.assertTrue(0 < p.azimuth_deg < 360)

    def test_phase_conflict_resolved(self):
        t = datetime(2017, 7, 4, 6, 49, 5, tzinfo=UTC)
        u = t + timedelta(seconds=547*89400)
        self.assertEqual(u, datetime(2019, 1, 21, 6, 39, 5, tzinfo=UTC))
        predicted = alg.predict(t, 2).range_km-alg.predict(u, 2).range_km
        # Raw APOLLO, lines 3258, 3733. No measured times enter predict().
        observed = (2.6692030215164-2.3338505483141)*alg.C/2
        self.assertLess(abs(predicted-observed), 4)


class EmpiricalTests(unittest.TestCase):
    def test_apollo_and_edc(self):
        errors = {k: [] for k in ('early', 'late', 'edc', 'flagged')}
        targets = set()
        for row in [*apache(), *european()]:
            result = alg.predict(row.utc, row.target, row.station)
            targets.add(row.target)
            self.assertGreater(result.altitude_deg, 0)
            errors[row.subset].append(abs(result.range_km-row.km))
        self.assertEqual(targets, set(range(5)))
        self.assertEqual(len(errors['early']), 2766)
        self.assertEqual(len(errors['late']), 1530)
        self.assertAlmostEqual(mean(errors['late']), 2.094657, delta=1e-5)
        self.assertAlmostEqual(mean(errors['early']+errors['late']), 2.212267, delta=1e-5)
        self.assertTrue(errors['edc'])
        self.assertLess(mean(errors['edc']), 3)
        self.assertLess(max(errors['early']+errors['late']), 10)

    def test_nasa_svs_hourly_reception_geometry(self):
        # NASA SVS #4768 has J2000 RA in hours and angles in degrees.
        # Inspect the entire 2020 calendar year, excluding the 2021 boundary.
        with gzip.open(NASA, 'rt', encoding='ascii') as f:
            data = f.read().splitlines()[1:-1]
        self.assertEqual(len(data), 8784)
        dr, sky, libr_lon, libr_lat = [], [], [], []
        for i, line in enumerate(data):
            t = datetime(2020, 1, 1, tzinfo=UTC) + timedelta(hours=i)
            view = alg.apparent(t)
            v = line.split()
            dr.append(abs(view.distance_km-float(v[8])))
            dra = math.remainder(view.ra_deg-15*float(v[9]), 360)
            dec = float(v[10])
            sky.append(3600*math.hypot(dra*math.cos(math.radians(dec)), view.dec_deg-dec))
            libr_lon.append(3600*abs(view.earth_lon_deg-float(v[13])))
            libr_lat.append(3600*abs(view.earth_lat_deg-float(v[14])))
        self.assertAlmostEqual(mean(dr), 2.205501, delta=.00001)
        self.assertLess(max(dr), 9)
        self.assertLess(mean(sky), 3)
        self.assertLess(max(sky), 12)
        self.assertLess(mean(libr_lon), 5)
        self.assertLess(mean(libr_lat), 5)


if __name__ == '__main__':
    unittest.main()

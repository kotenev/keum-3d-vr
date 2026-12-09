"""Selection independence, archived-byte integrity and frozen-plan regressions."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import atmosphere_v22_observations as campaign


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT/'data/atmosphere_v22_2026-12-09/observations'


def rehash(value, key):
    value.pop(key, None)
    return campaign._with_hash(value, key)


def synthetic_raw(*, bad_winner_par=False):
    """Independent NOAA columns: geometry8,GHI9/10,DNI13/14,DHI15/16,PAR31/32."""
    lines = ['Bondville', '40.05 -88.37 213 m version 1']
    start = datetime(2020, 6, 23, 15, tzinfo=timezone.utc)
    for i in range(25):
        instant = start+timedelta(minutes=i)
        zenith = 30+abs(i-12)*.01
        ghi = 800*math.cos(math.radians(zenith))+60
        fields = [str(instant.year), '175', '6', '23', '15', str(i),
                  f'{15+i/60:.3f}', str(zenith)]+['0']*40
        fields[8], fields[12], fields[14] = str(ghi), '800', '60'
        fields[30], fields[31] = str(200+i), '1' if bad_winner_par and i == 12 else '0'
        lines.append(' '.join(fields))
    return ('\n'.join(lines)+'\n').encode()


def single_plan():
    value = campaign.default_plan()
    value['sources'] = value['sources'][:1]
    return rehash(value, 'plan_sha256')


def synthetic_acquisition(directory, *, raw=None):
    raw = raw if raw is not None else synthetic_raw()
    plan = single_plan()
    packed = gzip.compress(raw, mtime=0)
    source = plan['sources'][0]
    path = 'raw/'+source['filename']+'.gz'
    row = {**source, 'status': 'acquired', 'raw_bytes': len(raw),
           'raw_sha256': hashlib.sha256(raw).hexdigest(), 'path': path,
           'stored': campaign._write(directory/path, packed)}
    receipt = campaign._with_hash({'plan_sha256': plan['plan_sha256'], 'sources': [row]}, 'receipt_sha256')
    campaign._write(directory/'plan.json', plan)
    campaign._write(directory/'acquisition.json', receipt)
    return plan, receipt


class FrozenPlanTests(unittest.TestCase):
    def test_calendar_design_and_exact_sources(self):
        plan = campaign.validate_plan(campaign.default_plan())
        self.assertEqual(len(plan['sources']), 14)
        self.assertEqual(len({r['station_id'] for r in plan['sources']}), 2)
        self.assertEqual(len({r['date'] for r in plan['sources']}), 7)
        self.assertFalse(plan['observational_validation'])
        self.assertFalse(plan['selection']['PAR_used_for_eligibility_or_ranking'])

    def test_changed_url_dates_criteria_and_parameters_rejected_even_rehashed(self):
        for mutate in (
                lambda p: p['sources'][0].update(url='https://example.invalid/data'),
                lambda p: p['sources'][0].update(date='2020-06-24'),
                lambda p: p['sources'].append(p['sources'][0]),
                lambda p: p['selection'].update(maximum_diffuse_fraction=.99),
                lambda p: p['selection'].update(required_QC=False),
                lambda p: p['model_parameters'].update(solar_scale=.5),
                lambda p: p['model_parameters'].update(duration_s=False),
                lambda p: p['bootstrap'].update(resamples=100)):
            plan = campaign.default_plan()
            mutate(plan)
            rehash(plan, 'plan_sha256')
            with self.assertRaises(ValueError):
                campaign.validate_plan(plan)

    def test_plan_digest_and_existing_evidence_are_enforced(self):
        plan = campaign.default_plan()
        plan['source_design'] = 'edited'
        with self.assertRaises(ValueError):
            campaign.validate_plan(plan)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'evidence.json'
            campaign._write(path, {'original': 1})
            original = path.read_bytes()
            with self.assertRaises(ValueError):
                campaign._write(path, {'replacement': 2})
            self.assertEqual(original, path.read_bytes())


class SelectionTests(unittest.TestCase):
    def test_rank_is_independent_of_every_PAR_value(self):
        plan = single_plan()
        raw = synthetic_raw()
        before = campaign.select_daily(raw, plan['sources'][0], plan['selection'])
        lines = raw.decode().splitlines()
        for i in range(2, len(lines)):
            fields = lines[i].split()
            fields[30] = str(100000-i)
            lines[i] = ' '.join(fields)
        after = campaign.select_daily(('\n'.join(lines)+'\n').encode(), plan['sources'][0], plan['selection'])
        self.assertEqual(before['all_candidates'], after['all_candidates'])
        self.assertEqual(before['eligible_rank_order'], after['eligible_rank_order'])
        self.assertEqual(before['selected']['end_utc'], '2020-06-23T15:12:00Z')
        self.assertNotEqual(before['selected']['observed_PPFD_umol_m2_s'], after['selected']['observed_PPFD_umol_m2_s'])

    def test_winner_with_bad_PAR_is_not_replaced(self):
        plan = single_plan()
        report = campaign.select_daily(synthetic_raw(bad_winner_par=True), plan['sources'][0], plan['selection'])
        self.assertGreater(report['eligible'], 1)
        self.assertEqual(report['status'], 'selected_PAR_QC_failed')
        self.assertEqual(report['selected']['end_utc'], '2020-06-23T15:12:00Z')
        self.assertFalse(report['selected']['replacement_after_PAR_check'])

    def test_missing_minutes_and_QC_block_whole_windows(self):
        plan = single_plan()
        lines = synthetic_raw().decode().splitlines()
        del lines[14]
        report = campaign.select_daily(('\n'.join(lines)+'\n').encode(), plan['sources'][0], plan['selection'])
        self.assertLess(report['eligible'], 15)
        self.assertIn('window_not_11_exact_minutes', report['failures_not_exclusive'])
        for i in range(2, len(lines)):
            fields = lines[i].split()
            fields[9] = '2'
            lines[i] = ' '.join(fields)
        failed = campaign.select_daily(('\n'.join(lines)+'\n').encode(), plan['sources'][0], plan['selection'])
        self.assertEqual(failed['status'], 'no_eligible_case')

    def test_station_day_and_nonfinite_fields_are_rejected(self):
        plan = single_plan()
        for bad in (synthetic_raw().replace(b'Bondville', b'Goodwin Creek'),
                    synthetic_raw().replace(b'2020 175 6 23', b'2020 175 6 24'),
                    synthetic_raw().replace(b' 800 ', b' nan ')):
            with self.assertRaises(ValueError):
                campaign.select_daily(bad, plan['sources'][0], plan['selection'])


class IntegrityTests(unittest.TestCase):
    def test_selector_replays_without_network_or_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            plan, receipt = synthetic_acquisition(folder)
            with patch.object(campaign, 'urlopen', side_effect=AssertionError('no network during replay')):
                self.assertEqual(receipt, campaign.acquire(plan, folder))
                first = campaign.select(plan, folder)
                self.assertEqual(first, campaign.select(plan, folder))
            self.assertEqual(first['counts'], {'selected': 1})
            self.assertEqual(first['new_physical_solver_runs'], 0)
            self.assertFalse(first['observational_validation'])

    def test_rehashed_source_inventory_cannot_substitute_station(self):
        plan = single_plan()
        receipt = campaign._with_hash({'plan_sha256': plan['plan_sha256'],
                     'sources': [{**plan['sources'][0], 'status': 'acquisition_failed'}]}, 'receipt_sha256')
        receipt['sources'][0]['station_id'] = 'gwn'
        rehash(receipt, 'receipt_sha256')
        with self.assertRaises(ValueError):
            campaign.validate_acquisition(plan, receipt)

    def test_gzip_and_decoded_source_hashes_are_both_checked(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            plan, receipt = synthetic_acquisition(folder)
            row = receipt['sources'][0]
            self.assertEqual(campaign.read_source(folder, row), synthetic_raw())
            altered = deepcopy(row)
            altered['raw_sha256'] = '0'*64
            with self.assertRaises(ValueError):
                campaign.read_source(folder, altered)
            altered = deepcopy(row)
            altered['path'] = '../elsewhere.gz'
            with self.assertRaises(ValueError):
                campaign.read_source(folder, altered)
            (folder/row['path']).write_bytes(b'changed source')
            with self.assertRaises(ValueError):
                campaign.read_source(folder, row)

    def test_failed_acquisitions_are_not_silently_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            plan = single_plan()
            receipt = campaign._with_hash({'plan_sha256': plan['plan_sha256'],
                'sources': [{**plan['sources'][0], 'status': 'acquisition_failed', 'error': {'type': 'TimeoutError'}}]}, 'receipt_sha256')
            campaign._write(folder/'acquisition.json', receipt)
            report = campaign.select(plan, folder)
            self.assertEqual(report['counts'], {'acquisition_failed': 1})
            self.assertEqual(len(report['days']), 1)

    def test_model_tasks_derive_only_registered_conditions(self):
        plan = single_plan()
        daily = campaign.select_daily(synthetic_raw(), plan['sources'][0], plan['selection'])
        selection = {'days': [{**plan['sources'][0], **daily, 'raw_sha256': 'a'*64}]}
        tasks = campaign.model_tasks(plan, selection)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]['parameters']['solar_elevation_deg'], 60)
        self.assertEqual(tasks[0]['parameters']['surface_altitude_m'], 213)
        self.assertEqual(tasks[0]['parameters']['solar_scale'], 1)
        self.assertEqual(tasks[0]['parameters']['cloud_liquid_water_g_m3'], 0)

    def test_independent_replay_rejects_rehashed_forged_rank(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            plan, receipt = synthetic_acquisition(folder)
            report = campaign.select(plan, folder)
            verified = campaign.verify_selection(plan, folder)
            self.assertTrue(verified['all_available_sources_verified'])
            report['days'][0]['eligible_rank_order'].reverse()
            rehash(report, 'selection_sha256')
            (folder/'selection.json').write_bytes(campaign._encoded(report))
            with self.assertRaises(ValueError):
                campaign.verify_selection(plan, folder)



class RetainedRealPilotTests(unittest.TestCase):
    def test_actual_acquisition_and_selection_replay_exactly(self):
        plan = campaign.read_json(BUNDLE/'plan.json')
        expected = campaign.read_json(BUNDLE/'selection.json')
        report = campaign.select(plan, BUNDLE)
        self.assertEqual(report, expected)
        self.assertEqual(report['counts'], {'no_eligible_case': 10, 'selected': 4})
        self.assertEqual(report['all_candidates_evaluated'], 4286)
        self.assertEqual(report['all_eligible_windows'], 418)
        self.assertFalse(report['PAR_used_for_selection'])
        self.assertFalse(report['observational_validation'])
        verified = campaign.verify_selection(plan, BUNDLE)
        self.assertTrue(verified['all_available_sources_verified'])


if __name__ == '__main__':
    unittest.main()

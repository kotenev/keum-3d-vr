"""Read-only field-level replay of saved SURFRAD pilot and minute-mean evidence.

This path never launches a solver, downloads data, or rewrites original run
metadata. It retains the recorded execution runtime when auditing on another
Python version. All estimates are re-derived from verified saved physical fields.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import atmosphere_v22_observations as pilot
from . import atmosphere_v22_interval_average as intervals
from .atmosphere_surfrad import parse_surfrad, compare_par, par_ppfd
from .atmosphere_v22_validation import block_bootstrap, matched_metrics


def verify(directory):
    directory = Path(directory)
    required = ('plan.json', 'selection.json', 'acquisition.json', 'model-plan.json',
                'model-summary.json', 'independent-selection-replay.json',
                'time-average/plan.json', 'time-average/summary.json')
    if any(not (directory/name).is_file() for name in required):
        raise ValueError('complete existing evidence package required for read-only verification')
    plan = pilot.validate_plan(pilot.read_json(directory/'plan.json'))
    selection = pilot.select(plan, directory)
    independent = pilot.verify_selection(plan, directory)
    models = pilot.read_json(directory/'model-plan.json')
    pilot._verify(models, 'model_plan_sha256')
    if models['plan_sha256'] != plan['plan_sha256'] or models['selection_sha256'] != selection['selection_sha256']:
        raise ValueError('midpoint model plan differs from observation selection')
    if models['tasks'] != pilot.model_tasks(plan, selection):
        raise ValueError('midpoint parameters differ from frozen selected inputs')
    acquisition = pilot.validate_acquisition(plan, pilot.read_json(directory/'acquisition.json'))
    sources = {row['filename']: row for row in acquisition['sources']}
    midpoint_results, records, cases = {}, [], []
    for task in models['tasks']:
        record = pilot.read_json(directory/'records'/(task['id']+'.json'))
        pilot._verify(record, 'record_sha256')
        if record['task'] != task or record['model_plan_sha256'] != models['model_plan_sha256'] or record['status'] != 'completed':
            raise ValueError('midpoint receipt differs from model task')
        result = intervals._read_result(directory/'results'/(task['id']+'.json.gz'), record['result_raw_sha256'],
                record['result_gzip_sha256'], task['parameters'], models['source_binding'])
        raw = pilot.read_source(directory, sources[task['filename']])
        daily = parse_surfrad(raw, source_uri=task['url'], expected_sha256=task['raw_sha256'])
        comparison = compare_par(daily, result, record['comparison_plan'])
        if comparison != record['comparison']:
            raise ValueError('midpoint comparison does not close against saved fields')
        sample, nodes, trajectory = intervals._trajectory(daily, task)
        cases.append({'id': task['id'], 'task': task, 'time': sample['time'], 'nodes': nodes,
                      'trajectory_inputs': trajectory, 'observed_PPFD': sample['values']['par']*4.6,
                      'midpoint_receipt_sha256': record['record_sha256'], 'midpoint_result_raw_sha256': record['result_raw_sha256']})
        records.append(record)
        midpoint_results[task['id']] = result
    saved = pilot.read_json(directory/'model-summary.json')
    pilot._verify(saved, 'summary_sha256')
    pairs = [(r['comparison']['comparison']['observed'], r['comparison']['comparison']['model']) for r in records]
    blocks = [r['task']['end_utc'][:10] for r in records]
    settings = plan['bootstrap']
    statistics = block_bootstrap(pairs, blocks, resamples=settings['resamples'], confidence=settings['confidence'], seed=settings['seed'])
    statistics['comparison_kind'] = 'descriptive_midpoint_proxies; not matched time-mean/sensor-response validation'
    expected_midpoint = dict(saved, planned_tasks=len(models['tasks']), completed_tasks=len(records), failed_tasks=0,
                             task_receipt_hashes=[r['record_sha256'] for r in records], statistics=statistics)
    if saved != expected_midpoint or saved['observational_validation'] or saved['scientific_gate_passed'] is not None:
        raise ValueError('midpoint aggregate does not close against saved records')

    folder = directory/'time-average'
    time_plan = pilot.read_json(folder/'plan.json')
    pilot._verify(time_plan, 'plan_sha256')
    if (time_plan['pilot_plan_sha256'] != plan['plan_sha256'] or time_plan['midpoint_model_plan_sha256'] != models['model_plan_sha256']
            or time_plan['midpoint_summary_sha256'] != saved['summary_sha256'] or time_plan['cases'] != cases
            or time_plan['source_binding'] != models['source_binding']
            or time_plan['fractions'] != list(intervals.FRACTIONS)
            or time_plan['relative_time_quadrature_tolerance'] != intervals.TIME_RELATIVE_TOLERANCE
            or time_plan['rule'] != intervals.TIME_RULE or time_plan['source_trajectory'] != intervals.TRAJECTORY):
        raise ValueError('time-average plan differs from registered inputs/method')
    reports, matched = [], []
    for case in cases:
        values, provenance = [], []
        for node in case['nodes']:
            if node['reuse_midpoint']:
                result = midpoint_results[case['id']]
                record = next(r for r in records if r['task']['id'] == case['id'])
                provenance.append({'index': node['index'], 'utc': node['utc'], 'kind': 'reused_verified_midpoint',
                                   'raw_sha256': record['result_raw_sha256'], 'receipt_sha256': record['record_sha256']})
            else:
                name = case['id']+'-node'+str(node['index'])
                receipt = pilot.read_json(folder/'records'/(name+'.json'))
                pilot._verify(receipt, 'receipt_sha256')
                if receipt['plan_sha256'] != time_plan['plan_sha256'] or receipt['case_id'] != case['id'] or receipt['node'] != node:
                    raise ValueError('time-node receipt differs from registered task')
                if intervals._time(receipt['started_at_utc']) < intervals._time(time_plan['created_at_utc']):
                    raise ValueError('time node was executed before local registration timestamp')
                result = intervals._read_result(folder/'results'/(name+'.json.gz'), receipt['raw_sha256'], receipt['gzip_sha256'],
                                                node['parameters'], models['source_binding'])
                provenance.append({'index': node['index'], 'utc': node['utc'], 'kind': 'new_registered_time_node',
                                   'raw_sha256': receipt['raw_sha256'], 'receipt_sha256': receipt['receipt_sha256']})
            values.append(par_ppfd(result['grid']['wavelengths_nm'], result['radiation']['down_flux_W_m2_nm'][0]))
        mean = intervals.simpson_average([n['utc'] for n in case['nodes']], values, case['time']['start_utc'], case['time']['end_utc'])
        observed, predicted = case['observed_PPFD'], mean['mean']
        row = {'case_id': case['id'], 'observation_time': case['time'], 'observed_PPFD_umol_m2_s': observed,
               'node_PPFD_umol_m2_s': values, 'time_average': mean, 'model_minus_observed': predicted-observed,
               'relative_to_observed_percent': 100*(predicted-observed)/observed if observed else None,
               'nodes': provenance, 'actual_sensor_response_matched': False,
               'observational_validation': False, 'scientific_gate_passed': None}
        reports.append(row)
        common = {'station': case['task']['id'].split('-')[0], 'start_utc': case['time']['start_utc'],
                  'end_utc': case['time']['end_utc'], 'sampling': 'interval_average',
                  'quantity': 'photosynthetic_photon_flux_density', 'units': 'umol m-2 s-1', 'band_nm': [400, 700],
                  'response_id': 'nominal_PAR_photon_box; actual_sensor_response_unavailable'}
        matched.append({'observed': {**common, 'value': observed, 'source_sha256': case['task']['raw_sha256']},
                        'model': {**common, 'value': predicted, 'source_sha256': pilot.canonical_sha256(row)}})
    final = pilot.read_json(folder/'summary.json')
    pilot._verify(final, 'summary_sha256')
    if final['plan_sha256'] != time_plan['plan_sha256'] or final['cases'] != reports:
        raise ValueError('time averages do not close against saved physical fields')
    statistic = matched_metrics(matched, resamples=settings['resamples'], seed=settings['seed'])
    if final['matched_nominal_metrics'] != statistic or final['observational_validation'] or final['scientific_gate_passed'] is not None:
        raise ValueError('time-average statistics/scope differ from reconstructed comparisons')
    if (final['completed_cases'] != len(reports) or final['new_model_nodes_in_completed_campaign'] != 4*len(reports)
            or final['verified_midpoints_reused'] != len(reports)
            or final['all_time_quadrature_checks_passed'] != all(row['time_average']['conditional_time_quadrature_check_passed'] for row in reports)):
        raise ValueError('time-average execution counts/gates differ from saved evidence')
    return pilot._with_hash({'schema': 'keum.surfrad-v22-evidence-verification.v1',
        'pilot_plan_sha256': plan['plan_sha256'], 'midpoint_summary_sha256': saved['summary_sha256'],
        'time_average_summary_sha256': final['summary_sha256'],
        'independent_selection_replay_sha256': independent['verification_sha256'],
        'verified_midpoint_results': len(records), 'verified_additional_time_node_results': 4*len(reports),
        'verified_time_averages': len(reports), 'new_model_solves': 0, 'network_requests': 0,
        'recorded_execution_python': saved['python'], 'physical_fields_and_statistics_recomputed': True,
        'observational_validation': False}, 'verification_sha256')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    report = verify(args.directory)
    if args.output is not None:
        pilot._write(args.output, report)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

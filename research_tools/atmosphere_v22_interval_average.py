"""Registered five-node model means over the exact NOAA measurement minute.

The solar-angle trajectory is linearly interpolated from recorded neighbouring
midpoint angles. Atmospheric state remains prescribed and quasi-steady; this is
not a weather reconstruction. A 3-vs-5-node check quantifies only time quadrature
sensitivity on that declared trajectory, not its accuracy or sensor uncertainty.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import gzip
import json
import math
from pathlib import Path
import time

from . import atmosphere_v22_observations as pilot
from .atmosphere_surfrad import parse_surfrad, select_sample, par_ppfd
from .atmosphere_v22_validation import matched_metrics, _number

FRACTIONS = (0., .25, .5, .75, 1.)
TIME_RELATIVE_TOLERANCE = 1e-4
TIME_RULE = "composite Simpson weights [1,4,2,4,1]/12; compare [1,4,1]/6 at endpoints/midpoint"
TRAJECTORY = "piecewise-linear solar elevation through previous/current/next observed midpoint angles"


def _time(value):
    if not isinstance(value, str):
        raise ValueError("explicit UTC string required")
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.utcoffset() != timedelta(0):
        raise ValueError("explicit UTC required")
    return result


def simpson_average(times, values, start_utc, end_utc):
    """Average five equispaced nodes; enforce full support without extrapolation."""
    if not isinstance(times, (list, tuple)) or not isinstance(values, (list, tuple)) or len(times) != 5 or len(values) != 5:
        raise ValueError("exactly five time nodes and values required")
    start, end = _time(start_utc), _time(end_utc)
    width = (end-start).total_seconds()
    if not width > 0:
        raise ValueError("positive averaging interval required")
    actual = [_time(t) for t in times]
    expected = [start+timedelta(seconds=width*f) for f in FRACTIONS]
    if actual != expected:
        raise ValueError("time nodes must cover the exact interval at 0,1/4,1/2,3/4,1")
    y = [_number(v, "model PPFD") for v in values]
    if min(y) < 0:
        raise ValueError("nonnegative modeled photon flux required")
    # Average rather than integral: weights sum to one on the declared minute.
    fine = math.fsum(w*v/12 for w, v in zip((1, 4, 2, 4, 1), y))
    coarse = math.fsum((y[0]/6, 4*y[2]/6, y[4]/6))
    scale = max(abs(fine), abs(coarse))
    relative = abs(fine-coarse)/scale if scale else 0.
    return {"mean": fine, "three_node_mean": coarse, "relative_time_quadrature_change": relative,
            "time_quadrature_tolerance": TIME_RELATIVE_TOLERANCE,
            "conditional_time_quadrature_check_passed": relative <= TIME_RELATIVE_TOLERANCE,
            "time_trajectory_accuracy_established": False, "rigorous_error_bound": False}


def _analysis_binding():
    files = dict(pilot.analysis_binding()["files_sha256"])
    relative = Path(__file__).resolve().relative_to(pilot.ROOT).as_posix()
    files[relative] = pilot._sha(Path(__file__).read_bytes())
    return {"files_sha256": files, "sha256": pilot.canonical_sha256(files)}


def _trajectory(daily, task):
    sample = select_sample(daily, task['end_utc'])
    midpoint = _time(sample['time']['midpoint_utc'])
    adjacent = [select_sample(daily, pilot._iso(_time(task['end_utc'])+timedelta(seconds=d))) for d in (-60, 0, 60)]
    measured = [90-row['solar_zenith_deg_at_midpoint'] for row in adjacent]
    start, end = _time(sample['time']['start_utc']), _time(sample['time']['end_utc'])
    if (end-start).total_seconds() != 60:
        raise ValueError("extension is registered for one-minute data")
    nodes = []
    for index, fraction in enumerate(FRACTIONS):
        instant = start+(end-start)*fraction
        offset = (instant-midpoint).total_seconds()
        left = 0 if offset < 0 else 1
        low = (-60., 0.)[left]
        elevation = measured[left]+(measured[left+1]-measured[left])*(offset-low)/60
        params = dict(task['parameters'], solar_elevation_deg=elevation)
        nodes.append({"index": index, "utc": pilot._iso(instant), "parameters": params,
                      "reuse_midpoint": index == 2})
    if nodes[2]['parameters'] != task['parameters']:
        raise ValueError("trajectory midpoint changed registered snapshot parameters")
    return sample, nodes, {"midpoint_angles_deg": measured,
                           "midpoint_times_utc": [row['time']['midpoint_utc'] for row in adjacent],
                           "source_line_sha256": [row['source_line_sha256'] for row in adjacent]}


def _input_cases(directory):
    parent = pilot.read_json(directory/'plan.json')
    pilot.validate_plan(parent)
    model_plan = pilot.read_json(directory/'model-plan.json')
    pilot._verify(model_plan, 'model_plan_sha256')
    for task in model_plan['tasks']:
        receipt_path = directory/'records'/(task['id']+'.json')
        if not receipt_path.exists() or pilot.read_json(receipt_path).get('status') != 'completed':
            raise ValueError('midpoint task must already be complete; no implicit new calculation')
    summary = pilot.run_models(parent, directory)  # Verified resume only.
    if summary['completed_tasks'] != len(model_plan['tasks']) or summary['failed_tasks']:
        raise ValueError("all registered midpoint tasks must be complete before extension")
    acquisition = pilot.validate_acquisition(parent, pilot.read_json(directory/'acquisition.json'))
    sources = {row['filename']: row for row in acquisition['sources']}
    cases = []
    for task in model_plan['tasks']:
        receipt = pilot.read_json(directory/'records'/(task['id']+'.json'))
        pilot._verify(receipt, 'record_sha256')
        raw = pilot.read_source(directory, sources[task['filename']])
        daily = parse_surfrad(raw, source_uri=task['url'], expected_sha256=task['raw_sha256'])
        sample, nodes, trajectory = _trajectory(daily, task)
        cases.append({"id": task['id'], "task": task, "time": sample['time'], "nodes": nodes,
                      "trajectory_inputs": trajectory, "observed_PPFD": sample['values']['par']*4.6,
                      "midpoint_receipt_sha256": receipt['record_sha256'],
                      "midpoint_result_raw_sha256": receipt['result_raw_sha256']})
    return parent, model_plan, summary, cases


def freeze(directory):
    """Fix time rule, threshold, interpolation and all inputs before new solves."""
    directory = Path(directory)
    parent, models, summary, cases = _input_cases(directory)
    plan = pilot._with_hash({"schema": "keum.surfrad-time-average-plan.v1", "created_at_utc": pilot._now(),
        "registration_kind": "local_extension_after_midpoint_results_before_any_extra_time_node_calculation",
        "pilot_plan_sha256": parent['plan_sha256'], "midpoint_model_plan_sha256": models['model_plan_sha256'],
        "midpoint_summary_sha256": summary['summary_sha256'], "source_binding": models['source_binding'],
        "analysis_binding": _analysis_binding(), "fractions": list(FRACTIONS),
        "rule": TIME_RULE,
        "relative_time_quadrature_tolerance": TIME_RELATIVE_TOLERANCE,
        "source_trajectory": TRAJECTORY,
        "atmospheric_evolution": "quasi-steady snapshots with identical prescribed atmosphere; only angle changes",
        "reuse_midpoint": True, "new_model_solves_planned": 4*len(cases), "cases": cases,
        "scientific_acceptance_threshold": None, "observational_validation": False,
        "limitations": ["Observed midpoint zenith angles are interpolated, not recomputed from an independent ephemeris.",
                        "The numerical mean models only declared solar geometry evolution and a fixed prescribed atmospheric state.",
                        "Real sensor spectral response and sample calibration uncertainty remain unavailable.",
                        "The pilot has four selected days at one station; it does not establish general model validity."]}, 'plan_sha256')
    pilot._write(directory/'time-average/plan.json', plan)
    return plan


def _validate_plan(directory, plan):
    from labs.concave.advanced.coupled import source_binding
    pilot._verify(plan, 'plan_sha256')
    if plan.get('schema') != 'keum.surfrad-time-average-plan.v1':
        raise ValueError('unsupported time-average plan')
    if plan.get('fractions') != list(FRACTIONS) or plan.get('relative_time_quadrature_tolerance') != TIME_RELATIVE_TOLERANCE:
        raise ValueError('changed time quadrature contract')
    if plan.get('rule') != TIME_RULE or plan.get('source_trajectory') != TRAJECTORY:
        raise ValueError('changed time integration or trajectory declaration')
    if source_binding() != plan['source_binding'] or _analysis_binding() != plan['analysis_binding']:
        raise ValueError('solver or analysis source changed after time-average registration')
    parent, models, summary, cases = _input_cases(directory)
    if (parent['plan_sha256'] != plan['pilot_plan_sha256'] or models['model_plan_sha256'] != plan['midpoint_model_plan_sha256']
            or summary['summary_sha256'] != plan['midpoint_summary_sha256'] or cases != plan['cases']):
        raise ValueError('time-average tasks differ from registered source/midpoint observations')
    return parent


def _read_result(path, expected_raw_sha, expected_gzip_sha, parameters, binding):
    from labs.concave.advanced.artifacts import validate_experiment
    packed = path.read_bytes()
    if pilot._sha(packed) != expected_gzip_sha:
        raise ValueError('result storage hash mismatch')
    raw = gzip.decompress(packed)
    if pilot._sha(raw) != expected_raw_sha:
        raise ValueError('result raw hash mismatch')
    result = json.loads(raw)
    validate_experiment(result, expected_binding=binding, expected_parameters=parameters)
    return result


def run(directory):
    from labs.concave.advanced import artifacts
    from labs.concave.advanced.coupled import run_experiment, source_binding
    directory = Path(directory)
    folder = directory/'time-average'
    plan = pilot.read_json(folder/'plan.json')
    parent = _validate_plan(directory, plan)
    reports, matched, new_runs = [], [], 0
    for case in plan['cases']:
        node_results, provenance = [], []
        for node in case['nodes']:
            if node['reuse_midpoint']:
                receipt = pilot.read_json(directory/'records'/(case['id']+'.json'))
                pilot._verify(receipt, 'record_sha256')
                if receipt['record_sha256'] != case['midpoint_receipt_sha256']:
                    raise ValueError('registered midpoint receipt changed')
                result = _read_result(directory/receipt['result_path'], receipt['result_raw_sha256'],
                                      receipt['result_gzip_sha256'], node['parameters'], plan['source_binding'])
                provenance.append({'index': node['index'], 'utc': node['utc'], 'kind': 'reused_verified_midpoint',
                                   'raw_sha256': receipt['result_raw_sha256'], 'receipt_sha256': receipt['record_sha256']})
            else:
                name = case['id']+'-node'+str(node['index'])
                receipt_path, result_path = folder/'records'/(name+'.json'), folder/'results'/(name+'.json.gz')
                if receipt_path.exists():
                    receipt = pilot.read_json(receipt_path)
                    pilot._verify(receipt, 'receipt_sha256')
                    if receipt['plan_sha256'] != plan['plan_sha256'] or receipt['node'] != node or receipt['case_id'] != case['id']:
                        raise ValueError('node resume receipt differs from registered task')
                    result = _read_result(result_path, receipt['raw_sha256'], receipt['gzip_sha256'], node['parameters'], plan['source_binding'])
                else:
                    if source_binding() != plan['source_binding'] or _analysis_binding() != plan['analysis_binding']:
                        raise ValueError('source changed between time-node solves')
                    started_at, started = pilot._now(), time.monotonic()
                    result = run_experiment(node['parameters'])
                    new_runs += 1
                    artifacts.validate_experiment(result, expected_binding=plan['source_binding'], expected_parameters=node['parameters'])
                    if source_binding() != plan['source_binding'] or not result['diagnostics']['source_unchanged_during_run']:
                        raise ValueError('solver source changed during time-node solve')
                    raw = pilot._encoded(result)
                    packed = gzip.compress(raw, compresslevel=9, mtime=0)
                    pilot._write(result_path, packed)
                    receipt = pilot._with_hash({'plan_sha256': plan['plan_sha256'], 'case_id': case['id'], 'node': node,
                        'started_at_utc': started_at, 'completed_at_utc': pilot._now(), 'elapsed_s': time.monotonic()-started,
                        'status': 'completed', 'raw_bytes': len(raw), 'raw_sha256': pilot._sha(raw), 'gzip_sha256': pilot._sha(packed)}, 'receipt_sha256')
                    pilot._write(receipt_path, receipt)
                    print(json.dumps({'case': case['id'], 'node': node['index'], 'status': 'completed', 'elapsed_s': receipt['elapsed_s']}), flush=True)
                provenance.append({'index': node['index'], 'utc': node['utc'], 'kind': 'new_registered_time_node',
                                   'raw_sha256': receipt['raw_sha256'], 'receipt_sha256': receipt['receipt_sha256']})
            field = result['radiation']['down_flux_W_m2_nm'][0]
            node_results.append(par_ppfd(result['grid']['wavelengths_nm'], field))
        mean = simpson_average([n['utc'] for n in case['nodes']], node_results, case['time']['start_utc'], case['time']['end_utc'])
        observed, predicted = case['observed_PPFD'], mean['mean']
        current = {'case_id': case['id'], 'observation_time': case['time'], 'observed_PPFD_umol_m2_s': observed,
                   'node_PPFD_umol_m2_s': node_results, 'time_average': mean, 'model_minus_observed': predicted-observed,
                   'relative_to_observed_percent': 100*(predicted-observed)/observed if observed else None,
                   'nodes': provenance, 'actual_sensor_response_matched': False,
                   'observational_validation': False, 'scientific_gate_passed': None}
        reports.append(current)
        common = {'station': case['task']['id'].split('-')[0], 'start_utc': case['time']['start_utc'],
                  'end_utc': case['time']['end_utc'], 'sampling': 'interval_average',
                  'quantity': 'photosynthetic_photon_flux_density', 'units': 'umol m-2 s-1', 'band_nm': [400, 700],
                  'response_id': 'nominal_PAR_photon_box; actual_sensor_response_unavailable'}
        matched.append({'observed': {**common, 'value': observed, 'source_sha256': case['task']['raw_sha256']},
                        'model': {**common, 'value': predicted, 'source_sha256': pilot.canonical_sha256(current)}})
    summary = pilot._with_hash({'schema': 'keum.surfrad-time-average-summary.v1', 'plan_sha256': plan['plan_sha256'],
        'completed_cases': len(reports), 'new_model_nodes_in_completed_campaign': 4*len(reports), 'verified_midpoints_reused': len(reports),
        'cases': reports, 'matched_nominal_metrics': matched_metrics(matched, resamples=parent['bootstrap']['resamples'], seed=parent['bootstrap']['seed']),
        'all_time_quadrature_checks_passed': all(r['time_average']['conditional_time_quadrature_check_passed'] for r in reports),
        'actual_sensor_response_matched': False, 'atmospheric_inputs_independently_measured': False,
        'observational_validation': False, 'scientific_gate_passed': None,
        'historical_snapshots_modified': False, 'fitting_performed': False}, 'summary_sha256')
    pilot._write(folder/'summary.json', summary)
    print(json.dumps({'completed_cases': len(reports), 'new_model_solves_this_invocation': new_runs,
                      'summary_sha256': summary['summary_sha256']}), flush=True)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run'))
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args(argv)
    result = freeze(args.directory) if args.action == 'plan' else run(args.directory)
    print(json.dumps({key: value for key, value in result.items() if key.endswith('sha256') and isinstance(value, str)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

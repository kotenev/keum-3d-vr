"""Frozen, resumable coupled source/transport refinement experiments for 2.2.

Plans are written before any solver starts. Every task retains complete results
and validates its exact parameters, source binding and gzip/plaintext hashes.
Adaptive-source tolerances are not spatial grid sizes: no Richardson order is
inferred from them. Empirical sensitivity thresholds never certify observations.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import time

from labs.concave.advanced import artifacts, coupled, photodata
from labs.concave.advanced.settings import Experiment
from .atmosphere_spectral_diagnostics import _raw_metrics, strict_json, symmetric_change
from .atmosphere_v22_quadrature import integrate_product

SCHEMA = 'keum.atmosphere-v22-spectral-campaign.v1'
SOURCE_TASKS = ('source_08', 'source_04', 'source_02', 'source_01')
TRANSPORT_TASKS = ('transport_10', 'source_01', 'transport_2p5', 'transport_1p25')
METRICS = ('surface_direct_W_m2', 'surface_diffuse_W_m2', 'O3_column_m2',
           'O1D_column_m2', 'red_6300_R')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return digest(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode())


def encoded(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+'\n').encode()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(encoded(value))


def create_plan(directory):
    config = Experiment.from_dict(dict(case='clear', solar_elevation_deg=35,
        duration_s=20, coupling_step_s=20, vertical_refinement=1, n_streams=2,
        uv_step_nm=20, visible_step_nm=25, upper_boundary_screen='none')).to_dict()
    tasks = {'legacy_20': config, 'legacy_10': {**config, 'uv_step_nm': 10}}
    adaptive = {**config, 'uv_step_nm': 5, 'spectral_grid_policy': 'source_adaptive'}
    for key, tolerance in zip(SOURCE_TASKS, (.08, .04, .02, .01)):
        tasks[key] = {**adaptive, 'source_relative_tolerance': tolerance}
    for key, step in (('transport_10', 10), ('transport_2p5', 2.5), ('transport_1p25', 1.25)):
        tasks[key] = {**adaptive, 'source_relative_tolerance': .01, 'uv_step_nm': step}
    tasks = {key: Experiment.from_dict(value).to_dict() for key, value in tasks.items()}
    plan = {'schema': SCHEMA, 'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'source_binding': coupled.source_binding(), 'tasks': tasks,
        'task_parameter_sha256': {key: canonical(value) for key, value in tasks.items()},
        'source_task_order': list(SOURCE_TASKS), 'transport_task_order': list(TRANSPORT_TASKS),
        'policy': {'adjacent_metric_relative_tolerance': .01,
                   'comparison_rule': 'abs(fine-coarse)/max(abs(fine),abs(coarse)); zero if both zero',
                   'source_acceptance': 'Both final adjacent source-tolerance comparisons must meet tolerance for all five declared metrics',
                   'transport_acceptance': 'Both final adjacent transport-grid comparisons must meet tolerance for all five declared metrics',
                   'asymptotic_convergence_claim_permitted': False,
                   'observational_validation': False},
        'scope': 'New 20-second clear-atmosphere initial-value experiments at the archived short-case physical parameters; optical/vertical/angular errors remain independent',
        'runner_sha256': digest(Path(__file__).read_bytes()),
        'historical_results_replaced': False}
    plan['plan_sha256'] = canonical(plan)
    write_new(directory/'plan.json', plan)
    return plan


def read_plan(directory):
    plan = strict_json((directory/'plan.json').read_bytes())
    if plan.get('schema') != SCHEMA or plan.get('plan_sha256') != canonical({k: v for k, v in plan.items() if k != 'plan_sha256'}):
        raise ValueError('Frozen plan digest or schema is invalid')
    if plan['runner_sha256'] != digest(Path(__file__).read_bytes()):
        raise ValueError('Campaign runner changed after the plan was frozen')
    if set(plan['tasks']) != set(plan['task_parameter_sha256']):
        raise ValueError('Plan task inventory differs')
    for key, params in plan['tasks'].items():
        if plan['task_parameter_sha256'][key] != canonical(params):
            raise ValueError('Plan parameter hash differs: ' + key)
        Experiment.from_dict(params)
    return plan


def load_task(directory, plan, key):
    receipt_path = directory/'receipts'/f'{key}.json'
    receipt = strict_json(receipt_path.read_bytes())
    payload = (directory/'results'/f'{key}.json.gz').read_bytes()
    raw = gzip.decompress(payload)
    if (receipt.get('task') != key or receipt.get('status') != 'completed'
            or receipt.get('plan_sha256') != plan['plan_sha256']
            or receipt.get('compressed_sha256') != digest(payload)
            or receipt.get('result_sha256') != digest(raw)
            or receipt.get('compressed_bytes') != len(payload)
            or receipt.get('result_bytes') != len(raw)):
        raise ValueError('Completed task receipt does not match preserved bytes: ' + key)
    result = strict_json(raw)
    artifacts.validate_experiment(result, expected_binding=plan['source_binding'],
                                  expected_parameters=plan['tasks'][key])
    if result['parameters'] != plan['tasks'][key]:
        raise ValueError('Exact requested parameters differ: ' + key)
    metric = _raw_metrics(result)
    if receipt['metrics'] != metric:
        raise ValueError('Receipt does not match independently integrated fields: ' + key)
    return result, receipt


def run_task(directory_string, key):
    directory = Path(directory_string)
    plan = read_plan(directory)
    if coupled.source_binding() != plan['source_binding']:
        raise ValueError('Current implementation differs from frozen source binding')
    receipt_path, result_path = directory/'receipts'/f'{key}.json', directory/'results'/f'{key}.json.gz'
    if receipt_path.exists() or result_path.exists():
        _, receipt = load_task(directory, plan, key)
        return {'task': key, 'status': 'verified_existing', 'seconds': receipt['elapsed_seconds']}
    start = time.monotonic()
    try:
        result = coupled.run_experiment(plan['tasks'][key])
        artifacts.validate_experiment(result, expected_binding=plan['source_binding'],
                                      expected_parameters=plan['tasks'][key])
        if coupled.source_binding() != plan['source_binding']:
            raise ValueError('Sources changed during the planned task')
        metrics = _raw_metrics(result)
        raw = encoded(result)
        payload = gzip.compress(raw, compresslevel=9, mtime=0)
        result_path.parent.mkdir(parents=True, exist_ok=True)
        with result_path.open('xb') as stream:
            stream.write(payload)
        elapsed = time.monotonic()-start
        receipt = {'task': key, 'status': 'completed', 'plan_sha256': plan['plan_sha256'],
            'compressed_sha256': digest(payload), 'compressed_bytes': len(payload),
            'result_sha256': digest(raw), 'result_bytes': len(raw),
            'metrics': metrics, 'wavelength_count': len(result['grid']['wavelengths_nm']),
            'elapsed_seconds': elapsed, 'source_binding_sha256': plan['source_binding']['sha256']}
        write_new(receipt_path, receipt)
        return {'task': key, 'status': 'completed', 'seconds': elapsed}
    except Exception as exc:
        write_new(directory/'failed-attempts'/f'{key}-{time.time_ns()}.json',
                  {'task': key, 'type': type(exc).__name__, 'error': str(exc),
                   'elapsed_seconds': time.monotonic()-start, 'plan_sha256': plan['plan_sha256']})
        raise


def compare_sequence(order, receipts):
    rows = []
    for before, after in zip(order[:-1], order[1:]):
        changes = {metric: abs(symmetric_change(receipts[before]['metrics'][metric],
                                               receipts[after]['metrics'][metric])) for metric in METRICS}
        rows.append({'coarse': before, 'fine': after, 'relative_changes': changes,
                     'maximum_relative_change': max(changes.values())})
    return rows


def analyze(directory):
    plan = read_plan(directory)
    results, receipts = {}, {}
    for key in plan['tasks']:
        results[key], receipts[key] = load_task(directory, plan, key)
    source = compare_sequence(SOURCE_TASKS, receipts)
    transport = compare_sequence(TRANSPORT_TASKS, receipts)
    historical = compare_sequence(('legacy_20', 'legacy_10'), receipts)[0]
    threshold = plan['policy']['adjacent_metric_relative_tolerance']
    incident = {}
    for key, result in results.items():
        grid = result['grid']['wavelengths_nm']
        energy = photodata.solar_spectrum(grid)['solar_irradiance_W_m2_nm']
        energy_integral = integrate_product(grid, energy, [120.5, 400.], [1., 1.],
                                           interval=[120.5, 400.])['integral']
        wavelength_weighted = integrate_product(grid, energy, [120.5, 400.], [120.5, 400.],
                                                interval=[120.5, 400.])['integral']
        incident[key] = {'energy_W_m2': energy_integral,
                         'photon_flux_m2_s': wavelength_weighted*1e-9/(photodata.H_PLANCK*photodata.C_LIGHT),
                         'band_nm': [120.5, 400.],
                         'definition': 'Exact piecewise-linear energy times wavelength integral on merged native knots; incident beam before atmospheric transfer'}
    report = {'schema': SCHEMA, 'status': 'completed', 'plan_sha256': plan['plan_sha256'],
        'source_binding_sha256': plan['source_binding']['sha256'],
        'new_coupled_atmosphere_runs': len(receipts), 'retained_complete_results': len(results),
        'incident_uv_integrals': incident,
        'metrics': {key: r['metrics'] for key, r in receipts.items()},
        'wavelength_counts': {key: r['wavelength_count'] for key, r in receipts.items()},
        'legacy_step_comparison': historical, 'source_tolerance_comparisons': source,
        'transport_grid_comparisons': transport,
        'source_sensitivity_check_passed': all(r['maximum_relative_change'] <= threshold for r in source[-2:]),
        'transport_sensitivity_check_passed': all(r['maximum_relative_change'] <= threshold for r in transport[-2:]),
        'source_grid_budgets': {key: r['diagnostics']['solar'].get('source_adaptive_grid') for key, r in results.items()},
        'maximum_atomic_column_drift': max(abs(v) for r in results.values() for v in r['diagnostics']['relative_element_column_drift'].values()),
        'maximum_diffuse_balance_relative_error': max(frame['diffuse_balance_relative_error'] for r in results.values() for frame in r['history']),
        'asymptotic_convergence_established': False, 'observational_validation': False,
        'scientific_gate_passed': None,
        'limits': ['These are 20-second initial-value experiments, not climatological equilibrium.',
                   'Adaptive source error controls do not certify radiative-transfer errors.',
                   'No spatial Richardson order is inferred from source tolerance.',
                   'Vertical, angular and time refinement are separate requirements.',
                   'Old 2.1 archives and their reported residuals are unchanged.']}
    from . import atmosphere_v22_quadrature, atmosphere_spectral_diagnostics
    report['analysis_dependencies_sha256'] = {
        Path(module.__file__).name: digest(Path(module.__file__).read_bytes())
        for module in (atmosphere_v22_quadrature, atmosphere_spectral_diagnostics)}
    report['report_sha256'] = canonical(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run', 'analyze'))
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=1, choices=range(1, 5))
    parser.add_argument('--task', choices=('legacy_20', 'legacy_10')+SOURCE_TASKS+('transport_10', 'transport_2p5', 'transport_1p25'))
    args = parser.parse_args(argv)
    if args.action == 'plan':
        plan = create_plan(args.directory)
        print(json.dumps({'plan_sha256': plan['plan_sha256'], 'tasks': len(plan['tasks'])}))
    elif args.action == 'run':
        plan = read_plan(args.directory)
        keys = [args.task] if args.task else list(plan['tasks'])
        with ProcessPoolExecutor(max_workers=args.workers) as executor:
            futures = {executor.submit(run_task, str(args.directory), key): key for key in keys}
            for future in as_completed(futures):
                print(json.dumps(future.result()), flush=True)
    else:
        report = analyze(args.directory)
        write_new(args.directory/'report.json', report)
        print(json.dumps({key: report[key] for key in ('new_coupled_atmosphere_runs',
              'source_sensitivity_check_passed', 'transport_sensitivity_check_passed')}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

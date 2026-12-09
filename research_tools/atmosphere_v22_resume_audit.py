"""Verify completed spectral task receipts while forbidding physical execution."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from . import atmosphere_v22_spectral_campaign as campaign


def verify(directory):
    plan = campaign.read_plan(directory)
    original = campaign.coupled.run_experiment
    calls = []
    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError('Completed resume must not execute a physical solver')
    campaign.coupled.run_experiment = forbidden
    try:
        tasks = [campaign.run_task(str(directory), key) for key in plan['tasks']]
    finally:
        campaign.coupled.run_experiment = original
    if calls or any(row['status'] != 'verified_existing' for row in tasks):
        raise AssertionError('Completed resume did not preserve the computation boundary')
    return {'schema': 'keum.v22-completed-resume-verification.v1',
            'plan_sha256': plan['plan_sha256'], 'verified_tasks': tasks,
            'physical_solver_guard_installed': True, 'new_solver_invocations': len(calls),
            'audit_script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'observational_validation': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error('Output exists; preserve the previous verification')
    report = verify(args.directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({'verified_tasks': len(report['verified_tasks']),
                      'new_solver_invocations': report['new_solver_invocations']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""One clean-checkout replay of the two observed CI failures and composition gates."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

PRIMARY = Path('/workspace/scratch/1556cbf09140/keum-3d-vr')
ROOT = Path('/workspace/scratch/c037aa8ddd6f/keum-simd-check')
OUT = PRIMARY / 'data/research_continuation_2026-12-11/ci-portability-simd/final-validation'
OUT.mkdir(parents=True, exist_ok=True)
PAYLOAD = ROOT / 'data/atmosphere_transport_benchmarks_2026-12-11/extended/advection_n256.json.gz'
NO_AVX512 = 'AVX512F,AVX512CD,AVX512_SKX,AVX512_CLX,AVX512_CNL,AVX512_ICL'
ENV = dict(os.environ)
ENV.pop('PYTHONPATH', None)
ENV.pop('OPENBLAS_CORETYPE', None)
ENV['OPENBLAS_NUM_THREADS'] = '1'
ENV['OMP_NUM_THREADS'] = '1'
ENV['NPY_DISABLE_CPU_FEATURES'] = NO_AVX512

def now():
    return datetime.now(timezone.utc).isoformat()

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()

scope = ROOT / 'data/completion_2026-12-10/research-scope-2026-12-11-portability-v2.json'
manifest = json.loads(scope.read_text())
report = {
    'schema': 'keum.simd-clean-checkout-validation.v1',
    'started_utc': now(), 'status': 'running',
    'checkout_commit': git('rev-parse', 'HEAD'),
    'checkout_tree': git('rev-parse', 'HEAD^{tree}'),
    'source_freeze_sha256': sha(scope),
    'source_count': len(manifest['files_sha256']),
    'input_count': len(manifest['original_inputs_sha256']),
    'initial_tracked_changes': git('status', '--porcelain', '--untracked-files=no'),
    'payload_absent_before_discovery': not PAYLOAD.exists(),
    'environment': {k: ENV.get(k) for k in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'OPENBLAS_CORETYPE', 'NPY_DISABLE_CPU_FEATURES')},
    'steps': [],
    'scope': 'Repeat actual research_tools discovery with missing raw payload and no AVX512, then explicit archive restoration, portability verification, composition verification and strict documentation build. Unit tests can invoke small numerical fixtures; no seven-task ozone campaign is rerun.',
    'independent_human_validation': False,
}
assert not report['initial_tracked_changes']
assert report['payload_absent_before_discovery']

def save():
    (OUT / 'summary.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')

def run(name, command, extra_env=None):
    environment = dict(ENV)
    environment.update(extra_env or {})
    path = OUT / (name + '.log')
    step = {'name': name, 'command': command, 'started_utc': now(),
            'environment_overrides': extra_env or {}, 'log': path.name}
    print('START ' + name, flush=True)
    started = time.monotonic()
    with path.open('w') as stream:
        result = subprocess.run(command, cwd=ROOT, env=environment,
                                stdout=stream, stderr=subprocess.STDOUT)
    step.update(returncode=result.returncode, finished_utc=now(),
                duration_seconds=time.monotonic()-started, log_sha256=sha(path))
    content = path.read_text(errors='replace')
    counts = re.findall(r'^Ran (\d+) tests? in ', content, re.M)
    if counts:
        step['tests_run'] = sum(map(int, counts))
        step['counts_extracted_from_unittest_output'] = True
    report['steps'].append(step)
    save()
    print('END ' + name + ' exit=' + str(result.returncode) +
          (' tests=' + str(step['tests_run']) if counts else ''), flush=True)
    if result.returncode:
        report['status'] = 'failed'
        save()
        print(content[-6000:], flush=True)
        raise SystemExit(result.returncode)

save()
run('research-discovery-without-restored-payload',
    [sys.executable, '-m', 'unittest', 'discover', '-s', 'research_tools', '-t', '.', '-v'])
report['payload_still_absent_after_discovery'] = not PAYLOAD.exists()
assert report['payload_still_absent_after_discovery']
save()
run('composition-transition-tests', [sys.executable, '-m', 'unittest',
    'completion_tools.test_research_scope_transition',
    'completion_tools.test_portability_scope_transition', '-v'])
run('restore-transport', [sys.executable, '-m', 'research_tools.large_evidence', 'restore',
    '--manifest', 'data/atmosphere_transport_benchmarks_2026-12-11/extended-storage/advection_n256-parts.json',
    '--output', 'data/atmosphere_transport_benchmarks_2026-12-11/extended/advection_n256.json.gz'])
run('transport-no-avx512', [sys.executable, '-m', 'research_tools.independent_transport_audit',
    'verify', '--directory', 'data/atmosphere_transport_benchmarks_2026-12-11/extended'])
run('transport-no-avx512-haswell', [sys.executable, '-m', 'research_tools.independent_transport_audit',
    'verify', '--directory', 'data/atmosphere_transport_benchmarks_2026-12-11/extended'],
    {'OPENBLAS_CORETYPE': 'Haswell'})
for name in ('research_scope_transition', 'portability_scope_transition', 'portability_revision_transition'):
    run(name, [sys.executable, '-m', 'completion_tools.' + name, 'verify'])
run('composed-scope', [sys.executable, '-m', 'completion_tools.scope', 'verify',
    '--output', 'build/research-continuation/simd-final-scope.json'])
run('strict-mkdocs', ['/workspace/scratch/974751ae6a06/docs-venv/bin/python', '-m', 'mkdocs',
    'build', '--strict', '--site-dir', '/workspace/scratch/c037aa8ddd6f/site-simd-check'])
report['final_tracked_changes'] = git('status', '--porcelain', '--untracked-files=no')
assert not report['final_tracked_changes']
assert sha(scope) == report['source_freeze_sha256']
report.update(status='passed', finished_utc=now(), source_freeze_unchanged=True,
              tracked_tree_unchanged=True, restored_payload_sha256=sha(PAYLOAD))
save()
print(json.dumps({k:report[k] for k in ('status','source_count','input_count',
    'payload_absent_before_discovery','payload_still_absent_after_discovery','tracked_tree_unchanged')},
    ensure_ascii=False), flush=True)

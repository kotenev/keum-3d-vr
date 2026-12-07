import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

root = Path.cwd()
output = root / 'data/selector_v10_validation_2026-12-07/full-suite-final'
output.mkdir(parents=True, exist_ok=False)
manifest_path = root / 'data/rag_selection_policy_freeze_2026-12-07-selector-v10.json'
manifest_bytes = manifest_path.read_bytes()
manifest = json.loads(manifest_bytes)
sha = lambda raw: hashlib.sha256(raw).hexdigest()
bindings = manifest['implementation_files_sha256']
before = {name: sha((root / name).read_bytes()) for name in bindings}
assert before == bindings
groups = ['concept_engine', 'knowledge_service', 'validation', 'web_support',
          'reconstruction', 'vector_engine', 'astronomy', 'evidence_tools']
environment = dict(os.environ, PYTHONPATH=str(root / 'concept_engine'))
started = datetime.now(timezone.utc).isoformat()
results = []
for group in groups:
    command = [sys.executable, '-m', 'unittest', 'discover', '-s', group, '-p', 'test_*.py', '-v']
    log_path = output / (group + '.log')
    began = time.monotonic()
    with log_path.open('w', encoding='utf-8') as log:
        run = subprocess.run(command, cwd=root, env=environment, stdout=log, stderr=subprocess.STDOUT)
    text = log_path.read_text()
    counts = re.findall(r'Ran (\d+) tests? in [0-9.]+s', text)
    row = {'suite': group, 'command': command, 'exit_code': run.returncode,
           'test_count': int(counts[0]) if len(counts) == 1 else None,
           'skipped': int(re.search(r'OK \(skipped=(\d+)\)', text).group(1))
                      if re.search(r'OK \(skipped=(\d+)\)', text) else 0,
           'duration_seconds': round(time.monotonic() - began, 3),
           'log': log_path.name, 'log_sha256': sha(log_path.read_bytes()),
           'successful': run.returncode == 0 and len(counts) == 1}
    results.append(row)
    print(json.dumps({key: row[key] for key in ('suite', 'exit_code', 'test_count', 'successful')}), flush=True)
after = {name: sha((root / name).read_bytes()) for name in bindings}
sources_unchanged = before == after == bindings and manifest_path.read_bytes() == manifest_bytes
report = {'schema': 'keum.local-release-validation.v1',
          'phase': 'selector_v10_after_negative_equality_review', 'started_at': started,
          'finished_at': datetime.now(timezone.utc).isoformat(),
          'python': sys.version, 'python_executable': sys.executable,
          'manifest': str(manifest_path.relative_to(root)), 'manifest_sha256': sha(manifest_bytes),
          'implementation_digest_sha256': manifest['implementation_digest_sha256'],
          'source_hashes_before': before, 'source_hashes_after': after,
          'sources_unchanged': sources_unchanged, 'suites': results,
          'test_count': sum(row['test_count'] or 0 for row in results),
          'status': 'passed' if sources_unchanged and all(row['successful'] for row in results) else 'failed',
          'new_model_inference': False, 'new_browser_execution': False,
          'new_kernel_execution': False, 'independent_human_validation': False}
(output / 'validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
(output / 'runner.py').write_bytes(Path(__file__).read_bytes())
print(json.dumps({'status': report['status'], 'tests': report['test_count'], 'sources_unchanged': sources_unchanged}), flush=True)
raise SystemExit(0 if report['status'] == 'passed' else 1)

"""Compare recomputed legacy fields with their preserved source snapshot."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path.cwd()
old_bytes = subprocess.check_output(['git', 'show', '1e0a279:demos/atmosphere-gallery.json'])
new_bytes = (ROOT / 'demos/atmosphere-gallery.json').read_bytes()
old, new = json.loads(old_bytes), json.loads(new_bytes)
SKIP_KEYS = {'source_binding', 'elapsed_wall_s', 'wall_seconds'}
counts = {'numerical_scalars': 0, 'other_scalars': 0, 'differences': 0}
examples = []
excluded = []


def compare(a, b, path):
    if isinstance(a, dict) and isinstance(b, dict):
        keys = set(a) | set(b)
        for key in sorted(keys):
            child = path + '/' + key
            if key in SKIP_KEYS:
                excluded.append(child)
                continue
            if key not in a or key not in b:
                counts['differences'] += 1
                if len(examples) < 20:
                    examples.append({'path': child, 'missing': 'old' if key not in a else 'new'})
            else:
                compare(a[key], b[key], child)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            counts['differences'] += 1
            if len(examples) < 20:
                examples.append({'path': path, 'old_length': len(a), 'new_length': len(b)})
            return
        for i, (left, right) in enumerate(zip(a, b)):
            compare(left, right, path + '/' + str(i))
        return
    numerical = (isinstance(a, (int, float)) and not isinstance(a, bool)
                 and isinstance(b, (int, float)) and not isinstance(b, bool))
    counts['numerical_scalars' if numerical else 'other_scalars'] += 1
    if a != b or (not numerical and type(a) is not type(b)):
        counts['differences'] += 1
        if len(examples) < 20:
            examples.append({'path': path, 'old': a, 'new': b})


compare(old['results'], new['results'], '/results')
compare(old['components'], new['components'], '/components')
compare(old['validation']['coupled']['runs'], new['validation']['coupled']['runs'], '/validation/coupled/runs')
report = {
    'schema': 'keum.legacy-gallery-physical-comparison.v1',
    'original_commit': subprocess.check_output(['git', 'rev-parse', '1e0a279']).decode().strip(),
    'original_gallery_sha256': hashlib.sha256(old_bytes).hexdigest(),
    'recomputed_gallery_sha256': hashlib.sha256(new_bytes).hexdigest(),
    'compared_subtrees': ['/results', '/components', '/validation/coupled/runs'],
    'excluded_paths': excluded,
    'counts': counts,
    'difference_examples': examples,
    'exact_scalar_values_equal': counts['differences'] == 0,
    'interpretation': 'Independent recomputation of preserved legacy parameters; equality does not establish atmospheric accuracy or conservative-policy convergence.',
}
path = ROOT / 'build/vertical-followup-validation/legacy-gallery-physical-comparison.json'
path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
print(json.dumps({'counts': counts, 'exact_scalar_values_equal': report['exact_scalar_values_equal']}, ensure_ascii=False))
raise SystemExit(0 if report['exact_scalar_values_equal'] else 1)

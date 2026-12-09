"""Perform assembly-only repair with all physical executors forbidden."""
from contextlib import ExitStack
import gzip
import hashlib
import json
from pathlib import Path
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path.cwd()))

from labs.concave.advanced import chemistry, components, coupled, radiation
from labs.concave.advanced.viewer import render_viewer
from research_tools import atmosphere_v22_publish as publication

ROOT = Path.cwd()
DIRECTORY = ROOT/'data/atmosphere_vertical_followup_2026-12-09/recomputed-gallery'
REPORT = DIRECTORY/'assembly-repair.json'
BEFORE_PATH = DIRECTORY/'assembly-repair-before.json'
ORIGINAL_HTML = DIRECTORY/'assembly-repair-original-standalone.html.gz'
GUARD_PATH = DIRECTORY/'assembly-repair-guard-verification.json'
EXPECTED_BINDING = '52872aee5eab6c060ed158b4b94421138c5c1617f55876e05f18059049b28c15'
sha = lambda raw: hashlib.sha256(raw).hexdigest()

def retain(path, value):
    raw = publication.encoded(value)
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError('Refusing to overwrite retained evidence: '+str(path))
    else:
        publication.save(path, raw)

inputs = [DIRECTORY/'plan.json', DIRECTORY/'summary.json',
          *sorted((DIRECTORY/'records').glob('*.json')),
          *sorted((DIRECTORY/'results').glob('*.json.gz'))]
input_hashes = {p.relative_to(DIRECTORY).as_posix(): sha(p.read_bytes()) for p in inputs}
binding = coupled.source_binding()
if binding['sha256'] != EXPECTED_BINDING:
    raise ValueError('Unexpected physical source binding')
original = json.loads((DIRECTORY/'summary.json').read_bytes())
if BEFORE_PATH.exists():
    before = json.loads(BEFORE_PATH.read_bytes())
    if before['input_files_sha256'] != input_hashes:
        raise ValueError('The retained input evidence changed')
else:
    gallery = (ROOT/'demos/atmosphere-gallery.json').read_bytes()
    html = (ROOT/'mkdocs/labs/atmosphere.html').read_bytes()
    expected, _ = render_viewer(json.loads(gallery))
    if sha(html) != original['standalone_sha256'] or sha(gallery) != original['gallery_sha256']:
        raise ValueError('Original generated targets differ from the original publication summary')
    archive = gzip.compress(html, mtime=0)
    publication.save(ORIGINAL_HTML, archive)
    before = {'schema':'keum.atmosphere-publication-ordering-failure.v1',
              'source_binding_sha256':binding['sha256'],
              'input_files_sha256':input_hashes,
              'original_standalone_sha256':sha(html),
              'original_gallery_sha256':sha(gallery),
              'rendered_from_loaded_gallery_sha256':sha(expected),
              'original_standalone_matches_loaded_gallery':html==expected,
              'original_standalone_gzip_sha256':sha(archive),
              'original_standalone_bytes':len(html),
              'original_standalone_gzip':ORIGINAL_HTML.name,
              'reason':'The producer rendered insertion-order data but wrote sorted JSON; the browser preflight reads the serialized dictionary order.'}
    retain(BEFORE_PATH, before)
if sha(gzip.decompress(ORIGINAL_HTML.read_bytes())) != before['original_standalone_sha256']:
    raise ValueError('Original failed standalone archive differs from its retained hash')

executors = [
    ('publication.worker', publication, 'worker'),
    ('publication.run_experiment', publication, 'run_experiment'),
    ('coupled.run_experiment', coupled, 'run_experiment'),
    ('components.run_components', components, 'run_components'),
    ('chemistry.integrate_chemistry', chemistry, 'integrate_chemistry'),
    ('radiation.solve_column', radiation, 'solve_column'),
    ('publication.ProcessPoolExecutor', publication, 'ProcessPoolExecutor'),
]
with ExitStack() as stack:
    guarded = {name: stack.enter_context(patch.object(module, attribute,
                        side_effect=AssertionError('Forbidden physical execution during reassembly: '+name)))
               for name, module, attribute in executors}
    repaired = publication.run(DIRECTORY, workers=1, publish=True, assembly_report=REPORT)
    counts = {name: mock.call_count for name, mock in guarded.items()}
    for mock in guarded.values():
        mock.assert_not_called()
if any(sha(p.read_bytes()) != input_hashes[p.relative_to(DIRECTORY).as_posix()] for p in inputs):
    raise ValueError('Original publication inputs changed')
if coupled.source_binding() != binding:
    raise ValueError('Physical source binding changed')
gallery = (ROOT/'demos/atmosphere-gallery.json').read_bytes()
html = (ROOT/'mkdocs/labs/atmosphere.html').read_bytes()
expected, _ = render_viewer(json.loads(gallery))
if html != expected or sha(gallery) != before['original_gallery_sha256']:
    raise ValueError('Repair changed physical gallery bytes or failed loaded-gallery reproduction')
verification = {'schema':'keum.atmosphere-guarded-reassembly.v1',
                'source_binding_sha256':binding['sha256'],
                'guard_driver_sha256':sha(Path(__file__).read_bytes()),
                'assembly_report_sha256':sha(REPORT.read_bytes()),
                'guard_call_counts':counts,
                'numerical_calculations_executed':0,
                'all_28_original_input_files_unchanged':len(inputs)==28,
                'original_summary_sha256':input_hashes['summary.json'],
                'original_standalone_sha256':before['original_standalone_sha256'],
                'repaired_standalone_sha256':sha(html),
                'gallery_bytes_unchanged':True,
                'standalone_exactly_matches_render_of_loaded_gallery':True,
                'source_binding_unchanged':True}
retain(GUARD_PATH, verification)
print(json.dumps(verification, ensure_ascii=False))

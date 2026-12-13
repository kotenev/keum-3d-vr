"""Bundle the independent reanalysis and a self-contained HTML report."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

from .emission_extract import ROOT, sources

BUILD = Path('build')
HERE = Path('labs/concave')


def raw():
    index = json.loads((ROOT/'source_index.json').read_text())
    with zipfile.ZipFile(BUILD/'emission-raw.zip', 'w') as archive:
        for key, path, url in sources():
            with path.open('rb') as f:
                if hashlib.file_digest(f, 'sha256').hexdigest() != index[key]['sha256']:
                    raise ValueError(key)
            archive.write(path, compress_type=zipfile.ZIP_STORED if path.suffix=='.zip' else zipfile.ZIP_DEFLATED)
        archive.write(ROOT/'source_index.json')


def package():
    report = json.loads((ROOT/'results.json').read_text())
    report['curves'] = json.loads((ROOT/'curves.json').read_text())
    page = (HERE/'emission.html').read_text().replace('/*DATA*/',json.dumps(report, separators=(',',':')))
    BUILD.mkdir(exist_ok=True)
    (BUILD/'emission-report.html').write_text(page)
    files = [*sorted(p for p in ROOT.iterdir() if p.suffix in ('.md','.csv','.json','.gz')),
             Path('data/sunset/angles.csv'), Path('astronomy/ephemeris.py'), *sorted(HERE.glob('emission*.py')),
             HERE/'test_emission.py', HERE/'emission.html']
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p) for p in files]
    (ROOT/'sha256.txt').write_text('\n'.join(hashes)+'\n')
    with zipfile.ZipFile(BUILD/'emission-study.zip','w',compression=zipfile.ZIP_DEFLATED) as archive:
        for path in [*files, ROOT/'sha256.txt']:
            archive.write(path)
        archive.write(BUILD/'emission-report.html','emission-report.html')


if __name__ == '__main__':
    raw() if '--raw' in sys.argv else package()

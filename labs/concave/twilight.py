"""Evening diffuse shortwave measurements independent of the bright-Sun cut."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import zipfile

import numpy as np

from astronomy.ephemeris import horizontal, sun_equatorial
from experiments.concavity.acquire import ROOT
from research_tools.atmosphere_surfrad import parse_surfrad

OUTPUT = Path('demos/twilight-data.mjs')


def observations(folder):
    manifest = json.loads((ROOT / 'manifest.json').read_bytes())
    for name in ('design.json', 'sources.json', 'surfrad.zip', 'blocks.csv'):
        path = folder / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != manifest[str(path)]:
            raise ValueError(f'Checksum failed: {path}')
    sources = json.loads((folder / 'design.json').read_bytes())['sources']
    hashes = json.loads((folder / 'sources.json').read_bytes())
    with zipfile.ZipFile(folder / 'surfrad.zip') as archive:
        for name, src in sorted(sources.items()):
            day = parse_surfrad(archive.read(name), source_uri=src['url'], expected_sha256=hashes[name])
            lat, lon = (day['station'][k] for k in ('latitude_deg_north', 'longitude_deg_east'))
            for row in day['records']:
                value = row['values']['diffuse']
                if row['qc']['diffuse'] or value is None:
                    continue
                t = datetime.fromisoformat(row['time']['midpoint_utc'])
                alt, az = horizontal(*sun_equatorial(t), t, lat, lon)
                if -6 <= alt <= 6 and az > 180:
                    yield alt, value


def calculate():
    train, test = [np.array(list(observations(f))) for f in (ROOT, ROOT / 'holdout')]
    # Two one-parameter templates fitted by nonnegative least squares, no intercept.
    def fit(basis):
        x, y = train.T
        b = basis(x)
        amplitude = max(0., float((y @ b) / (b @ b)))
        x, y = test.T
        return dict(amplitude=round(amplitude, 6), mae=round(float(np.mean(abs(y-amplitude*basis(x)))), 4))

    grid = []
    for deg in range(-6, 6):
        group = test[(test[:, 0] >= deg) & (test[:, 0] < deg+1), 1]
        grid.append([deg + .5, round(float(group.mean()), 3), len(group)])
    return dict(train=len(train), test=len(test), bins=grid,
                glow=fit(lambda h: np.exp(-.5*(h/2)**2)), trend=fit(lambda h: (h+6)/12))


def module():
    data = calculate()
    print({k: v for k, v in data.items() if k != 'daylight'})
    return '// python -m labs.concave.twilight\nexport const twilight = ' + json.dumps(data) + ';\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    if parser.parse_args().check:
        if OUTPUT.read_text() != module():
            raise SystemExit('Rebuild twilight data')
    else:
        OUTPUT.write_text(module())

"""Pack the fixed GMT and D3-Celestial inputs for offline scene construction."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data/sky_relief'
OUTPUT = ROOT / 'demos/atlas-data.mjs'


def source(name, digest):
    path = DATA / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f'Input changed: {name}')
    return path


def module():
    path = source('earth_relief_15m_g.grd', '0efc23fb13dac354b9a68c79949c470c700d667c37d328138a61a6638407520d')
    # GMT gridline registration, 0.5 m per count. Flip south-first into map row order.
    header = subprocess.check_output(['ncdump', '-h', path], text=True)
    if 'z:scale_factor = 0.5' not in header:
        raise ValueError('Unknown scale')
    values = subprocess.check_output(['ncdump', '-v', 'z', path], text=True)
    z = np.fromstring(values.split(' z =')[-1].split(';')[0], sep=',', dtype='<i2').reshape(721, 1441)[::-1]
    if (z.min(), z.max()) != (-18431, 11688) or not np.array_equal(z[:, 0], z[:, -1]):
        raise ValueError('Incorrect DEM bounds or seam')
    stars = source('stars.6.json', '0297b8fa3adfbce1dc26566f61c4abcc1df4f29c6a28729ca06b56d1c6d25602')
    atlas = source('constellations.lines.json', '294f66bef5d5cf50b1e17f16d2efa1d97a15131612c68dd935adef6e7373e13c')
    catalog = []
    for star in json.loads(stars.read_bytes())['features']:
        p = star['properties']
        catalog.append([star['id'], *star['geometry']['coordinates'], p['mag'], float(p['bv'] or 0)])
    catalog.sort(key=lambda s: s[3])
    patterns = [[f['id'], f['geometry']['coordinates']] for f in json.loads(atlas.read_bytes())['features']]
    license_text = (DATA / 'LICENSE').read_text()
    encoded = base64.b64encode(z.tobytes()).decode('ascii')
    return (f'/*! D3-Celestial, XHIP. See data/sky_relief/README.md.\n{license_text}\n*/\n'
            f'export const stars = {json.dumps(catalog)};\n'
            f'export const patterns = {json.dumps(patterns)};\n'
            f'export const elevation = "{encoded}";\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    if parser.parse_args().check:
        if OUTPUT.read_text() != module():
            raise SystemExit('Rebuild atlas data')
    else:
        OUTPUT.write_text(module())

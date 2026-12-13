"""Rebuild compact inputs from archived SURFRAD, X-shooter and PALACE data."""
import csv
import gzip
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import zipfile

import numpy as np

from astronomy.ephemeris import horizontal, sun_equatorial
from .sunset_sources import ARCHIVES, CACHE

OUT = Path('data/optical_limits')
RAW = Path('build/limits')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verified(name, meta, zname):
    entry = json.loads((RAW/meta).read_text())
    src = next(item for item in entry['files'] if item['key'] == zname)
    path = RAW/name
    with path.open('rb') as f:
        assert 'md5:'+hashlib.file_digest(f, 'md5').hexdigest() == src['checksum']
    return path, src['links']['self']


def nightglow(index):
    path, url = verified('nightglow.zip', 'continuum.json', 'nightglowcont_v1.0.0.zip')
    index[path.name] = dict(url=url, sha256=sha(path.read_bytes()))
    with zipfile.ZipFile(path) as z:
        wave = np.loadtxt(z.open('nightglowcont/ngc_contspec_lam.dat'))
        data = np.loadtxt(z.open('nightglowcont/ngc_contspec_flux.dat'), dtype=np.float32)
    assert data.shape == (len(wave), 10633) and np.isfinite(data).all()
    # Preserve the measured grid including its gap. Milli-Rayleigh precision.
    keep = (wave >= 395) & (wave <= 705)
    sub = data[keep].astype(float)
    scaled = np.rint(sub*1000).astype(np.int32)
    if np.max(abs(sub-scaled*.001)) > .0001:
        raise ValueError('Insufficient precision')
    np.savez_compressed(OUT/'nightglow.npz', wave=wave[keep], milli_R_nm=scaled)
    path, url = verified('PMD.zip', 'palace.json', 'PMD.zip')
    index[path.name] = dict(url=url, sha256=sha(path.read_bytes()))
    with zipfile.ZipFile(path) as z:
        raw = z.read('PMD/pmd_refspec_air.dat').decode().splitlines()
    rows = [v for v in raw if not v.startswith('#') and v.strip()]
    cols = rows[0].split()
    a = np.loadtxt(rows[1:])
    a = a[(a[:, 0] >= .38) & (a[:, 0] <= .72)]
    columns = [i for i, label in enumerate(cols) if label.startswith('f')]
    np.savez_compressed(OUT/'palace.npz', wave=a[:, 0]*1000, labels=np.array(cols)[columns],
                        R_nm=a[:, columns])


def sources():
    if (RAW/'surfrad.zip').exists():
        index = json.loads((RAW/'index.json').read_text())
        with zipfile.ZipFile(RAW/'surfrad.zip') as archive:
            for name in archive.namelist():
                yield name, index[name]['url'], index[name]['sha256'], archive.read(name)
        return
    used = set()
    for folder in ARCHIVES:
        plan = 'design.json' if (folder/'design.json').exists() else 'plan.json'
        urls = json.loads((folder/plan).read_text())['sources']
        hashes = json.loads((folder/'sources.json').read_text())
        with zipfile.ZipFile(folder/'surfrad.zip') as archive:
            for name in sorted(hashes):
                assert name not in used
                used.add(name)
                yield name, urls[name]['url'], hashes[name], archive.read(name)
    for name, row in sorted(json.loads(Path('data/sunset/sources.json').read_text()).items()):
        if name.startswith('tbl') and name not in used and row['sha256']:
            yield name, row['url'], row['sha256'], (CACHE/name).read_bytes()


def blocks(name, raw):
    header, loc, body = raw.split(b'\n', 2)
    lat, lon = map(float, loc.split()[:2])
    a = np.loadtxt(io.BytesIO(body), ndmin=2, usecols=(0, 1, 2, 3, 4, 5, 8, 9, 14, 15, 12, 13))
    t = datetime.strptime(name[3:8], '%y%j').replace(tzinfo=timezone.utc)
    assert np.all(a[:, :4] == [t.year, t.timetuple().tm_yday, t.month, t.day])
    minute = (a[:, 4]*60+a[:, 5]).astype(int)
    # Require five complete one-minute records aligned on UTC multiples of five.
    if not np.all(np.diff(minute) > 0) or not np.all((minute >= 0) & (minute < 1440)):
        raise ValueError(name)
    full = np.full((1440, 6), np.nan)
    full[minute] = a[:, 6:]
    f = full.reshape(288, 5, 6)
    valid = np.all(f[:, :, 1::2] == 0, (1, 2)) & np.all(f[:, :, ::2] > -9999, (1, 2))
    beam = f[:, :, 4]
    valid &= (beam.min(1) >= 300) & (np.ptp(beam, axis=1) <= .12*beam.mean(1))
    for k in np.flatnonzero(valid):
        g, d, direct = f[k, :, ::2].mean(0)
        start = t + timedelta(minutes=int(k)*5, seconds=-30)
        projections = []
        for j in range(5):
            when = start+timedelta(minutes=j)
            alt, _ = horizontal(*sun_equatorial(when), when, lat, lon)
            projections.append(max(0., np.sin(np.radians(alt))))
        ref = np.average(projections, weights=beam[k])
        yield [name[:3], (start+timedelta(minutes=2)).isoformat()[:19], name,
               lat, lon, round(g, 4), round(d, 4), *beam[k], round(ref, 9)]


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    index = {}
    nightglow(index)
    print('X-shooter and PALACE tables ready', flush=True)
    raw = io.StringIO()
    w = csv.writer(raw, lineterminator='\n')
    w.writerow('site utc file lat lon ghi dhi d1 d2 d3 d4 d5 reference'.split())
    for name, url, digest, body in sources():
        if sha(body) != digest:
            raise ValueError(name)
        index[name] = dict(url=url, sha256=digest)
        w.writerows(blocks(name, body))
    (OUT/'blocks.csv.gz').write_bytes(gzip.compress(raw.getvalue().encode(), mtime=0))
    index['pol.pdf'] = dict(url='https://web.gps.caltech.edu/~vijay/Papers/Polarisation/ugolnikov-etal-04.pdf',
                            sha256=sha((RAW/'pol.pdf').read_bytes()) if (RAW/'pol.pdf').exists() else
                            json.loads((RAW/'index.json').read_text())['pol.pdf']['sha256'])
    (OUT/'sources.json').write_text(json.dumps(index, indent=2)+'\n')
    print(len(index), 'files')


if __name__ == '__main__':
    main()

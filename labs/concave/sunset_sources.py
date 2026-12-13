"""Public data cache for the sunset study. All paths relative to repository root."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import subprocess
import time
import zipfile

CACHE = Path("build/sunset")
OUT = Path("data/sunset")
ARCHIVES = [
    Path('data/discrimination_2026-12-12/observations'),
    Path('data/diurnal_2026-12-12/observations'),
    Path('data/concavity_2026-12-12'),
    Path('data/concavity_2026-12-12/holdout'),
]


def old_sources():
    for folder in ARCHIVES:
        if not (folder / 'surfrad.zip').exists():
            continue
        hashes = json.loads((folder / "sources.json").read_bytes())
        with zipfile.ZipFile(folder / 'surfrad.zip') as archive:
            for name in sorted(hashes):
                data = archive.read(name)
                if hashlib.sha256(data).hexdigest() != hashes[name]:
                    raise ValueError(name)
                yield name, data


def days():
    return [date(2022, 1, 1)+timedelta(days=i) for i in range(1097)]


def urls():
    if not (ARCHIVES[0] / 'surfrad.zip').exists() and (OUT/'sources.json').exists():
        for key, row in json.loads((OUT/'sources.json').read_bytes()).items():
            yield key, row['url']
        return
    for article in [19692391, 19692394, 24614754, 26022001, 24613869]:
        path = CACHE / f'{article}.json'
        meta = (path.name, f'https://api.figshare.com/v2/articles/{article}')
        if not path.exists():
            fetch(meta)
        yield meta
        for f in json.loads(path.read_bytes())['files']:
            yield f['name'], f['download_url']
    for site in ('CSSP', 'DRL'):
        name = f'{site}_spectra.csv'
        yield name, 'https://raw.githubusercontent.com/spitschan/IlluminationSpectraDataset/master/data/' + name
    yield ('gin.txt', 'https://imag-data.bgs.ac.uk/GIN_V1/GINServices?Request=GetData&observatoryIagaCode=FRD'
           '&samplesPerDay=minute&publicationState=definitive&dataStartDate=2014-06-30&dataDuration=21&format=iaga2002')
    yield 'UVES_ident.tar.Z', 'https://www.eso.org/qc/UVES/txt/sky/UVES_ident.tar.Z'
    known = [datetime.strptime(n[3:8], '%y%j').date() for n, _ in old_sources() if n.startswith('tbl')]
    # First the magnetic series, then distribute optical downloads across seasons.
    for year in (2024, 2022, 2023, 2025):
        d = sorted({t for t in known+days() if t.year == year})
        while d:
            window = [t for t in d if (t-d[0]).days < 15]
            d = d[len(window):]
            first, last = window[0], window[-1]
            yield (f'BOU-{first}-{last}.txt' if year < 2024 else f'BOU-{first}.txt',
                   f'https://geomag.usgs.gov/ws/data/?id=BOU&starttime={first}T00:00:00Z&endtime={last}T23:59:00Z'
                   '&elements=F&sampling_period=60&type=adjusted&format=iaga2002')
    for day in sorted(set(days()) - set(known), key=lambda t: (t.day, t.month, t.year)):
        name = day.strftime('tbl%y%j.dat')
        yield name, f'https://gml.noaa.gov/aftp/data/radiation/surfrad/tbl/{day.year}/{name}'


def fetch(item):
    name, url = item
    path = CACHE / name
    if path.exists():
        return
    proc = subprocess.run(['curl', '-fLsS', '--max-time', '160', '--retry', '1', url], capture_output=True)
    time.sleep(.18)
    if proc.returncode or len(proc.stdout) < (290 if name.startswith('tbl') else 1000) or b'<html' in proc.stdout[:300].lower():
        print('ERROR', name, proc.stderr[:100], flush=True)
        return
    path.write_bytes(proc.stdout)
    print(name, len(proc.stdout), flush=True)


if __name__ == '__main__':
    CACHE.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, urls()))

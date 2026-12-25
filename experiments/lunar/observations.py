"""Fixed-width APOLLO NP and compact EUROLAS CRDv2 extract, no network."""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'data/lunar_v2'
JPL = ROOT / 'data/lunar/APOLLO_2006_2020.np'
NASA = ROOT / 'data/lunar/mooninfo_2020.txt.gz'
CACHE = ROOT / 'data/concave_observations/de421.csv.gz'
EDC = BASE / 'edc_2026.json'
DIGESTS = {
    JPL: 'adbb3e0dde9a7fe6c6b65bdc514bd6fb050ce47843e4df9e9ee2080189b4b46c',
    NASA: 'e487d4f934724e477d4247b60b09c4da0b39d6d61a5fa92b4ac60a76a8adf1b1',
    CACHE: 'bcb7a623dae87a7cd4bc69109651248176eeecb91dcc642772decaa0766e51f3',
    EDC: '0d14a523ce00d855ed8c3f62bcffcb6a65b9191f1820d02144879db16d92ccb8',
}
NAMES = ['Apollo 11', 'Lunokhod 1', 'Apollo 14', 'Apollo 15', 'Lunokhod 2']
TARGETS = ['apollo11', 'luna17', 'apollo14', 'apollo15', 'luna21']
UTC = timezone.utc
C = 299792.458


def require(ok, message):
    if not ok:
        raise ValueError(message)


def content(path):
    raw = path.read_bytes()
    if path.suffix == '.gz':
        raw = gzip.decompress(raw)
    require(hashlib.sha256(raw).hexdigest() == DIGESTS[path], f'Input integrity: {path}')
    return raw.decode('ascii')


@dataclass(frozen=True)
class Point:
    uid: str
    utc: datetime
    station: str
    target: int
    tof: str
    pressure: float
    temperature: float
    humidity: float
    wavelength: float
    subset: str
    note: str = ''
    cached_s: float | None = None

    @property
    def km(self):
        return float(self.tof) * C / 2


def apache():
    lines = content(JPL).splitlines()
    cached = csv.DictReader(io.StringIO(content(CACHE)))
    for i, (row, old) in enumerate(zip(lines, cached, strict=True), 1):
        require(len(row)==79 and row[:2]=='51' and row[38:43]=='70610' and row[37] in '01234', f'APOLLO {i}')
        require(row[2:23]==old['utc'] and row[37]==old['reflector'], 'Cached time/target mismatch')
        start = datetime(int(row[2:6]), *(int(row[j:j+2]) for j in (6,8,10,12)), tzinfo=UTC)
        tenths = int(row[14:23])
        require(0 <= tenths < 600000000 and tenths % 10 == 0, 'NP submicrosecond')
        utc = start + timedelta(microseconds=tenths//10)
        yield Point(f'NP-{i}', utc, 'APOL', int(row[37]), format(Decimal(int(row[23:37])).scaleb(-13), 'f'),
                    int(row[56:62])/100, int(row[62:66])/10, int(row[66:68]), int(row[68:73])/10,
                    'early' if utc.year<2016 else 'late', cached_s=float(old['out_s'])+float(old['back_s']))


def european(records=None):
    """Retain flagged data, never let it enter the main 2026 score."""
    blocks = json.loads(content(EDC)) if records is None else records
    for block in blocks:
        source = block['url'].rstrip('/').split('/')[-1]
        rows = block['records']
        h2,h3,h4,c0 = (r.split() for r in rows[1:5])
        st = h2[1].upper()
        require(st in {'GRSM','MATM','WETL','APOL'} and
                h2[2]==dict(GRSM='7845',MATM='7941',WETL='8834',APOL='7045')[st], 'Station code')
        idx = TARGETS.index(h3[1].lower())
        require(int(h3[2])==100+idx and h4[1]=='1' and h4[15:17]==['0','0'] and
                h4[18]=='1' and h4[20:]==['2','0'], 'CRD flags')
        begin, end = [datetime(*map(int,h4[i:i+6]), tzinfo=UTC) for i in (2,8)]
        require(begin.date()==end.date() and begin.year==2026, 'Unexpected CRD epoch')
        flags = []
        if rows[0] != 'Status: | Valid':
            flags.append(rows[0].split('|')[-1].strip())
        if h3[-1] != '3':
            flags.append('H3='+h3[-1])
        met = [list(map(float,r.split()[1:5])) for r in rows if r.startswith('20 ')]
        require(met, 'No meteo data')
        for n,r in enumerate((r.split() for r in rows if r.startswith('11 ')),1):
            require(r[3]==c0[3] and r[4]=='2', 'Not station transmit')
            sod = Decimal(r[1])
            t = begin.replace(hour=0,minute=0,second=0) + timedelta(microseconds=round(sod*1000000))
            require(begin <= t <= end, 'Time outside session')
            _,p,k,rh = min(met, key=lambda a:abs(a[0]-float(sod)))
            yield Point(f'EDC-{source}-{n}', t, st, idx, r[2], p, k-273.15, rh, float(c0[2]),
                        'flagged' if flags else 'edc', ', '.join(flags))


def points():
    data = [*apache(), *sorted(european(), key=lambda p:p.utc)]
    require(len({(p.utc,p.station,p.target) for p in data})==len(data)==4388, 'Duplicate or missing epoch')
    require(len({p.uid for p in data})==len(data), 'Duplicate source ID')
    require(all(0<float(p.tof)<10 and 400<p.pressure<1100 and -60<p.temperature<60 and
                0<=p.humidity<=100 and 300<p.wavelength<1400 for p in data), 'Invalid metadata')
    return data

"""Synchronize instruments on UTC and retain adjacent daylight for direct beam checks."""
from contextlib import ExitStack
import csv
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import io
import json
import math
import subprocess

import numpy as np

from astronomy.ephemeris import horizontal, sun_equatorial
from .sunset_sources import CACHE, OUT, days, old_sources, urls


def save(name, header, rows):
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow(header.split())
    n = 0
    for row in rows:
        writer.writerow(['' if isinstance(v, float) and not math.isfinite(v) else v for v in row])
        n += 1
    buf = stream.getvalue().encode()
    if name.endswith('.gz'):
        buf = gzip.compress(buf, compresslevel=6, mtime=0)
    (OUT/name).write_bytes(buf)
    print(name, n, flush=True)


def solar(t, lat, lon):
    return horizontal(*sun_equatorial(t), t, lat, lon)


def sail():
    files = ['E1_corrected', 'E2_corrected', 'E1_selected', 'SAIL_PD_VI',
             'SAIL_solarIncoming', 'SAIL_solarOutgoing']
    with ExitStack() as stack:
        streams = [stack.enter_context((CACHE/(f+'.txt')).open()) for f in files]
        for rows in zip(*streams, strict=True):
            fields = [r.replace('"', '').split() for r in rows]
            if any(row[:2] != fields[0][:2] for row in fields):
                raise ValueError('inconsistent clock')
            t = datetime.fromisoformat(' '.join(fields[0][:2])).replace(tzinfo=timezone.utc)
            e1, e2, selected, vi, inc, out = [[float(v) if v != 'NA' else math.nan
                                               for v in row[2:]] for row in fields]
            lon, lat = inc[1:]
            if not (math.isfinite(lat) and math.isfinite(lon)):
                continue
            if math.isfinite(selected[0]) and not math.isclose(selected[0], e1[0], abs_tol=.001):
                raise ValueError(t)
            h, az = solar(t, lat, lon)
            if -12 <= h <= 12:
                yield (t.isoformat()[:19], round(lat, 6), round(lon, 6), round(h, 5), round(az, 4),
                       *[round(v, 5) for v in (inc[0], out[0], vi[0], *e1[:2], *e2[:2])],
                       e1[-1], int(math.isfinite(selected[0])))


def magnetic(sources):
    values = {}
    for name in sources:
        if not name.startswith('BOU-'):
            continue
        with (CACHE/name).open() as f:
            for line in f:
                if not line.startswith('20'):
                    continue
                value = float(line.split()[3])
                if abs(value) < 99990:
                    values[datetime.fromisoformat(line[:19]).replace(tzinfo=timezone.utc)] = value
    return values


def colorado(sources, archived):
    field = magnetic(sources)
    clock = timedelta(minutes=1)
    for d in days():
        name = d.strftime('tbl%y%j.dat')
        if not sources[name]['sha256']:
            continue
        raw = archived[name] if name in archived else (CACHE/name).read_bytes()
        header, coords, *rows = raw.splitlines()
        if b'Table Mountain' not in header:
            raise ValueError(name)
        lat, lon = map(float, coords.split()[:2])
        for row in rows:
            v = row.split()
            if not v or 5 <= int(v[4]) < 21:
                continue
            if len(v) != 48 or [int(x) for x in v[:4]] != [d.year, d.timetuple().tm_yday, d.month, d.day]:
                raise ValueError((name, row))
            end = datetime(d.year, d.month, d.day, int(v[4]), int(v[5]), tzinfo=timezone.utc)
            t = end - clock/2
            h, az = solar(t, lat, lon)
            if not (-12 <= h <= 12 and az > 180 and 2022 <= (t-timedelta(hours=7)).year <= 2024):
                continue
            def channel(i):
                return float(v[i]) if int(v[i+1]) == 0 and float(v[i]) != -9999.9 else None
            yield (end.isoformat()[:19], lat, lon, round(h, 5), round(az, 4),
                   *[channel(i) for i in [8, 12, 14, 28, 30, 38, 40, 42, 46]],
                   field.get(end-clock), field.get(end))


def spectra():
    regional = {}
    with (CACHE/'gin.txt').open() as f:
        for line in f:
            if line.startswith('2014'):
                xyz = list(map(float, line.split()[3:6]))
                if max(map(abs, xyz)) < 99990:
                    minute = datetime.fromisoformat(line[:19]).replace(tzinfo=timezone.utc)
                    regional[minute] = round(math.hypot(*xyz), 5)
    for site in ('CSSP', 'DRL'):
        with (CACHE/(site+'_spectra.csv')).open() as f:
            times = next(f).strip().rstrip(',').split(',')
            session, sun, moon, fraction, *rows = np.loadtxt(f, delimiter=',')
        assert len(rows) == 561 and len(times) == len(sun)
        for i, t in enumerate(times):
            # Reject isolated observations when determining whether the Sun is setting.
            prev = i > 0 and session[i-1] == session[i]
            nxt = i+1 < len(times) and session[i+1] == session[i]
            direction = int(np.sign(sun[i+int(nxt)]-sun[i-int(prev)]))
            dt = datetime.strptime(t, '%d-%b-%Y %H:%M:%S').replace(tzinfo=timezone.utc) + timedelta(hours=4)
            h = solar(dt, *((41.6646, -77.8125) if site == 'CSSP' else (39.95, -75.19)))[0]
            if min(abs(sun[i]), abs(h)) <= 12:
                m = (dt+timedelta(seconds=30)).replace(second=0)
                yield [site, t, dt.isoformat()[:19], int(session[i]), round(h, 6), sun[i], direction, moon[i], fraction[i],
                       regional.get(m-timedelta(minutes=1)), regional.get(m),
                       *[r[i] for r in rows]]


def lines():
    path = str(CACHE/'UVES_ident.tar.Z')
    for name in subprocess.check_output(['tar', 'tf', path], text=True).splitlines():
        if name.endswith('.dat'):
            raw = subprocess.check_output(['tar', 'xOf', path, name], text=True)
            for row in raw.splitlines()[3:]:
                if row.strip() and row.split()[0].isdigit():
                    seq, wave, intensity, width, flux = row.split()
                    yield [name, seq, round(float(wave)/10, 7), intensity, round(float(width)/10, 7), flux]


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    archived = {k: v for k, v in old_sources() if k.startswith('tbl')}
    sources = {}
    for key, url in urls():
        path = CACHE/key
        buf = path.read_bytes() if path.exists() else b''
        sources[key] = dict(url=url, sha256=hashlib.sha256(buf).hexdigest() if buf else None, size=len(buf))
        if key.endswith('.json'):
            meta = json.loads(buf)
            for item in meta['files']:
                if hashlib.md5((CACHE/item['name']).read_bytes()).hexdigest() != item['computed_md5']:
                    raise ValueError(item['name'])
            sources[key]['doi'] = meta['doi']
    for d in days():
        name = d.strftime('tbl%y%j.dat')
        if name in archived:
            url = f'https://gml.noaa.gov/aftp/data/radiation/surfrad/tbl/{d.year}/{name}'
            sources[name] = dict(url=url, sha256=hashlib.sha256(archived[name]).hexdigest(), size=len(archived[name]))
    (OUT/'sources.json').write_text(json.dumps(sources, sort_keys=True, indent=2)+'\n')
    save('sail.csv.gz', 'utc lat lon h az in_Wm2 out_Wm2 visibility_m E1_Vm sd1 E2_Vm sd2 ocean selected', sail())
    save('uves.csv', 'file seq nm INT FWHM_nm FLUX', lines())
    save('spectra.csv.gz', 'site time_source utc session h h_source trend moon_h moon_fraction FRD0_nT FRD1_nT ' +
         ' '.join(map(str, range(280, 841))), spectra())
    save('table_mountain.csv.gz', 'utc_end lat lon h az ghi dni diffuse uvb par T_C RH wind pressure F0_nT F1_nT',
         colorado(sources, archived))


if __name__ == '__main__':
    main()

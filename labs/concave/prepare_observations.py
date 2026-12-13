"""Rebuild compact input tables from pinned observation and ephemeris downloads."""
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
from pathlib import Path

import numpy as np

from .acquire_fields import CACHE, requests
from .lunar_check import C, lines

TARGET = Path("data/concave_observations")
REFLECTORS = np.array([  # Murphy et al., Icarus 211, Table 4. DE421 PA in metres.
    [1591967.923, 690698.118, 21003.312],
    [1114292.387, -781299.33, 1076058.31],
    [1652689.795, -520999.212, -109731.020],
    [1554679.329, 98094.120, 765004.914],
    [1339364.890, 801870.780, 756358.447],
]) / 1000


def checked(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Incorrect source {path}")
    return path


def save(name, table):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(table)
    (TARGET / name).write_bytes(gzip.compress(buf.getvalue().encode(), mtime=0))


def laser_inputs():
    return lines("APOLLO_2006_2020.np", "adbb3e0dde9a7fe6c6b65bdc514bd6fb050ce47843e4df9e9ee2080189b4b46c")


def laser_time(row):
    return datetime(int(row[2:6]), *(int(row[i:i+2]) for i in [6, 8, 10, 12]),
                    int(row[14:23]) // 10**7, tzinfo=timezone.utc)


def laser():
    from skyfield.api import load, load_file, PlanetaryConstants, wgs84
    from importlib.util import find_spec
    de = checked(Path(find_spec("skyfield_data").origin).parent / "data" / 'de421.bsp',
                 "a20a7139da04cbc462454634918e9a9ca69127044e2cc9d4f9c16e238d2deedc")
    eph = load_file(str(de))
    pc = PlanetaryConstants()
    pc.read_text(checked(CACHE / "moon.tf", "78732477b96f9863e7b0d65bcee3c22b8707ca5ed0db56d1173319cb2e8c7993").open("rb"))
    pc.read_binary(checked(CACHE / "moon.bpc", "656f90616403d75a75f0cd6c8830fc5b44f8cb4facb5ccb8915e752b397520cf").open("rb"))
    frame = pc.build_frame_named('MOON_PA_DE421')
    station = eph['earth'] + wgs84.latlon(32.7804, -105.8204, elevation_m=2786.55)
    records = laser_inputs()
    t = load.timescale(builtin=True).from_datetimes([laser_time(r) for r in records])
    t = t + np.array([int(r[14:23]) % 10**7 for r in records]) / (86400 * 1e7)
    offsets = REFLECTORS[[int(r[37]) for r in records]]
    origin = station.at(t).position.km
    # Inertial Cartesian coordinates at emission, reflection, reception.
    outward = 1.28
    for _ in range(4):
        bounce = t + outward / 86400
        target = eph['moon'].at(bounce).position.km + np.einsum('ijk,ki->jk', frame.rotation_at(bounce), offsets)
        outward = np.linalg.norm(target - origin, axis=0) / C
    back = outward
    for _ in range(4):
        receiver = station.at(bounce + back / 86400).position.km
        back = np.linalg.norm(receiver - target, axis=0) / C
    save("de421.csv.gz", [["utc", "reflector", "out_s", "back_s"]] + [
        [r[2:23], r[37], f"{a:.12f}", f"{b:.12f}"] for r, a, b in zip(records, outward, back, strict=True)])


def spectra():
    import openpyxl
    book = openpyxl.load_workbook(checked(CACHE / 'spectra_si.xlsx',
        '072926344b5a4771f53f38074ba8bb57e6a53381bd97a21520a16909cac44105'), read_only=True, data_only=True)
    table = [["weather", "index", *range(360, 781)]]
    for sky, count in (("sunny", 165), ("cloudy", 124)):
        values = list(book[sky + "360_780"].values)
        if len(values) != count * 6 or not all(len(row) == 421 for row in values):
            raise ValueError('Unexpected dimensions')
        for i, row in enumerate(values[::6]):
            table.append([sky, i, *row])
    save('zenith.csv.gz', table)


def fields():
    inventory = {}
    table = [["utc", "F_nT", "E_east", "E_north", "seconds"]]
    series = {}
    for path, url in requests():
        data = path.read_bytes()
        inventory[path.name] = dict(url=url, sha256=hashlib.sha256(data).hexdigest())
        magnetic = path.name.endswith('-b.txt')
        for line in data.decode().splitlines():
            if not line.startswith('20'):
                continue
            stamp = line[:16].replace(' ', 'T')
            row = series.setdefault(stamp, ["", []])
            x, y = map(float, line.split()[3:5])
            if magnetic and abs(x) < 99990:
                row[0] = x
            elif not magnetic and max(abs(x), abs(y)) < 99990:
                row[1].append((x,y))
    for stamp, (b, e) in sorted(series.items()):
        table.append([stamp, b, *(np.mean(e, axis=0) if e else ["", ""]), len(e)])
    save('bou.csv.gz', table)
    (TARGET / "fields.json").write_text(json.dumps(inventory, indent=2) + "\n")


if __name__ == "__main__":
    laser()
    spectra()
    fields()
    digests = {p.name: hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest()
               for p in sorted(TARGET.glob("*.csv.gz"))}
    (TARGET / 'hashes.json').write_text(json.dumps(digests, indent=2) + '\n')

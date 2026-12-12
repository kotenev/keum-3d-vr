"""Deterministic portable field kit. No observations are included."""

import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .weather import KEYS

ASSETS = Path("mkdocs/assets")
BOOK = Path("mkdocs/models/instruments.md")
PDF = Path("output/pdf/measurement-manual.pdf")
KIT = ASSETS / "measurement-kit.zip"


def contents():
    with ZipFile(ASSETS / "returnmap-kit.zip") as z:
        files = {k: z.read(k) for k in z.namelist() if k not in ("README.md", "SHA256SUMS")}
    files["weather.py"] = Path(__file__).with_name("weather.py").read_bytes()
    files["weather.csv"] = (",".join(KEYS) + "\n").encode()
    files["extras.zip"] = (ASSETS / "bench-kit-2026-12-12.zip").read_bytes()
    files["manual.pdf"] = PDF.read_bytes()
    files["README.txt"] = (
        "Начните с manual.pdf. Для печати используйте A4, масштаб 100 %.\n"
        "Для кюветы используйте tank.pdf, recipe.csv, mask.step или mask.stl.\n"
        "Для проектора, встречных углов и WR-28 распакуйте extras.zip в отдельную папку.\n"
        "Шаблоны пустые. В папке demo только синтетические данные для проверки программ.\n"
        "Откройте терминал в папке manual.pdf. Инструкции на страницах 13 и 14.\n"
    ).encode()
    files["session.csv"] = (
        b"utc,operator,site,run,channel,device_ids,calibration,temperature_C,raw_file,reading,unit,bound,accepted,reason\n"
    )
    files["demo/weather.csv"] = (
        files["weather.csv"]
        + b"2026-01-01T10:00:00Z,DEMO,100,100,0.1,A,B,100,20,50,98.8,19.4,50,0.1,0.2,3,0.3\n"
    )
    files["demo/field.csv"] = (
        files["field.csv"]
        + "".join(
            f"2026-01-01T10:{i * 5:02d}:00Z,DEMO,{('A,B' if i % 2 == 0 else 'B,A')},100,100,0.1,1.000270,1.000268,0.1,0.1\n"
            for i in range(6)
        ).encode()
    )
    import csv

    rows = list(csv.DictReader(files["rays.csv"].decode().splitlines()))
    files["demo/spots.csv"] = (
        files["spots.csv"]
        + "".join(
            f"D{i},DEMO,{r['entry_mm']},{r['water_screen_mm']},{r['ideal_screen_mm']},0.3\n"
            for i in range(1, 4)
            for r in rows
        ).encode()
    )
    rows = list(csv.DictReader(files["recipe.csv"].decode().splitlines()))
    files["demo/profile.csv"] = (
        files["profile.csv"]
        + "".join(
            f"D{i},DEMO,{r['depth_mm']},{r['index_589']},20\n"
            for i in range(1, 4)
            for r in reversed(rows)
        ).encode()
    )
    files["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(v).hexdigest()}  {k}\n" for k, v in sorted(files.items())
    ).encode()
    return files


if __name__ == "__main__":
    files = contents()
    (ASSETS / PDF.name).write_bytes(files["manual.pdf"])
    with ZipFile(KIT, "w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(ZipInfo(name, (2026, 12, 12, 0, 0, 0)), data, compress_type=ZIP_DEFLATED)
    with ZipFile(KIT) as z:
        if sorted(z.namelist()) != sorted(files) or any(z.read(k) != v for k, v in files.items()):
            raise ValueError("Archive mismatch")

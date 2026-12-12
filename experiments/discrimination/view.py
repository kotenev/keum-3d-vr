"""Generate an offline reader from recorded diagnostics with no browser-side fitting."""
import csv
import json
from pathlib import Path
from experiments.persistent import read
from . import ROOT, ozone
from .collect import FOLDER

OUTPUT = Path("mkdocs/assets/discrimination-2026-12-12.html")


def render():
    with ozone.CSV.open() as stream:
        days = [[float(v) for v in list(row.values())[1:5]] for row in csv.DictReader(stream)]
    ozone_data = read("ozone.json", ROOT)
    data = dict(days=days, switches=ozone_data["switches"], effects=ozone_data["factorial"],
                window=read("window.json", ROOT), flip=read("flip.json", ROOT), solar=read("scores.json", FOLDER),
                twilight=read("twilight.json", ROOT), joint=read("joint.json", ROOT))
    return Path(__file__).with_name("viewer.html").read_text().replace(
        "/*RESULTS*/", json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    OUTPUT.write_text(render())

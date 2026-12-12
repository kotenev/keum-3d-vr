"""Pack only the printable material, portable field tool and manufacturing data."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from experiments.persistent import sha

from . import ROOT
from .sun import ASSETS

ZIP = ASSETS / "bench-kit-2026-12-12.zip"
DOC = Path("mkdocs/models/bench-2026-12-12.md")
PDF = ASSETS / "bench-2026-12-12.pdf"
FILES = [
    "bench.html",
    PDF.name,
    "bench-plan.csv",
    "bench-sun.csv",
    "bench-wave.csv",
    "bench-vna.csv",
    "stability-swap.csv",
    "reciprocal-template.csv",
]


def contents():
    items = {name: (ASSETS / name).read_bytes() for name in FILES}
    items.update(
        {
            "cad/" + p.name: p.read_bytes()
            for p in sorted((ROOT / "cad").iterdir())
            if p.is_file() and not p.name.startswith(".")
        }
    )
    notes = DOC.read_text().split("## Численные проверки")[0].replace("../assets/", "")
    notes = notes.replace("[Скачать комплект](bench-kit-2026-12-12.zip) · ", "")
    items["README.md"] = notes.encode()
    items["SHA256.txt"] = "".join(f"{sha(v)}  {k}\n" for k, v in items.items()).encode()
    return items


def write():
    with ZipFile(ZIP, "x") as z:
        for name, raw in contents().items():
            z.writestr(ZipInfo(name, (2026, 12, 12, 0, 0, 0)), raw, compress_type=ZIP_DEFLATED)
    check()


def check():
    with ZipFile(ZIP) as z:
        expected = contents()
        if z.namelist() != list(expected) or any(z.read(k) != v for k, v in expected.items()):
            raise ValueError("Check kit against source")


if __name__ == "__main__":
    write()

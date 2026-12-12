"""Bundle the fixture and standalone measurement tools. Never bundle observations."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import ASSETS, ROOT
from .iofiles import sha

DOC = Path("mkdocs/models/returnmap-2026-12-12.md")
CODE = Path("experiments/returnmap")
KIT = ASSETS / "returnmap-kit.zip"


def contents():
    files = {p.name: p.read_bytes() for p in (ROOT / "fixture").glob("*") if p.is_file()}
    for name in ("tank.pdf", "recipe.csv", "rays.csv", "profile.csv", "spots.csv", "field.csv"):
        files[name] = (ASSETS / ("returnmap-" + name)).read_bytes()
    for module in ("__init__", "iofiles", "readout", "field", "tank"):
        files[f"returnmap/{module}.py"] = (CODE / (module + ".py")).read_bytes()
    doc = DOC.read_text()
    files["README.md"] = (
        "# Оптический опыт\n\n" + doc[doc.index("## Сборка") : doc.index("## Радиозонды")]
    ).encode()
    files["SHA256SUMS"] = "".join(
        f"{sha(data)}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    return files


def check():
    expected = contents()
    with ZipFile(KIT) as z:
        if sorted(z.namelist()) != sorted(expected) or any(
            z.read(name) != data for name, data in expected.items()
        ):
            raise ValueError("Invalid kit")


if __name__ == "__main__":
    with ZipFile(KIT, "w") as archive:
        for name, data in sorted(contents().items()):
            archive.writestr(ZipInfo(name, (2026, 12, 12, 0, 0, 0)), data, compress_type=ZIP_DEFLATED)
    check()

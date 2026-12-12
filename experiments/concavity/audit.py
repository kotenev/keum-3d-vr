"""Re-read raw files without the scientific parser and invoke the Lean integer audit."""
from decimal import Decimal
import argparse
from pathlib import Path
import subprocess
import zipfile
from .acquire import RAW, design, sha


def export(path):
    def tenths(value):
        x = 10*Decimal(value)
        if int(x) != x:
            raise ValueError(value)
        return str(int(x))
    with zipfile.ZipFile(RAW) as arc, path.open("w") as f:
        for name in design()["sources"]:
            lines = arc.read(name).decode("ascii").splitlines()[2:]
            if len(lines) != 1440:
                raise ValueError(name)
            for i, line in enumerate(lines):
                cols = line.split()
                if int(cols[4])*60+int(cols[5]) != i:
                    raise ValueError(name)
                print(*(tenths(cols[k]) for k in (8, 14, 12)), cols[9], cols[15], cols[13], file=f)


def audit(lean):
    folder = Path("build/geometry-lean")
    folder.mkdir(exist_ok=True, parents=True)
    data = folder/"raw.txt"
    export(data)
    source = Path("experiments/lean/Orbit.lean")
    version = subprocess.check_output([lean, "--version"], text=True).strip()
    out = subprocess.check_output([lean, "--run", source, data], text=True)
    if "sorryAx" in out or "blocks=" not in out:
        raise ValueError(out)
    print(version, sha(source.read_bytes()), sha(data.read_bytes()), out, sep="\n", end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lean", default="lean")
    audit(parser.parse_args().lean)

"""Generate an offline climate explorer from the finest seasonal maps."""
import argparse
import base64
import json
from pathlib import Path
import numpy as np
from . import ROOT, read

OUTPUT = Path("mkdocs/assets/horizons-2026-12-12.html")


def render():
    with np.load(ROOT/"season_72.npz") as data:
        fields = np.concatenate((data["monthly"], data["observed"][..., None]), axis=3)
        # North up, centre on the Greenwich meridian.
        values = np.roll(fields[:, ::-1], 72, axis=2)
        buf = np.rint(values*100).astype("<i2").tobytes()
        args = dict(maps=base64.b64encode(buf).decode(),
                    curves=data["series"][:, 0].round(5).T.tolist(),
                    errors=read("season_72.json")["rmse_K"])
    return Path(__file__).with_name("viewer.html").read_text().replace("__DATA__", json.dumps(args))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    with parser.parse_args().output.open("x") as f:
        f.write(render())

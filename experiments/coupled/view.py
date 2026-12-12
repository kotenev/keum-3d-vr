"""Small offline browser for archived planet fields. No interpolation between cells."""
import json
from pathlib import Path
import numpy as np
from . import ROOT, pairs, tiles, read, sha

OUTPUT = Path("mkdocs/assets/coupled-2026-12-12.html")


def render():
    cases = {}
    for key in pairs.CASES:
        path = ROOT/"planet"/(key+".npz")
        info = read(f"planet/{key}.json")
        if sha(path.read_bytes()) != info["sha256"]:
            raise ValueError(key)
        with np.load(path) as a:
            ozone = (tiles.DZ @ tiles.REF["O3"] - a["ozone_m2"])/1.e19
            cloud = np.einsum("tzij,z->tij", a["water"][:, :2].sum(1), tiles.MASS)
            fields = (a["sw_ground"], a["olr"], ozone, cloud, a["electrons_m2"]/1.e16,
                      np.hypot(a["u"][:, 0], a["v"][:, 0]))
            cases[key] = dict(dt=info["dt"], n=info["n"], frames=np.stack(fields).round(7).tolist(),
                              profile=(a["n_O3"]/1.e18).round(6).tolist())
    data = dict(cases=cases, edges=(tiles.Z/1000).tolist())
    return Path(__file__).with_name("viewer.html").read_text().replace(
        "/*FIELDS*/null", json.dumps(data, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    OUTPUT.write_text(render())

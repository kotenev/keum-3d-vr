"""Generate the offline seasonal comparison and numerical checks."""

import json
from pathlib import Path

from experiments.persistent import read

from . import ROOT

OUTPUT = Path("mkdocs/assets/equilibrium-2026-12-12.html")
PAGE = Path("experiments/equilibrium/reader.html")


def render():
    data = {name: read(name + ".json", ROOT) for name in ("comparison", "pulse", "shadows", "guide")}
    data["trials"] = [
        {
            k: v[k]
            for k in (
                "kind",
                "hours",
                "path",
                "pair",
                "ozone_end",
                "ozone_l1",
                "cloud_l1",
                "toa_aligned",
            )
        }
        for v in read("resolution.json", ROOT)["metrics"]
    ]
    return PAGE.read_text().replace(
        "DATA_HERE", json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    )


if __name__ == "__main__":
    with OUTPUT.open("x") as f:
        f.write(render())

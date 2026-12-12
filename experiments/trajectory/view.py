"""Bundle the 48-step series as a single offline chart with all 22 columns."""
import base64
import json
from pathlib import Path
import numpy as np
from experiments.persistent.run import DU, NAMES
from . import ROOT

OUTPUT = Path("mkdocs/assets/trajectory-2026-12-12.html")


def render():
    with np.load(ROOT/"m48/steps.npz") as data:
        columns = data["columns"]
    columns[:, :, NAMES.index("O3")] /= DU
    packed = np.ascontiguousarray(columns.transpose(2, 1, 0), dtype="<f8")
    page = Path(__file__).with_name("viewer.html").read_text()
    return page.replace("__GASES__", json.dumps(NAMES)).replace("__COLUMNS__", base64.b64encode(packed).decode())


if __name__ == "__main__":
    with OUTPUT.open("x") as f:
        f.write(render())

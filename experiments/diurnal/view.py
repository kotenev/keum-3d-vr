"""Generate offline maps of paired fields and their global trajectories."""
import base64
import json
from pathlib import Path
import numpy as np
from . import ROOT
from .suite import KINDS, RUNS

OUTPUT = Path("mkdocs/assets/diurnal-2026-12-12.html")
CASES = {
    "t768": "Январь · 112,5 с", "t96": "Январь · 900 с", "daily": "Усреднённое Солнце",
    "humid_768": "Влажный импульс", "humid_clear_768": "Импульс без оптики облаков",
    "summer": "Июнь", "h12": "Январь · 12 × 24", "joint": "Совместное уточнение",
    "week": "Семь суток",
}


def render():
    pairs = []
    for key, title in CASES.items():
        opt = RUNS[key]
        n, days = opt.get("n", 4), opt.get("days", 1)
        fields = []
        for kind in KINDS:
            with np.load(ROOT/key/kind/"result.npz") as a:
                maps = a["maps"]
                step = len(maps)//(84 if days == 7 else 48)
                m = maps[step-1::step].copy()
                m[:, 1] /= 1.e16
                m[:, 2] *= 1361.
                m[:, 3] *= 1.e3
                fields.append(np.concatenate([m, (m @ a["weights"])[..., None]], axis=2))
        # Subtract at source precision before quantizing the three independent panels.
        packed = np.array([fields[0]-fields[1], *fields], dtype="<f4")
        pairs.append(dict(title=title, n=n, hours=days*24, count=len(m),
                          data=base64.b64encode(packed.tobytes()).decode("ascii")))
    return Path(__file__).with_name("viewer.html").read_text().replace(
        "/*PACK*/", json.dumps(pairs, ensure_ascii=False))


if __name__ == "__main__":
    OUTPUT.write_text(render())

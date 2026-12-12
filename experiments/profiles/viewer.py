"""Generate the self-contained comparison viewer with rounded values for plotting."""
from pathlib import Path
import json
from .audit import ROOT, PLAN, load, read_years, tables


def render():
    scores = load(ROOT/"report.json")["profiles"]["scores"]
    selected = set(load(PLAN)["previous_2025"])
    profiles = []
    for r, (name, values) in zip(read_years((2025, 2026)), tables(), strict=True):
        if r.name != name:
            raise ValueError(name)
        profiles.append(dict(id=name.split("_")[0].upper(), date=r.name.split("_",1)[1][:10].replace("_","-"),
            old=name in selected, error=scores[name]["l1"], z=r.x[:,0].round(4).tolist(),
            y=(values.T/1e10).round(5).tolist()))
    template = Path(__file__).with_name("viewer.html").read_text()
    return template.replace("/*DATA*/[]", json.dumps(profiles, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    path = Path("mkdocs/assets/ozone-profiles-2026-12-12.html")
    path.write_text(render())

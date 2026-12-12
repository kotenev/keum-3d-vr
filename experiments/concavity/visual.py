"""Build the offline viewer from measured ratios and out-of-sample residuals."""
import csv
import json
from pathlib import Path
from .acquire import ROOT


def data():
    with (ROOT/"blocks.csv").open() as f:
        cloud = [[r["site"], *[float(r[k]) for k in ("exterior","observed","upper")]]
                 for r in csv.DictReader(f)]
    scores = json.loads((ROOT/"holdout/scores.json").read_bytes())
    return json.dumps([cloud, dict(scores["sites"], all=scores["all"])], separators=(",",":"))


if __name__ == "__main__":
    template = Path(__file__).with_name("viewer.html").read_text()
    target = Path("mkdocs/assets/concavity-2026-12-12.html")
    target.write_text(template.replace("/*DATA*/null", data()))

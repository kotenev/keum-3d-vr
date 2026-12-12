"""Generate offline review materials without filling in any human judgement."""
import csv
import json
from pathlib import Path
import random

from web_support.xr_evidence import SCENARIOS
from .ozone.holdout import FOLDER, flight, predict

DEST = Path("data/review_2026-12-12/operator")
QUEUE = Path("data/external_review_followup_2026-12-11/images/review_queue.json")


def write_csv(name, headings, records):
    with (DEST/name).open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(headings)
        writer.writerows(records)


def packet():
    DEST.mkdir(parents=True, exist_ok=True)
    records = json.loads(QUEUE.read_bytes())["records"]
    write_csv("images.csv", ["image_id", "filename", "expected_sha256", "source_status",
                             "observed_concept_ids", "evidence", "reviewer", "date"],
              ([r["image_id"], r["filename"], r["source_sha256"], r["source_acquisition_status"],
                "", "", "", ""] for r in records))
    write_csv("quest-pro.csv", ["scene", "scenario", "status", "observations", "capture",
                                "headset", "firmware", "browser", "operator", "date"],
              ([scene, case, "not_recorded", "", "", "", "", "", "", ""]
               for scene in ["atlas", "knowledge"] for case in SCENARIOS))
    holdout = json.loads((FOLDER/"holdout.json").read_bytes())
    state = json.loads((FOLDER.parent/"column_2.5.json").read_bytes())["fields"]
    cards, key = [], {}
    rng = random.Random(20261212)
    assignments = ["A", "B"]*6
    rng.shuffle(assignments)
    for name, label in zip(sorted(holdout["test"]), assignments):
        row = flight(FOLDER/name, state)
        key[name] = label
        curves = [row["base"], predict(row, holdout["fits"]["seasonal"])]
        if label == "A":
            curves.reverse()
        points = [[round(z, 3), round(y/1e20, 5), round(a/1e20, 5), round(b/1e20, 5)]
                  for z, y, a, b in zip(row["z"], row["obs"], *curves)]
        cards.append(dict(name=name, date=row["day"][:10], points=points))
    template = Path(__file__).with_name("review_template.html").read_text()
    with (DEST/"profiles.html").open("x") as f:
        f.write(template.replace("/*DATA*/[]", json.dumps(cards, separators=(",", ":"))))
    with (DEST.parent/"seasonal-key.json").open("x") as f:
        json.dump(key, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    packet()

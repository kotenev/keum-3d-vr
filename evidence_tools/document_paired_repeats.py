"""Build descriptive figures from the unchanged, registered six-block audit."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path


def build(audit_path, destination):
    audit_path, destination = Path(audit_path), Path(destination)
    if destination.exists():
        raise ValueError("Use a new figure directory; retained figures are not overwritten")
    audit = json.loads(audit_path.read_bytes())
    if audit["status"] != "complete_six_blocks_audited" or len(audit["blocks"]) != 6:
        raise ValueError("A complete original registered audit is required")
    rows = []
    for block in audit["blocks"]:
        for arm in ("baseline", "candidate"):
            attempts = [row for row in block["attempts"] if row["arm"] == arm]
            if len(attempts) != 5 or any(row["status"] != "completed" for row in attempts):
                raise ValueError("Incomplete block cannot be plotted as a complete paired comparison")
            total = {field: sum(row[field] for row in attempts)
                     for field in ("case_count", "raw_completed", "raw_exact", "pipeline_exact")}
            rows.append({"block": block["block"], "arm": arm, **total,
                         "raw_errors": total["raw_completed"] - total["raw_exact"],
                         "pipeline_errors": total["case_count"] - total["pipeline_exact"]})
    destination.mkdir(parents=True)
    with (destination / "blocks.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.3), constrained_layout=True)
    for axis, field, title in zip(axes, ("raw_errors", "pipeline_errors"),
                                  ("Raw model errors (215 responses per block)",
                                   "Pipeline errors (216 cases per block)")):
        for arm, offset, color, label in (("baseline", -.18, "#576e96", "v10"),
                                          ("candidate", .18, "#168c83", "Original v11")):
            selected = [row for row in rows if row["arm"] == arm]
            bars = axis.bar([row["block"] + offset for row in selected],
                            [row[field] for row in selected], width=.34, color=color, label=label)
            axis.bar_label(bars, padding=3)
        axis.set(title=title, xlabel="Registered block", ylabel="Incorrect cases", xticks=range(1, 7))
        axis.set_ylim(0, max(row[field] for row in rows) + 4)
        axis.spines[["right", "top"]].set_visible(False)
        axis.grid(axis="y", alpha=.2)
        axis.set_axisbelow(True)
        axis.legend(frameon=False)
    fig.suptitle("Six paired blocks: retained inference from 8 December 2026")
    fig.savefig(destination / "paired-repeat-errors.png", dpi=180)
    fig.savefig(destination / "paired-repeat-errors.svg", metadata={"Date": None})
    plt.close(fig)
    manifest = {"schema": "keum.paired-block-figures.v1",
                "input_sha256": hashlib.sha256(audit_path.read_bytes()).hexdigest(),
                "generator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "new_model_inference": False, "significance_testing_performed": False,
                "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted(destination.iterdir())}}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.audit, args.output), indent=2))


if __name__ == "__main__":
    main()

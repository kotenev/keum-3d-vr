"""Measure cancellation and vertical profile change without rebinning the outputs."""
import argparse
from . import ROOT, margins, save
from .audit import field, columns, read, metrics
from experiments.ozone.analyze import profile_change


def report():
    design = margins.design()
    if read("margins.json") != design:
        raise ValueError("Stale marginal design")
    rows = [read(f"project_{i}.json")["fields"] for i in range(2, 8)]
    base = rows[1]

    def change(row):
        return dict(relative_loss=float(columns(row)["loss"] / columns(base)["loss"] - 1),
                    **profile_change(base, row))

    changes = {}
    for axis, levels in zip(design["up"]["upstream"]["axes"], design["changes"], strict=True):
        row = field("margin_" + "-".join(map(str, levels)), design)
        if row["levels"] != levels:
            raise ValueError(axis)
        changes[axis] = change(row)
    together = change(rows[2])
    return dict(margins=changes, joint=together,
                interaction_relative=together["relative_loss"] - sum(
                    v["relative_loss"] for v in changes.values()),
                native_profile=[profile_change(a, b) for a, b in zip(rows, rows[1:])],
                levels_2_to_6=metrics(rows[:5]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    result = report()
    if parser.parse_args().record:
        save(ROOT / "sensitivity.json", result)
    elif result != read("sensitivity.json"):
        raise ValueError("Sensitivity report changed")
    print(result["margins"], result["interaction_relative"])

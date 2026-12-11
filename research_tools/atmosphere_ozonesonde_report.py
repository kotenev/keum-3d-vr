"""Supplemental coordinate audit and figures for the fixed NOAA ozone pilot.

Native-resolution metadata are acquired after the l100 pilot and never select
or replace soundings. Only a bounded prefix is retained and labelled as such.
Figures read completed comparison evidence; no chemistry is rerun or refitted.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.request import Request, urlopen

from . import atmosphere_ozonesonde as pilot

NATIVE_BASE = "https://gml.noaa.gov/aftp/data/ozwv/Ozonesonde/Boulder%2C%20Colorado/Native%20Resolution%20(60s,%207s,%201s)/"
PREFIX_BYTES = 10000


def native_names():
    return ["_".join(name.split("_")[:4]) + "_fleout.dat" for name in pilot.FILES]


def audit(directory):
    directory = Path(directory)
    target = directory / "native-header-audit"
    plan_path = target / "plan.json"
    sources = [{"l100_filename": original, "native_filename": native, "url": NATIVE_BASE + native}
               for original, native in zip(pilot.FILES, native_names())]
    if not plan_path.exists():
        pilot.write_new(plan_path, {"created_at_utc": datetime.now(timezone.utc).isoformat(),
            "registration": "Supplemental metadata inspection after initial ozone comparison; not a new held-out source selection",
            "prefix_bytes": PREFIX_BYTES, "sources": sources})
    plan = json.loads(plan_path.read_bytes())
    if plan["sources"] != sources or plan["prefix_bytes"] != PREFIX_BYTES:
        raise ValueError("native metadata source inventory changed")
    receipt_path = target / "receipt.json"
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_bytes())
        if receipt["plan_sha256"] != pilot.sha(plan_path.read_bytes()):
            raise ValueError("native header acquisition plan changed")
        for item in receipt["sources"]:
            raw = (target / item["prefix_filename"]).read_bytes()
            if pilot.sha(raw) != item["sha256"] or len(raw) != item["bytes"]:
                raise ValueError("retained native header prefix changed")
            metadata = {line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
                        for line in raw.decode("utf-8-sig").splitlines() if "=" in line}
            if (item["altitude_data_source"] != metadata["Altitude data source"] or
                    item["pressure_data_source"] != metadata["Pressure data source"]):
                raise ValueError("coordinate metadata disagrees with retained native header")
        return receipt
    rows = []
    for source in sources:
        with urlopen(Request(source["url"], headers={"User-Agent": "KEUM NOAA source metadata audit"}), timeout=30) as response:
            raw = response.read(PREFIX_BYTES)
            resolved_url = response.url
        lines = raw.decode("utf-8-sig").splitlines()
        metadata = {line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip()
                    for line in lines if "=" in line}
        profile = pilot.parse_l100((directory / "raw" / source["l100_filename"]).read_bytes())
        native_stamp = datetime.strptime(metadata["Date [GMT]"] + " " + metadata["Time [GMT]"],
                                         "%d-%m-%Y %H:%M:%S").replace(tzinfo=timezone.utc)
        if (native_stamp.isoformat() != profile["launch_time_utc"] or
                metadata["Flight number"] != profile["metadata"]["Flight Number"]):
            raise ValueError("native metadata does not identify the same sounding")
        prefix_filename = source["native_filename"] + ".prefix.txt"
        row = {**source, "resolved_url": resolved_url, "prefix_filename": prefix_filename,
               "retained_content": "First 10000 bytes only, not a full native-resolution data file",
               "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
               **pilot.write_new(target / prefix_filename, raw),
               "launch_time_utc": native_stamp.isoformat(),
               "altitude_data_source": metadata["Altitude data source"],
               "pressure_data_source": metadata["Pressure data source"],
               "altitude_anchoring": metadata.get("Geo alt anchoring method"),
               "native_turn_altitude_km": float(metadata["Turn altitude (km)"])}
        rows.append(row)
    receipt = {"plan_sha256": pilot.sha(plan_path.read_bytes()), "sources": rows,
               "l100_comparison_replaced": False,
               "interpretation": "These headers identify geopotential/GPS input type. A physically matched observation operator still needs a declared coordinate transformation and bin-response treatment."}
    pilot.write_new(receipt_path, receipt)
    return receipt


def render(directory):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    directory = Path(directory)
    pilot.verify(directory)
    report = json.loads((directory / "report.json").read_bytes())
    rows = [r for r in report["profiles"] if r["status"] == "compared"]
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), sharex=True, sharey=True)
    for ax, row in zip(axes.flat, rows):
        result = row["comparison"]["final"]
        bins = result["bins"]
        height, obs, mod = [], [], []
        previous_upper = None
        for b in bins:
            if previous_upper is not None and b["lower_m"] > previous_upper:
                height.append(None); obs.append(None); mod.append(None)
            height.append(b["altitude_m"] / 1000)
            obs.append(b["observed_m3"] / 1e18)
            mod.append(b["model_m3"] / 1e18)
            previous_upper = b["upper_m"]
        ax.plot(obs, height, color="#1267a3", lw=1.6, label="NOAA 100-m bin averages")
        ax.plot(mod, height, color="#c85b13", lw=1.7, label="Archived AFGL-based run")
        ax.set_title(row["profile"]["launch_time_utc"][:10], loc="left", weight="bold")
        ax.text(.98, .04, f"Column bias: {result['normalized_mean_bias']:+.1%}\nProfile L1: {result['normalized_L1_profile_difference']:.1%}",
                transform=ax.transAxes, ha="right", va="bottom", fontsize=10,
                bbox={"facecolor": "white", "edgecolor": "#ccd2d9", "alpha": .95})
        ax.grid(alpha=.22)
        ax.set_xlabel("Ozone number density (10¹⁸ molecules m⁻³)")
        ax.set_ylabel("Reported altitude (km)")
    axes[0, 0].legend(loc="upper right", fontsize=9)
    fig.suptitle("Real ozone observations expose profile mismatch", fontsize=17, weight="bold", y=.985)
    fig.text(.5, .94, "Boulder, 2020 · fixed calendar sample · prior archived model · no parameter fitting", ha="center", fontsize=11)
    fig.text(.5, .015, "Reported-altitude alignment proxy; geopotential/geometric datum and meteorology are not matched.\nPartial columns use only shared supported bins. This is not a validation of the atmospheric model or Earth geometry.",
             ha="center", fontsize=9, color="#374151")
    fig.tight_layout(rect=(0, .06, 1, .925))
    target = directory / "figures"
    target.mkdir(exist_ok=True)
    for suffix in ("png", "svg"):
        fig.savefig(target / ("ozone-observations." + suffix), dpi=160, bbox_inches="tight")
    plt.close(fig)
    return {"figures": [str(target / ("ozone-observations." + suffix)) for suffix in ("png", "svg")],
            "new_solver_calls": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("audit", "render"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(globals()[args.command](args.directory), indent=2))


if __name__ == "__main__":
    main()

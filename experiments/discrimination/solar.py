"""Frozen out-of-year tests of projection residuals and direct-light cutoff."""
import csv
from datetime import datetime
import io
import zipfile
import numpy as np
from astronomy.ephemeris import horizontal, sun_equatorial
from experiments.concavity.geometry import records
from experiments.persistent import read, save
from experiments.seasonal import geometry
from research_tools.atmosphere_surfrad import parse_surfrad
from .collect import FOLDER, frozen


def as_csv(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def score(rows, plan):
    if int(plan["intervals"].split()[0]) != geometry.DRAWS or plan["seed"] != 20261212:
        raise ValueError("Bootstrap size mismatch")
    tr = geometry.load(2024)
    d = {k: np.array([r[k] for r in rows]) for k in ("site", "ghi", "dhi", "dni", "exterior")}
    dates = np.array([r["utc"][:10] for r in rows])
    quarters = np.array([(int(s[5:7])-1)//3+1 for s in dates])
    if set(d["site"]) != set(plan["site_q"]) or not all(t.startswith("2022-") for t in dates):
        raise ValueError("Unexpected sites or dates")
    cross = np.empty(len(rows))
    for site, q in plan["site_q"].items():
        mask = d["site"] == site
        cross[mask] = geometry.calibrated(tr, d, q)[0][mask]
    pred = dict(inverse=cross, quadratic=geometry.calibrated(tr, d, 0., quadratic=True)[0],
                fixed=geometry.calibrated(tr, d, plan["fixed_q"])[0], affine=geometry.calibrated(tr, d, 0.)[0])
    errors = {k: abs(v-(d["ghi"]-d["dhi"])) for k, v in pred.items()}
    difference = errors["inverse"]-errors["quadratic"]
    gap = abs(cross-pred["quadratic"])
    for i, row in enumerate(rows):
        row.update({name: values[i] for name, values in pred.items()})
    return dict(blocks=len(rows), mae={k: v.mean() for k, v in errors.items()},
                primary=geometry.contrast(dates, difference),
                vs_affine=geometry.contrast(dates, errors["inverse"]-errors["affine"]),
                gap_percentiles=np.percentile(gap, [50, 95, 100]).tolist(),
                by_site={s: difference[d["site"] == s].mean() for s in sorted(set(d["site"]))},
                by_quarter={str(k): difference[quarters == k].mean() for k in range(1,5)},
                drop_site={s: difference[d["site"] != s].mean() for s in sorted(set(d["site"]))})


def adjacent(day, lat, lon, threshold):
    """Pairs of complete consecutive minutes, independent of global and diffuse channels."""
    def altitude(instant):
        t = datetime.fromisoformat(instant)
        return horizontal(*sun_equatorial(t), t, lat, lon)[0]
    prev = None
    for r in day:
        direct = r["values"]["direct_n"]
        a, b = [r["time"][k] for k in ("start_utc", "end_utc")]
        if (r["qc"]["direct_n"] != 0 or direct is None or direct < threshold
                or (datetime.fromisoformat(b)-datetime.fromisoformat(a)).total_seconds() != 60):
            prev = None
            continue
        if prev is not None and prev[1] == a:
            yield dict(start=prev[0], end=b, dni_min=min(prev[2], direct),
                       max_altitude=max(prev[3], prev[4], altitude(b)), line=prev[5])
        prev = (a, b, direct, altitude(a), altitude(b), r["source_line"])


def horizon(plan, folder):
    hashes = read("sources.json", folder)
    rows = []
    with zipfile.ZipFile(folder/"surfrad.zip") as arc:
        for name, src in plan["sources"].items():
            data = parse_surfrad(arc.read(name), source_uri=src["url"], expected_sha256=hashes[name])
            lat, lon = (data["station"][k] for k in ("latitude_deg_north", "longitude_deg_east"))
            if len(data["records"]) != 1440:
                raise ValueError(name)
            options = {"outside": 0., "fixed": plan["fixed_q"], "refit": plan["site_q"][src["site"]]}
            # The maximum endpoint elevation in the pair determines whether
            # all three endpoints are below the model cutoff.
            limit = np.degrees(np.arcsin(max(options.values())))
            for pair in adjacent(data["records"], lat, lon, min(plan["dni_thresholds"])):
                if pair["max_altitude"] < limit:
                    rows.append(dict(file=name, site=src["site"], date=src["date"], **pair, **options))
    report = []
    for key in ("outside", "fixed", "refit"):
        for margin in plan["angle_allowance_deg"]:
            for dni in plan["dni_thresholds"]:
                selected = [r for r in rows if r["dni_min"] >= dni
                            and r["max_altitude"]+margin < np.degrees(np.arcsin(r[key]))]
                report.append(dict(model=key, margin=margin, minimum=dni, pairs=len(selected),
                              site_days=len({r["file"] for r in selected}), sites=len({r["site"] for r in selected}),
                              dates=len({r["date"] for r in selected})))
    return report, rows


def results(folder=FOLDER):
    plan = frozen(folder)
    blocks = list(records(plan, folder))
    summary = score(blocks, plan)
    summary["horizon"], pairs = horizon(plan, folder)
    return summary, {"blocks.csv": as_csv(blocks), "pairs.csv": as_csv(pairs)}


if __name__ == "__main__":
    summary, files = results()
    for name, text in files.items():
        with (FOLDER/name).open("x") as stream:
            stream.write(text)
    save(FOLDER/"scores.json", summary)

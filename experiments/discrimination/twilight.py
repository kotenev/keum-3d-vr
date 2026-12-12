"""Exploratory robustness check using stronger time, channel and duration controls."""
from datetime import datetime, timedelta
from math import asin, degrees
import zipfile
from astronomy.ephemeris import horizontal, sun_equatorial
from experiments.concavity import holdout
from experiments.diurnal import observations
from experiments.persistent import save, read
from research_tools.atmosphere_surfrad import parse_surfrad
from . import ROOT
from .collect import FOLDER, frozen
from .solar import as_csv

ARCHIVES = {2022: FOLDER, 2023: observations.FOLDER, 2025: holdout.FOLDER}


def scan(year, plan):
    folder = holdout.ROOT if year == 2024 else ARCHIVES[year]
    sources = read("design.json" if year in (2024, 2025) else "plan.json", folder)["sources"]
    hashes = read("sources.json", folder)
    rows = []
    with zipfile.ZipFile(folder/"surfrad.zip") as arc:
        if sorted(sources) != sorted(arc.namelist()):
            raise ValueError("Unexpected archive")
        for name, src in sources.items():
            parsed = parse_surfrad(arc.read(name), source_uri=src["url"], expected_sha256=hashes[name])
            site = src["site"]
            lat, lon = (parsed["station"][k] for k in ("latitude_deg_north", "longitude_deg_east"))
            day = parsed["records"]
            if day[0]["time"]["end_utc"][:10] != src["date"]:
                raise ValueError(name)
            if len(day) != 1440:
                # The previous archive explicitly retains a one-record station-day.
                if (name, len(day)) != ("tbl25074.dat", 1):
                    raise ValueError(name)
                continue
            window = []
            best = None
            for r in day:
                if (any(r["qc"][k] or r["values"][k] is None for k in plan["channels"])
                        or r["values"]["direct_n"] < 100):
                    window = []
                    continue
                window = window[-2:]+[r]
                if len(window) < 3:
                    continue
                a = datetime.fromisoformat(window[0]["time"]["start_utc"])
                b = datetime.fromisoformat(r["time"]["end_utc"])
                if (b-a).total_seconds() != 180:
                    continue
                # Take the least favourable of NOAA's midpoints and our
                # geometric endpoints even with the clock shifted by ±60 s.
                alt = max(90.-v["solar_zenith_deg_at_midpoint"] for v in window)
                if best and alt >= best["upper_deg"]:
                    continue
                for m in range(-1, 5):
                    t = a+timedelta(minutes=m)
                    alt = max(alt, horizontal(*sun_equatorial(t), t, lat, lon)[0])
                if best is None or alt < best["upper_deg"]:
                    best = dict(site=site, file=name, date=src["date"], start=a.isoformat(),
                                minimum_dni=min(v["values"]["direct_n"] for v in window),
                                line=window[0]["source_line"], upper_deg=alt,
                                fixed_deg=degrees(asin(plan["fixed_q"])),
                                refit_deg=degrees(asin(plan["site_q"][site])))
            if best:
                rows.append(best)
    return rows


def results():
    plan = frozen()
    summary, all_rows = {}, []
    for year in ARCHIVES:
        rows = scan(year, plan)
        all_rows.extend(rows)
        report = {"eligible": len(rows)}
        for margin in (0., .5, 1., 1.5, 2.):
            for law in ("outside", "fixed", "refit"):
                conflicts = [r for r in rows if r["upper_deg"]+margin < r.get(law+"_deg", 0.)]
                report[f"{law}_{margin}"] = dict(site_days=len(conflicts),
                    dates=len({r["date"] for r in conflicts}), sites=len({r["site"] for r in conflicts}))
        summary[str(year)] = report
    return summary, as_csv(all_rows)


if __name__ == "__main__":
    summary, csv = results()
    save(ROOT/"twilight.json", summary)
    with (ROOT/"twilight.csv").open("x") as f:
        f.write(csv)

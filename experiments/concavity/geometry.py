"""Simultaneous solar measurements and interval exclusion of internal light sources."""
from collections import Counter, defaultdict
from datetime import datetime
import csv
from itertools import product
import json
import math
from pathlib import Path
import zipfile
import argparse

import numpy as np
from astronomy.ephemeris import horizontal, sun_equatorial
from research_tools.atmosphere_surfrad import parse_surfrad
from .acquire import ROOT, RAW, PLAN, design, save, sha

OFFSETS = np.array(list(product([-1., 1.], repeat=3)))


def bound(q):
    """Source lies within q observer radii of the centre."""
    if not 0 <= q <= 1:
        raise ValueError(q)
    return math.sqrt((1-q)*(1+q))


def measurement(g, d, n, plan):
    a, b = plan["allowed_offset_wm2"], plan["allowed_relative"]
    diff, dn = 2*a+b*(abs(g)+abs(d)), a+b*abs(n)
    if n <= dn:
        raise ValueError("Unbounded ratio")
    slack = math.sin(math.radians(plan["angle_slack_deg"]))
    corners = [(g-d+i*diff)/(n+j*dn) for i, j in product([-1, 1], repeat=2)]
    return (g-d)/n, min(corners)-slack, max(corners)+slack


def records(plan, folder=ROOT):
    hashes = json.loads((folder/"sources.json").read_bytes())
    with zipfile.ZipFile(folder/RAW.name) as arc:
        if sorted(arc.namelist()) != sorted(plan["sources"]) or hashes.keys() != plan["sources"].keys():
            raise ValueError("Incomplete corpus")
        for name, src in plan["sources"].items():
            data = parse_surfrad(arc.read(name), source_uri=src["url"], expected_sha256=hashes[name])
            lat, lon = (data["station"][k] for k in ("latitude_deg_north", "longitude_deg_east"))
            day = data["records"]
            if (folder == ROOT and len(day) != 1440) or day[0]["time"]["end_utc"][:10] != src["date"]:
                raise ValueError(name)
            width = plan["block_minutes"]
            for i in range(0, len(day), width):
                block = day[i:i+width]
                if len(block) < plan["min_valid_per_block"]:
                    continue
                times = [datetime.fromisoformat(r["time"]["midpoint_utc"]) for r in block]
                if (times[-1]-times[0]).total_seconds() != 60*(width-1):
                    continue
                if any(r["qc"][k] != plan["qc"] or r["values"][k] is None
                       for k in plan["channels"] for r in block):
                    continue
                values = np.array([[r["values"][k] for k in plan["channels"]] for r in block])
                g, d, n = values.mean(axis=0)
                if (values[:, 2].min() < plan["min_direct"] or
                        np.ptp(values[:, 2]) > n*plan["max_relative_range_direct"]):
                    continue
                s, low, high = measurement(g, d, n, plan)
                alt = [horizontal(*sun_equatorial(t), t, lat, lon)[0] for t in times]
                # Weight by direct irradiance, as for the measured ratio of sums.
                out = np.average(np.sin(np.radians(alt)), weights=values[:, 2])
                yield dict(site=src["site"], utc=times[width//2].isoformat(), lat=lat, lon=lon,
                           file=name, first_line=block[0]["source_line"], ghi=g, dhi=d, dni=n,
                           observed=s, lower=low, upper=high, exterior=out)


def test_ball(u, low, high, depth=13, cap=25000):
    """Outer bounds via enclosing spheres. The open unit ball excludes coincident sources."""
    centers = np.zeros((1, 3))
    half = 1.
    guard = 1.e-10
    for level in range(depth+1):
        radius = math.sqrt(3)*half
        norm = np.linalg.norm(centers, axis=1)
        delta = u[None, :, :]-centers[:, None, :]
        dist = np.linalg.norm(delta, axis=2)
        cosine = np.einsum("ijk,jk->ij", delta, u)/np.maximum(dist, 1e-30)
        witness = (norm < 1-guard) & np.all((low+guard < cosine) & (cosine < high-guard), axis=1)
        if witness.any():
            return "witness", centers[witness][0].tolist()
        # At a site outside the enclosing sphere all rays subtend at most asin(r/d).
        cone = np.arcsin(np.minimum(1, radius/np.maximum(dist, 1e-30)))
        angle = np.arccos(np.clip(cosine, -1, 1))
        lo = np.cos(np.minimum(math.pi, angle+cone))
        hi = np.cos(np.maximum(0, angle-cone))
        possible = ((dist <= radius+guard) | ((lo <= high+guard) & (hi >= low-guard)))
        keep = (norm <= 1+radius+guard) & np.all(possible, axis=1)
        if not keep.any():
            return "excluded", None
        if level == depth or 8*keep.sum() > cap:
            return "unresolved", None
        half *= .5
        centers = (centers[keep, None, :]+half*OFFSETS).reshape(-1, 3)


def simultaneous(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["utc"]].append(row)
    for utc, group in sorted(groups.items()):
        if len(group) < 4:
            continue
        lat, lon = [np.radians([r[k] for r in group]) for k in ("lat", "lon")]
        u = np.column_stack((np.cos(lat)*np.cos(lon), np.cos(lat)*np.sin(lon), np.sin(lat)))
        result = dict(utc=utc, sites=" ".join(r["site"] for r in group))
        for mode, margin in (("stress", None), ("tight", .02)):
            s, low, high, ext = (np.array([r[k] for r in group])
                                 for k in ("observed", "lower", "upper", "exterior"))
            if margin:
                low, high = s-margin, s+margin
            status, point = test_ball(u, low, high)
            result[mode] = status
            result[mode+"_xyz"] = json.dumps(point)
            result[mode+"_outside"] = bool(np.any((ext < low) | (ext > high)))
        yield result


def summarize(rows, minimum, upper_air):
    s, low, high, ext, dni = (np.array([r[k] for r in rows])
                              for k in ("observed", "lower", "upper", "exterior", "dni"))
    delta = abs(s-np.clip(s, minimum, 1))
    return dict(blocks=len(rows), below_orbit=int(sum(high < minimum)), above_one=int(sum(low > 1)),
                below_atmosphere_limit=int(sum(high < upper_air)),
                max_required_q=float(bound(np.clip(high.min(), 0, 1))),
                orbit_min_mae=float(delta.mean()), orbit_min_mae_W_m2=float((dni*delta).mean()),
                exterior_mae=float(abs(s-ext).mean()), exterior_mae_W_m2=float((dni*abs(s-ext)).mean()),
                exterior_outside=int(sum((ext < low) | (ext > high))))


def write_csv(path, rows):
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run(folder):
    plan = json.loads(PLAN.read_bytes())
    if plan != design():
        raise ValueError("Design drift")
    radius = plan["radius_km"]
    r = radius-plan["observer_km"]
    limit = bound(radius*plan["orbit_ratio"]/r)
    atmosphere = bound((radius-plan["atmosphere_km"])/r)
    rows = list(records(plan))
    folder.mkdir(exist_ok=True, parents=True)
    write_csv(folder/"blocks.csv", rows)
    groups = list(simultaneous(rows))
    write_csv(folder/"groups.csv", groups)
    stats = {}
    for mode in ("stress", "tight"):
        stats[mode] = dict(Counter(g[mode] for g in groups),
                           exterior_outside=sum(g[mode+"_outside"] for g in groups),
                           excluded_exterior_ok=sum(g[mode]=="excluded" and not g[mode+"_outside"] for g in groups))
    summary = dict(source_hash=sha(RAW.read_bytes()), design_hash=sha(PLAN.read_bytes()),
                   minimum=limit, degrees=math.degrees(math.asin(limit)), atmosphere_minimum=atmosphere,
                   all=summarize(rows, limit, atmosphere), simultaneous=len(groups), comparisons=stats)
    for key in ("site", "date"):
        parts = defaultdict(list)
        for row in rows:
            parts[row["site"] if key == "site" else row["utc"][:10]].append(row)
        summary[key] = {k: summarize(v, limit, atmosphere) for k, v in parts.items()}
    save(folder/"geometry.json", summary)
    print(summary["all"], len(groups), stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    run(parser.parse_args().folder)

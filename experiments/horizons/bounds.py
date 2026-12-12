"""One-sided conditional bounds on source radius from observed positive direct irradiance."""
from pathlib import Path
import argparse
import numpy as np
from . import ROOT, read, save


def upper_q(altitude, allowance):
    # tan(apparent elevation) = (sin(altitude) - q) / cos(altitude)
    h = np.deg2rad(altitude)
    return float(np.sin(h)+np.cos(h)*np.tan(np.deg2rad(allowance/60)))


def report():
    record = read("optics.json")
    results = []
    for threshold in (20, 50):
        for allowance in (50, 75, 100):
            sites = {}
            for r in record["survey"]["rows"]:
                if r["dni"] < threshold:
                    continue
                q = upper_q(r["exterior"], allowance)
                site = r["file"][:3]
                if site not in sites or q < sites[site]["max_q"]:
                    sites[site] = dict(max_q=q, exposure=r)
            limits = sorted(r["max_q"] for r in sites.values())
            results.append(dict(min_DNI=threshold, arcmin=allowance, sites=sites,
                        incompatible=sum(v < record["q"] for v in limits),
                        bound=limits[0], drop_one_site=limits[1],
                        minimum_contrast=limits[0]**-2 if limits[0] > 0 else None))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    save(parser.parse_args().folder/"bounds.json", report())

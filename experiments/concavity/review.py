"""Generate a masked channel comparison for a second reviewer. Never issues an approval."""
import csv
import random

from .acquire import ROOT, sha, save
from .geometry import write_csv


def comparison(rows, reference, unit):
    groups = {}
    for r in rows:
        key = r["utc"][:10] if unit == "date" else r["site"]
        diff = abs(float(r["curved"])-float(r["observed"]))-abs(float(r[reference])-float(r["observed"]))
        groups.setdefault(key, []).append(diff*float(r["dni"]))
    total = sum(map(sum, groups.values()))
    n = len(rows)
    loo = [(total-sum(part))/(n-len(part)) for part in groups.values()]
    return dict(curved_minus_control_W_m2=total/n, omit_one_range=[min(loo), max(loo)],
                groups=len(groups), wins=sum(sum(p)<0 for p in groups.values()))


def run(folder):
    path = ROOT/"holdout/blocks.csv"
    with path.open() as f:
        rows = list(csv.DictReader(f))
    keys = ["curved","affine","offset","quadratic","exterior"]
    # Deterministic labels permit later decoding. Give only the masked files to a reviewer.
    random.Random(int(sha(path.read_bytes()), 16)).shuffle(keys)
    code = dict(zip("ABCDE", keys))
    folder.mkdir(exist_ok=True, parents=True)
    mask = folder/"masked.csv"
    write_csv(mask, [dict(site=r["site"], utc=r["utc"], GHI=r["ghi"], DHI=r["dhi"], DNI=r["dni"],
                          **{k: r[key] for k, key in code.items()}) for r in rows])
    write_csv(folder/"blank.csv", [dict(model=k, mae_W_m2="", ratio_mae="", observations="",
              method="", reviewer="", date="", comments="") for k in code])
    summary = {unit: {key: comparison(rows, key, unit) for key in keys if key != "curved"}
               for unit in ("date","site")}
    save(folder/"key.json", dict(reviewed=False, labels=code, masked_sha256=sha(mask.read_bytes()),
                                  source_sha256=sha(path.read_bytes()), sensitivity=summary))


if __name__ == "__main__":
    run(ROOT/"review")

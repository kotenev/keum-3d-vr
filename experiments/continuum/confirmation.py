"""One out-of-sequence prediction and a finer grid after passing L=3..6."""
import argparse
import json
from pathlib import Path
from . import projection, ROOT, sha, save
from .joint import bind
from experiments.ozone.analyze import columns,sequence

PLAN = ROOT/"confirmation.json"


def design():
    values = [columns(json.loads((ROOT/f"project_{i}.json").read_bytes())["fields"])["loss"]
              for i in [3,4,5,6]]
    audit = sequence([3,4,5,6],values)
    if not audit["passed"]:
        raise ArithmeticError(audit["reason"])
    # Forecast the unseen level using the last measured exponent, before solving it.
    p = audit["orders"][-1]
    y = audit["values_m2"]
    forecast = y[-1]+(y[-1]-y[-2])*(6**(-p)-7**(-p))/(5**(-p)-6**(-p))
    return dict(projection.design(),levels=[3,4,5,6,7],new_levels=[7],
                forecast_m2=forecast,confirmation_code=sha(Path(__file__).read_bytes()),
                changed="Keep L=3..6 and test all L=3..7 against unchanged gate. No further window selection.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers",type=int,default=10)
    parser.add_argument("--folder",type=Path,default=ROOT)
    args=parser.parse_args()
    if not PLAN.exists():
        save(PLAN,design())
    bind(projection.run,design=design,PLAN=PLAN)(7,args.workers,args.folder)

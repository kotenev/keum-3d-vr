"""One additional resolution after inconsistent observed orders on L=2..5."""
from pathlib import Path
import argparse
import json
from . import projection, ROOT, sha, save
from .joint import bind

PLAN = ROOT/"extension.json"


def design():
    plan = projection.design()
    if plan!=json.loads(projection.PLAN.read_bytes()):
        raise ValueError("Upstream changed")
    return dict(plan,levels=[3,4,5,6],new_levels=[6],upstream_plan=sha(projection.PLAN.read_bytes()),
                extension_code=sha(Path(__file__).read_bytes()),
                changed="Exploratory refinement after p=0.80 and 1.53. Report 2..5, 2..6 and 3..6. No threshold changes.")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,default=ROOT)
    parser.add_argument("--workers",type=int,default=10)
    args = parser.parse_args()
    if not PLAN.exists():
        save(PLAN,design())
    bind(projection.run,design=design,PLAN=PLAN)(6,args.workers,args.folder)

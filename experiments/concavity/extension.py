"""Exploratory extension after an unstable first triplet. Keep all original results."""
from pathlib import Path
from . import hybrid
from .acquire import ROOT, save, sha

PLAN = ROOT/"extension.json"


def plan():
    return dict(levels=[4,5,6,7,8], new_level=8, source=sha(Path(hybrid.__file__).read_bytes()),
                status="Exploratory. The original 3 through 7 sequence must also be reported.",
                reason="The first two triplets gave p=0.81 and 2.00. Test a new finest level and all consecutive triplets after removing only the coarsest grid.")


if __name__ == "__main__":
    save(PLAN, plan())
    hybrid.run((ROOT/"angles", 8))

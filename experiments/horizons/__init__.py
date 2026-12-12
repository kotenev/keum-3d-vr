"""New experiments, with immutable input archives."""
import json
from pathlib import Path
from experiments.profiles.collect import save, sha

ROOT = Path("data/horizons_2026-12-12")


def read(name):
    return json.loads((ROOT / name).read_bytes())

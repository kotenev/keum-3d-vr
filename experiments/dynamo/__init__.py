"""Experimental electrodynamic, multiscale and wave calculations."""
import json
from pathlib import Path
from experiments.profiles.collect import save, sha

ROOT = Path("data/dynamo_2026-12-12")


def read(name, folder=ROOT):
    return json.loads((folder/name).read_bytes())

"""Experimental coupled atmosphere. Keep the continuum archive immutable."""
from pathlib import Path
import json

from experiments.profiles.collect import sha, save

ROOT = Path("data/coupled_2026-12-12")


def read(name):
    return json.loads((ROOT / name).read_bytes())

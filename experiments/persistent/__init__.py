"""Continuous evolution of all species of the repository neutral mechanism."""
from pathlib import Path
import json
from experiments.profiles.collect import sha, save

ROOT = Path("data/persistent_2026-12-12")


def read(name, folder=ROOT):
    return json.loads((folder/name).read_bytes())

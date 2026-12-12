"""Offline byte checks for a completed run, with optional independent data replay."""
import argparse
import json
from pathlib import Path
import tempfile
from .acquire import ROOT, sha, save
from . import geometry, holdout, impact, refraction, report, review, trajectory

INVENTORY = ROOT/"manifest.json"


def inventory():
    source = Path(__file__).parent
    paths = [p for p in ROOT.rglob("*") if p.is_file() and p != INVENTORY and not p.name.startswith(".")]
    paths.extend(p.relative_to(Path.cwd()) for p in source.resolve().iterdir() if p.suffix in (".py", ".mjs", ".html"))
    paths.extend(map(Path, ["experiments/lean/Orbit.lean", "experiments/lean/Medium.lean",
                            "experiments/test_concavity.py","mkdocs/assets/concavity-2026-12-12.html"]))
    return {str(p): sha(p.read_bytes()) for p in sorted(paths)}


def verify(replay=False):
    expected = json.loads(INVENTORY.read_bytes())
    for name, digest in expected.items():
        if sha(Path(name).read_bytes()) != digest:
            raise ValueError(f"Checksum mismatch: {name}")
    if json.loads((ROOT/"numerics.json").read_bytes()) != report.report():
        raise ValueError("Numerical audit changed")
    if replay:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            geometry.run(out)
            trajectory.run(out)
            holdout.evaluate(out/"holdout")
            impact.run(out)
            refraction.run(out)
            review.run(out/"review")
            files = [p for p in out.rglob("*") if p.is_file()]
            for p in files:
                if p.read_bytes() != (ROOT/p.relative_to(out)).read_bytes():
                    raise ValueError(f"Replay differs at {p.name}. Check numerical library versions.")
            print("Replayed", len(files), "files")
    print("Verified", len(expected), "files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    if args.record:
        save(INVENTORY, inventory())
    verify(args.replay)

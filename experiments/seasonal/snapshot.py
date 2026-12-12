"""Copy an immutable, verified generation while the next day is being computed."""
import argparse
from pathlib import Path
from experiments.persistent import read, save, sha
from .direct import resume


def capture(source, dest):
    cfg = read("config.json", source)
    info = read("latest.json", source)
    name = info["state"]
    raw = (source/name).read_bytes()
    if sha(raw) != info["sha256"]:
        raise ValueError("Slot changed during snapshot")
    dest.mkdir(parents=True, exist_ok=False)
    save(dest/"config.json", cfg)
    for i in range(info.get("blocks", 0)):
        block = f"daily-{i:04d}.npy"
        (dest/block).write_bytes((source/block).read_bytes())
    (dest/name).write_bytes(raw)
    save(dest/"latest.json", info)
    failed = source/"failure.json"
    if failed.exists():
        save(dest/"failure.json", read(failed.name, source))
    _, count, rows = resume(dest, cfg)
    print(dest, count, len(rows), rows[-1][0, 0])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("dest", type=Path)
    opt = cli.parse_args()
    for kind in ("inverse", "outside"):
        capture(opt.source/kind, opt.dest/kind)

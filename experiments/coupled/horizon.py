"""Recompute the original diagonal after independent initial-rate angular probes."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from experiments.continuum import joint
from . import column, ordinates, ROOT, sha, save, read


def design():
    return dict(column.design(), rule="SW mu=s^2, Gauss in s with L+6 nodes per hemisphere. "
                "LW remains L+2. Keep the original wavelength, height, time grids.",
                test="Report both full 2..6 and primary 3..6. Select no new windows.",
                probe=sha((ROOT/"ordinates.json").read_bytes()),
                method=sha(Path(ordinates.__file__).read_bytes()), driver=sha(Path(__file__).read_bytes()))


def run(task):
    folder, level, workers = task
    kernel = ordinates.transport("quadratic")

    def refined(tau, scatter, ray, source, mu, emission, albedo, order, threads):
        return kernel(tau, scatter, ray, source, mu, emission, albedo, order+4, threads)

    class Spectrum(column.light.Spectrum):
        short = joint.bind(column.light.Spectrum.short, solve=refined)

    def store(path, result):
        result["lw_angles"] = result["angles"]
        result["angles"] += 8
        save(path, result)

    execute = joint.bind(column.run, design=design, read=lambda _: read("horizon.json"),
                         light=SimpleNamespace(Spectrum=Spectrum), save=store)
    execute((folder, level, workers))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"horizon")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if not (ROOT/"horizon.json").exists():
        save(ROOT/"horizon.json", design())
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(args.folder, i, args.workers) for i in column.LEVELS[::-1]]))

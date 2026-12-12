"""Run one 140-layer ozone experiment with frozen or predicted photolysis."""
import argparse
from pathlib import Path

from .analyze import columns
from .campaign import model
from . import midpoint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", type=float, required=True, choices=[20, 10, 5, 2.5, 1.25])
    parser.add_argument("--scheme", choices=["frozen", "midpoint"], default="midpoint")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file")
    plan = midpoint.plan()
    params = plan["tasks"][f"mid_n{round(20/args.step)}"]
    result = midpoint.simulate(params, predict=args.scheme == "midpoint")
    model.require(plan == midpoint.plan(), "Implementation changed during run")
    metrics = {k: str(v) for k, v in columns(result).items()}
    model.write_new(args.output, dict(fields=result, sha256=model.canonical(result),
                                     composition_scheme=args.scheme, metrics_m2=metrics,
                                     observational_validation=False))
    print(metrics)


if __name__ == "__main__":
    main()

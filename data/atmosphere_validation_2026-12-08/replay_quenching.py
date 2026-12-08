"""Replay the archived failed transition against the checked-out chemistry code.

Run from the repository with its declared NumPy/SciPy requirements installed:
  python data/atmosphere_validation_2026-12-08/replay_quenching.py

The before-fix source is commit e126c7d8f149d8d86b6f68bd1ebc6f898dd592fe.
It rejects the archived input. The corrected continuation accepts it without
changing the physical reaction network or positivity threshold.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from labs.concave.advanced.chemistry import integrate_chemistry


def main():
    value = json.loads(Path(__file__).with_name("airglow-reproducer.json").read_text())
    result = integrate_chemistry(**value)
    diagnostics = result["diagnostics"]
    print(json.dumps({
        "scope": "Chemical replay of fixed archived n/T/J; radiation is not recalculated",
        "max_atom_or_charge_relative_error": diagnostics["max_conservation_relative_error"],
        "projection_absolute_m3": diagnostics["projection_absolute_m3"],
        "O1D_layer_6_m3": result["concentrations_m3"]["O1D"][6],
        "rejected_attempts": sum(max(0, len(layer.get("attempts", []))-1)
                                 for layer in diagnostics["layers"]),
    }, indent=2))


if __name__ == "__main__":
    main()

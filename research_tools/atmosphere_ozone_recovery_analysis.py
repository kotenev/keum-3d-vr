"""Run the frozen ozone report algorithm with one full payload in memory.

This changes only input retention. A separate function object uses the original
analyzer bytecode and globals with compact loaders; no module is monkey-patched.
Metrics are calculated from each complete payload before its large radiation
arrays are released. The archived variable-grid diagnostic stays unchanged;
the separately registered fixed-common-grid audit supplies the stronger check.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
from pathlib import Path
from types import FunctionType

from research_tools import atmosphere_ozone_resolved as campaign


def compact(result):
    metrics = campaign._metrics(result)
    return {"grid": {"z_edges_m": result["grid"]["z_edges_m"]},
            "concentrations_m3": result["concentrations_m3"],
            "initial_concentrations_m3": {"O3": result["initial_concentrations_m3"]["O3"]},
            "_computed_metrics": metrics}


def analyze(directory):
    old_cache = {}
    def compact_load(location, name):
        value = compact(campaign.load(location, name))
        gc.collect()
        return value
    def compact_upstream(level):
        if level not in old_cache:
            result, provenance = campaign.upstream(level)
            old_cache[level] = compact(result), provenance
            del result
            gc.collect()
        return old_cache[level]
    original = campaign.analyze
    analyzer = FunctionType(original.__code__, {**original.__globals__,
        "load": compact_load, "upstream": compact_upstream,
        "_metrics": lambda value: value["_computed_metrics"]},
        original.__name__, original.__defaults__, original.__closure__)
    analyzer.__kwdefaults__ = original.__kwdefaults__
    return analyzer(Path(directory))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    report = analyze(args.directory)
    target = args.directory / "report.json"
    if args.command == "analyze" and not target.exists():
        campaign.write(target, report)
    else:
        campaign.require(json.loads(target.read_bytes()) == report, "Stored frozen campaign report differs")
    if args.command == "analyze":
        receipt = {"schema": "keum.ozone-recovery-analysis.v1", "new_solver_calls": 0,
                   "analysis_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                   "frozen_campaign_source_sha256": hashlib.sha256(Path(campaign.__file__).read_bytes()).hexdigest(),
                   "report_file_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                   "original_analyzer_bytecode_reused": True, "module_globals_mutated": False,
                   "full_payloads_retained_simultaneously": 1,
                   "thresholds_and_diagnostic_formulas_changed": False,
                   "variable_common_grid_profile_is_not_a_fixed_norm": True}
        receipt_path = args.directory / "recovery-analysis.json"
        if receipt_path.exists():
            campaign.require(json.loads(receipt_path.read_bytes()) == receipt, "Saved analysis receipt differs")
        else:
            campaign.write(receipt_path, receipt)
    print(json.dumps({key: report[key] for key in ("status", "report_sha256",
                     "ozone_conditional_height_gate_passed", "ozone_supported_by_profile_and_controls",
                     "conditional_height_gate_all_metrics")}, indent=2))


if __name__ == "__main__":
    main()

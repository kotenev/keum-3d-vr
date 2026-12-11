"""Reproduce disclosed V4 boundaries, without changing any selection policy.

A zero verification exit means the recorded outcomes reproduced, including known
contract failures. --require-contract-pass returns 2 for those same failures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent
ROOT = DIRECTORY.parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "concept_engine"))

from research_tools import selector_explicit_constraints as candidate


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True,
                       allow_nan=False) + "\n").encode()


def digest(path):
    raw = Path(path).read_bytes()
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def bindings():
    paths = {Path(module.__file__).resolve() for module in list(sys.modules.values())
             if getattr(module, "__file__", None)}
    return {str(path.relative_to(ROOT)): digest(path)
            for path in sorted(paths)
            if path.is_relative_to(ROOT) and path.suffix == ".py"
            and path != Path(__file__).resolve()}


def execute(cases):
    rows = []
    for case in cases:
        ids, policy = candidate.apply_policy(case["context"], case["raw_selected_ids"])
        allowed = case.get("acceptable_selections")
        contract_pass = None if allowed is None else any(set(ids) == set(x) for x in allowed)
        rows.append({"case_id": case["case_id"], "actual_ids": ids,
                     "actual_policy": policy, "contract_pass": contract_pass,
                     "role": case["role"]})
    before_cases = [r for r in rows if r["role"] == "contract_counterexample"]
    controls = [r for r in rows if r["role"] == "positive_or_abstention_control"]
    return {"version": candidate.VERSION, "cases": rows,
            "summary": {"contract_counterexamples": len(before_cases),
                        "counterexamples_failing_contract": sum(r["contract_pass"] is False for r in before_cases),
                        "control_cases": len(controls),
                        "control_cases_passing": sum(r["contract_pass"] is True for r in controls),
                        "informational_scope_probes": sum(r["contract_pass"] is None for r in rows),
                        "selector_contract_acceptance": all(r["contract_pass"] is not False for r in rows)}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "verify"))
    parser.add_argument("--require-contract-pass", action="store_true")
    args = parser.parse_args(argv)
    before = bindings()
    inputs = json.loads((DIRECTORY / "inputs.json").read_bytes())
    actual = execute(inputs["cases"])
    after = bindings()
    if before != after:
        raise ValueError("Source module set or bytes changed during the probe")
    if args.action == "capture":
        with (DIRECTORY / "outputs.json").open("xb") as handle:
            handle.write(encoded(actual))
        review = {
            "schema": "keum.selector-v4-boundary-review.v1",
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_bindings": before,
            "artifact_bindings": {name: digest(DIRECTORY / name)
                                  for name in ("probe.py", "inputs.json", "outputs.json", "README.md")},
            "summary": actual["summary"],
            "scope": {"review_method": "ai_assisted_source_and_software_review",
                      "case_author_saw_source_and_prior_results": True,
                      "earlier_ad_hoc_probes_preceded_this_bundle": True,
                      "hidden_holdout": False, "human_review": False,
                      "fresh_model_calls": 0, "production_policy_promoted": False,
                      "policies_or_previous_artifacts_modified": False},
        }
        with (DIRECTORY / "review.json").open("xb") as handle:
            handle.write(encoded(review))
    else:
        review = json.loads((DIRECTORY / "review.json").read_bytes())
        for name, binding in review["artifact_bindings"].items():
            if digest(DIRECTORY / name) != binding:
                raise ValueError("Boundary review artifact changed: " + name)
        if before != review["source_bindings"]:
            raise ValueError("Executed source bindings differ from recorded V4")
        if actual != json.loads((DIRECTORY / "outputs.json").read_bytes()):
            raise ValueError("Recorded outcomes did not reproduce")
        if actual["summary"] != review["summary"]:
            raise ValueError("Recorded summary differs")
    print(json.dumps({"status": "recorded_outcomes_reproduced" if args.action == "verify" else "captured",
                      **actual["summary"], "scientific_validation": False,
                      "verification_success_does_not_mean_contract_success": True}, ensure_ascii=False))
    return 2 if args.require_contract_pass and not actual["summary"]["selector_contract_acceptance"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

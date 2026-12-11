"""Record or replay the independent operator review without atmospheric solves."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from fraction_oracle import run as run_oracle
import test_plot_table

CONTINUOUS = ROOT / "data/ozone_continuous_profile_2026-12-11"
FIXED = ROOT / "data/ozone_resolved_fixed_grid_audit_2026-12-11"
CAMPAIGN = ROOT / "data/ozone_resolved_2026-12-11"
R16_ATTEMPT = "attempts/r16_height/20261211T095235.377721Z-720b2f6d17ad4132b179ead5e20c1445/metadata.json"
R32_ATTEMPT = "attempts/r32_height/20261211T095235.344385Z-5a3685d3a23d4619af3c4dbe64bd1023/metadata.json"
TEST_MODULES = ["research_tools.test_independent_ozone_continuous_profile",
                "research_tools.test_independent_ozone_refinement_audit"]
OUTPUTS = {"fraction-oracle.json", "operator-tests.txt", "plot-table-tests.txt", "timing-review.json"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def inventory_and_timing():
    inputs = {}

    def bind(path):
        path = Path(path).resolve()
        require(path.is_file() and path.is_relative_to(ROOT), "Missing or external review input")
        raw = path.read_bytes()
        inputs[path.relative_to(ROOT).as_posix()] = sha(raw)
        return raw

    plans, seals = {}, {}
    for label, directory in (("continuous", CONTINUOUS), ("fixed76", FIXED)):
        plan_raw = bind(directory / "plan.json")
        plans[label] = json.loads(plan_raw)
        seals[label] = json.loads(bind(directory / "implementation.json"))
        require(seals[label]["plan_sha256"] == sha(plan_raw), "Sealed policy hash differs")
        for relative, digest in seals[label]["sources_sha256"].items():
            require(sha(bind(ROOT / relative)) == digest and
                    sha(bind(directory / "executed-sources" / relative)) == digest,
                    "Current or archived operator source differs from its seal")
    physical_plan = json.loads(bind(CAMPAIGN / "plan.json"))
    require(plans["continuous"]["campaign_plan_sha256"] == physical_plan["plan_sha256"],
            "The review audits a different physical campaign")
    previous_info = plans["fixed76"]["previous_registration"]
    previous_raw = bind(ROOT / previous_info["path"])
    previous = json.loads(previous_raw)
    require(sha(previous_raw) == previous_info["sha256"] and
            previous["definition"] == plans["fixed76"]["definition"] and
            previous["common_edges_m"] == plans["fixed76"]["common_edges_m"],
            "Fixed76 policy or common grid changed from its earlier registration")
    r16 = json.loads(bind(CAMPAIGN / R16_ATTEMPT))
    r32 = json.loads(bind(CAMPAIGN / R32_ATTEMPT))
    receipt = json.loads(bind(CAMPAIGN / "receipts/r16_height.json"))
    require(r16["task"] == "r16_height" and r32["task"] == "r32_height" and
            receipt["task"] == "r16_height" and
            r16["plan_sha256"] == r32["plan_sha256"] == receipt["plan_sha256"] == physical_plan["plan_sha256"],
            "Timing evidence belongs to a different task or plan")
    for module in TEST_MODULES:
        bind(ROOT / (module.replace(".", "/") + ".py"))
    for path in (Path(__file__), HERE / "fraction_oracle.py", HERE / "test_plot_table.py",
                 ROOT / "research_tools/plot_ozone_continuation.py"):
        bind(path)
    first_start = min(datetime.fromisoformat(r16["started_at_utc"]),
                      datetime.fromisoformat(r32["started_at_utc"]))
    completed = datetime.fromisoformat(receipt["completed_at_utc"])
    timing = {"time_zone": "UTC", "evidence_is_local_not_externally_authenticated": True,
        "known_r16_start_utc": r16["started_at_utc"], "known_r32_start_utc": r32["started_at_utc"],
        "known_first_fine_result_receipt": "receipts/r16_height.json",
        "known_first_fine_receipt_completed_at_utc": receipt["completed_at_utc"],
        "earlier_fixed76_definition_and_common_grid_preserved": True,
        "policies": {}}
    for label in plans:
        policy_time = datetime.fromisoformat(plans[label]["created_at_utc"])
        seal_time = datetime.fromisoformat(seals[label]["sealed_at_utc"])
        timing["policies"][label] = {
            "created_at_utc": plans[label]["created_at_utc"],
            "implementation_sealed_at_utc": seals[label]["sealed_at_utc"],
            "policy_before_known_fine_result_receipt": policy_time < completed,
            "implementation_before_known_fine_result_receipt": seal_time < completed,
            "policy_before_known_fine_run_start": policy_time < first_start,
            "implementation_before_known_fine_run_start": seal_time < first_start}
    timing["interpretation"] = (
        "Fixed76 was recorded before the retained fine-grid starts. Continuous L1 was recorded "
        "while r16/r32 were already running, before the first retained fine result receipt. "
        "Coarse results were known. These local hashes/timestamps do not establish independent "
        "blinding, external preregistration, or absence of intermediate inspection.")
    return inputs, timing


def test_ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        else:
            yield test.id()


def run_tests(suite):
    identifiers = sorted(test_ids(suite))
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    require(result.wasSuccessful(), stream.getvalue())
    return {"count": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
            "skipped": len(result.skipped), "test_ids": identifiers}, stream.getvalue().encode()


def evaluate():
    inputs, timing = inventory_and_timing()
    with patch("urllib.request.urlopen", side_effect=AssertionError("Network forbidden during operator review")):
        oracle = run_oracle()
        operators, operator_log = run_tests(unittest.defaultTestLoader.loadTestsFromNames(TEST_MODULES))
        plots, plot_log = run_tests(unittest.defaultTestLoader.loadTestsFromModule(test_plot_table))
    require(operators["count"] == 14 and plots["count"] == 4, "Expected review test inventory changed")
    require(inventory_and_timing() == (inputs, timing), "Inputs changed during review")
    results = {"fraction_oracle": oracle, "operator_tests": operators, "plot_table_tests": plots,
               "timing": timing, "new_solver_calls": 0, "observational_validation": False,
               "network_opener_blocked_during_evaluation": True}
    outputs = {"fraction-oracle.json": encoded(oracle), "operator-tests.txt": operator_log,
               "plot-table-tests.txt": plot_log, "timing-review.json": encoded(timing)}
    return inputs, results, outputs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("record", "verify"))
    args = parser.parse_args(argv)
    target = HERE / "receipt.json"
    if args.command == "record":
        require(not target.exists() and not any((HERE / name).exists() for name in OUTPUTS),
                "Preserve an existing review receipt and logs")
    inputs, results, outputs = evaluate()
    if args.command == "record":
        for name, raw in outputs.items():
            with (HERE / name).open("xb") as stream:
                stream.write(raw)
        receipt = {"schema": "keum.ozone-operator-review.v1",
            "reviewed_at_utc": datetime.now(timezone.utc).isoformat(),
            "scope": "Separate implementation and local provenance review, not external scientific certification",
            "input_files_sha256": inputs, "results": results,
            "output_files_sha256": {name: sha(raw) for name, raw in outputs.items()},
            "sealed_code_and_plans_unchanged": True, "physical_jobs_started_by_review": 0}
        with target.open("xb") as stream:
            stream.write(encoded(receipt))
    else:
        receipt = json.loads(target.read_bytes())
        require(receipt["schema"] == "keum.ozone-operator-review.v1" and
                receipt["input_files_sha256"] == inputs and receipt["results"] == results and
                set(receipt["output_files_sha256"]) == OUTPUTS,
                "Review inputs or reproduced logical results differ")
        for name, digest in receipt["output_files_sha256"].items():
            require(sha((HERE / name).read_bytes()) == digest, "Saved review output bytes changed")
        for name in ("fraction-oracle.json", "timing-review.json"):
            require((HERE / name).read_bytes() == outputs[name], "Reproduced review data differ")
        # unittest's wall-clock duration is intentionally not an equality criterion.
    print(json.dumps({"command": args.command, "passed": True, "oracle_cases": 250,
        "operator_tests": results["operator_tests"]["count"], "plot_table_tests": results["plot_table_tests"]["count"],
        "new_solver_calls": 0, "sealed_code_and_plans_unchanged": True}, indent=2))


if __name__ == "__main__":
    main()

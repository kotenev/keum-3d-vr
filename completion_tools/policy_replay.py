"""Replay original responses under the explicitly verified composed v11.1 scope.

The original policy-replay implementation remains unchanged. Its complete-tree
freeze belongs to the original source snapshot; the composed workspace receives
its own before/after verification and never claims to equal that earlier tree.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from completion_tools import scope
from completion_tools.rag_runner import output_location
from evidence_tools.selector_policy_replay import replay
from validation.rag_regression import write_new


def run(source_release="v10", reports_dir=None):
    verified = scope.verify()
    report = replay(require_frozen=False, reports_dir=reports_dir, source_release=source_release)
    after = scope.verify()
    before_identity = (verified["ci_extension"]["manifest_sha256"],
                       verified["ci_extension"]["current_workspace_digest_sha256"])
    after_identity = (after["ci_extension"]["manifest_sha256"],
                      after["ci_extension"]["current_workspace_digest_sha256"])
    scope.require(before_identity == after_identity, "composed source changed during recorded-response replay")
    report["composed_source_verification"] = verified
    report["verification_scope"] = "Current composed workspace and separately executed original source verifiers"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-release", choices=("v10", "v11"), default="v10")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reports-dir", type=Path)
    parser.add_argument("--require-composed", action="store_true", required=True)
    parser.add_argument("--require-seven-fixes", action="store_true")
    parser.add_argument("--require-all-source-errors-fixed", action="store_true")
    args = parser.parse_args(argv)
    output = output_location(args.out, scope.ROOT)
    if args.reports_dir is not None:
        output_location(args.reports_dir, scope.ROOT)
    result = run(args.source_release, args.reports_dir)
    write_new(output, result)
    print(json.dumps({key: result[key] for key in ("status", "counts", "residual_fixed_count",
                     "new_pipeline_regressions", "all_original_gates_passed", "new_model_inference")}, indent=2))
    common_failure = result["new_pipeline_regressions"] or not result["all_original_gates_passed"]
    return int(bool(
        (args.require_seven_fixes and (result["residual_fixed_count"] != 7 or common_failure)) or
        (args.require_all_source_errors_fixed and
         (result["residual_fixed_count"] != result["original_residual_count"] or common_failure))
    ))


if __name__ == "__main__":
    raise SystemExit(main())

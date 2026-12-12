"""Score v5 with the original retained-response auditor and the disclosed challenges."""
import json
from unittest.mock import patch

from scripts import selector_explicit_constraints_replay as old
from . import selector_values as candidate


def evaluate():
    first = old.first
    suite, _ = first.load_sealed(first.DEFAULT_DIR/"challenge-sealed.json", first.DEFAULT_DIR/"seal.json")
    first_scores = first.summarize(first.evaluate(suite, old.baseline.apply_policy,
                                                  candidate.apply_policy, old.retrieve))
    with patch.object(old, "candidate", candidate):
        rows = old.evaluate_second(json.loads((old.SECOND/"suite.json").read_bytes()))
    probe = old.SECOND.parent/"reviews/selector-v4-boundaries/inputs.json"
    cases = json.loads(probe.read_bytes())["cases"]
    probes = []
    for case in cases:
        ids, _ = candidate.apply_policy(case["context"], case["raw_selected_ids"])
        probes.append(dict(case=case["case_id"], selected=ids,
                           passed=ids in (case["acceptable_selections"] or [[]])))
    runner = old.runner
    with patch.object(runner, "candidate", candidate), patch.object(
            runner, "CODE_PATHS", (*runner.CODE_PATHS, "research_tools/selector_explicit_constraints.py",
                                   "research_tools/selector_literal_fields.py", "experiments/selector_values.py")):
        report, _ = runner.replay()
    return dict(version=candidate.VERSION, first=first_scores, second_cases=len(rows),
                second_pass=sum(r["scores"]["v4"]["contract_pass"] for r in rows),
                retrieved_pass=sum(r["scores"]["v4_after_synthetic_retrieval"]["contract_pass"] for r in rows),
                probes=probes, cohorts=report["cohorts"], contrasts=report["synthetic_contrasts"],
                no_regressions=report["no_regressions_on_exposed_inputs"], hidden_holdout=False,
                model_calls=0, production_policy_changed=False)


if __name__ == "__main__":
    result = evaluate()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    raise SystemExit(not (result["first"]["contract_acceptance"] and result["no_regressions"]
        and all(row["passed"] for row in result["probes"])
        and result["second_cases"] == result["second_pass"] == result["retrieved_pass"]
        and result["contrasts"]["passed"] == result["contrasts"]["cases"]))

"""Deterministic angular-negation review; no model or benchmark calls."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "concept_engine"))
from grounded_answer import grounded_answer
from selection_policy import selection_contract, selector_request_hints


NEGATIVE = (
    "Rotation speed is not exactly 240 rpm.",
    "Rotation speed is not equal to 240 rpm.",
    "Rotation speed does not equal 240 rpm.",
    "Rotation speed isn't precisely 240 rpm.",
    "Угловая скорость не составляет 240 оборотов в минуту.",
    "Угловая скорость не составила 240 оборотов в минуту.",
    "Угловая скорость составляет не ровно 240 оборотов в минуту.",
)
POSITIVE = (
    "Rotation speed is 240 rpm.",
    "Rotation speed is 0 rpm.",
    "Angular velocity is -2 rad/s.",
    "Rotation speed is not only 240 rpm, it is stable.",
    "Rotation speed is not less than 240 rpm.",
    "Rotation speed is not more than 240 rpm.",
    "Угловая скорость составляет не менее 240 оборотов в минуту.",
    "Угловая скорость составляет не более 240 оборотов в минуту.",
    "The author is unknown, but rotation speed is 240 rpm.",
    "The length is not exactly 2 meters; rotation speed is 240 rpm.",
    "Rotation speed is not equal to 240 rpm. Rotation speed is 250 rpm.",
    "Угловая скорость не составляет 240 оборотов в минуту. Угловая скорость составляет 250 оборотов в минуту.",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=("before", "after"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit("Refusing to overwrite retained review evidence")
    cases = []
    for group, descriptions, accepted in (("denied_equality", NEGATIVE, False),
                                          ("retained_positive_cue", POSITIVE, True)):
        for description in descriptions:
            query = "Give the measured rotation speed of Copper Rotor in rpm."
            context = {"query": query, "results": [{"concept": {
                "id": "synthetic:rotor", "label": "Copper Rotor", "description": description},
                "neighbors": []}]}
            result = grounded_answer(context, lambda _: '{"concept_ids":["synthetic:rotor"]}')
            contract = selection_contract(context)
            expected = ["synthetic:rotor"] if accepted else []
            cases.append({"group": group, "query": query, "description": description,
                          "expected_effective_ids": expected,
                          "actual_effective_ids": result["effective_concept_ids"],
                          "literal_cues": contract["record_field_support"][0]["literal_field_cues"],
                          "hints": selector_request_hints(context),
                          "passed": result["effective_concept_ids"] == expected})
    passed = sum(case["passed"] for case in cases)
    report = {"schema": "keum.angular-negative-equality-review.v1", "phase": args.phase,
              "new_model_inference": False, "selector": "fixed_synthetic_choice",
              "independent_holdout": False,
              "source_sha256": {name: hashlib.sha256((ROOT / "concept_engine" / name).read_bytes()).hexdigest()
                                for name in ("selection_policy.py", "test_selection_policy.py")},
              "case_count": len(cases), "passed": passed, "failed": len(cases) - passed,
              "status": "passed" if passed == len(cases) else "failed", "cases": cases}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("phase", "status", "case_count", "passed", "failed")}))
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())

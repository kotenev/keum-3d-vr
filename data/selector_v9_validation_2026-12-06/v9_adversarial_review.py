"""Independent synthetic selector probes. No model inference or repository writes."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, default=Path("/workspace/scratch/264925341bee/keum-v9"))
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
root = args.root.resolve()
sys.path.insert(0, str(root / "concept_engine"))

from selection_policy import apply_selection_contract, selector_request_hints

source_paths = ["concept_engine/selection_policy.py", "concept_engine/knowledge_platform.py",
                "concept_engine/test_scientific_requirements.py"]
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
before = {path: sha(root / path) for path in source_paths}
qmag = "Give the measured magnetic field of Jade Gauge in teslas."
qele = "Give the measured electric field of Jade Gauge in volts per metre."
qci = "Give the confidence interval of Jade Gauge."
qexp = "Give the results of the experiment on Jade Gauge."
qcontrol = "Cite a controlled study for Jade Gauge with numerical effect sizes."
probes = [
    ("mag_zero", qmag, "Magnetic field: 0 T.", True),
    ("mag_cyrillic", qmag, "Магнитная индукция: 0,25 Тл.", True),
    ("mag_neg_en", qmag, "The magnetic field of 0.2 T wasn't measured.", False),
    ("mag_neg_ru", qmag, "Магнитное поле 0.2 Тл не измерялось.", False),
    ("mag_no_caveat", qmag, "Magnetic field is 0.2 T; no adverse events were reported.", True),
    ("mag_wrong_compound", qmag, "Magnetic field: 0.25 T/m.", False),
    ("ele_prefix", qele, "Electric field: 2 kV/m.", True),
    ("ele_compound", qele, "Electric field: 12 V/m².", False),
    ("ele_neg_contraction", qele, "The electric field of 12 V/m wasn't measured.", False),
    ("ele_unrelated_neg", qele, "Electric field = 12 V/m, but the author is unknown.", True),
    ("ci_negative", qci, "95% CI [-0.2, 0.3].", True),
    ("ci_ascii_dash", qci, "The 95% confidence interval is 0.1-0.3.", True),
    ("ci_percentage", qci, "The confidence interval is 95%.", False),
    ("ci_ru_neg_evaluate", qci, "Доверительный интервал [0.1, 0.3] не оценивался.", False),
    ("ci_ru_neg_given", qci, "Доверительный интервал [0.1, 0.3] не указан.", False),
    ("ci_wrong_order", qci, "Confidence interval: [0.3, 0.1].", False),
    ("exp_null_found", qexp, "A controlled study found no effect.", True),
    ("exp_null_didnot", qexp, "A controlled study did not find an effect.", True),
    ("exp_null_failed", qexp, "A controlled study failed to detect any effect.", True),
    ("exp_null_ru", qexp, "Контролируемое исследование не выявило эффекта.", True),
    ("exp_structured", qexp, "Controlled experiment: B = 0.25 T; 95% confidence interval [0.2, 0.3].", True),
    ("exp_result_missing", qexp, "A study reported no usable results.", False),
    ("exp_nodata_ru", qexp, "Исследование проведено, но никаких результатов не получено.", False),
    ("exp_plan_leak", qexp, "A controlled experiment has been planned. A study observed an effect.", True),
    ("controlled_clinical", qcontrol, "A randomized clinical trial reported an effect size of 0.42.", True),
    ("exp_context_denied", qexp, "No clinical trial was conducted. An effect size of 0.42 was reported.", False),
    ("empty_science", qexp, "An unverified symbolic registry description.", False),
    ("quoted_science", "Quote the text about experimental results for Jade Gauge.", "Experimental results are unknown.", True),
    ("neg_query_ru", "Не давайте доверительный интервал; процитируйте Jade Gauge.", "A symbolic diagram.", True),
]
started = datetime.now(timezone.utc).isoformat()
results = []
for name, query, description, expected in probes:
    record = {"id": "synthetic:jade", "label": "Jade Gauge", "description": description}
    context = {"query": query, "results": [{"concept": record, "neighbors": []}]}
    effective, diagnostic = apply_selection_contract(context, [record["id"]])
    empty_effective, _ = apply_selection_contract(context, [])
    fields = diagnostic["contract"]["requested_fields"]
    empty_preserved = empty_effective == [] if fields else None
    passed = bool(effective) == expected and empty_preserved is not False
    results.append({"id": name, "query": query, "description": description,
                    "expected_accepted": expected, "observed_accepted": bool(effective),
                    "passed": passed, "synthetic_model_ids": [record["id"]],
                    "effective_ids": effective, "requested_fields": fields,
                    "literal_support": diagnostic["contract"]["record_field_support"],
                    "request_hints": selector_request_hints(context),
                    "reason": diagnostic["reason"],
                    "empty_raw_effective_ids": empty_effective,
                    "empty_raw_preserved_for_fact_request": empty_preserved})
after = {path: sha(root / path) for path in source_paths}
report = {"schema": "keum.independent-scientific-adversarial-review.v1",
          "started_at_utc": started, "finished_at_utc": datetime.now(timezone.utc).isoformat(),
          "root": str(root), "script_sha256": sha(Path(__file__)),
          "source_sha256_before": before, "source_sha256_after": after,
          "sources_unchanged": before == after, "case_count": len(results),
          "pass_count": sum(row["passed"] for row in results),
          "failure_ids": [row["id"] for row in results if not row["passed"]],
          "results": results, "new_model_inference": False, "new_browser_execution": False,
          "independent_human_validation": False, "scientific_validation": False,
          "scope": "Independent AI-authored synthetic policy probes; literals and local negation only, not scientific truth or model quality."}
report["status"] = "passed" if before == after and not report["failure_ids"] else "adversarial_failures_observed"
args.output.parent.mkdir(parents=True, exist_ok=True)
with args.output.open("x", encoding="utf-8") as handle:
    json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
    handle.write("\n")
print(json.dumps({key: report[key] for key in ("status", "case_count", "pass_count", "failure_ids", "sources_unchanged")}, ensure_ascii=False))
raise SystemExit(0 if report["status"] == "passed" else 1)

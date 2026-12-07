"""Additional independent probes for spelled units and negative assertions."""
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

sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
source = root / "concept_engine/selection_policy.py"
before = sha(source)
rows = [
    ("mag_word_gradient", "Give the measured magnetic field of Jade Gauge in teslas.",
     "Magnetic field: 0.2 teslas per metre.", False),
    ("ele_word_square", "Give the measured electric field of Jade Gauge in volts per metre.",
     "Electric field: 12 volts per metre squared.", False),
    ("ele_word_derivative", "Give the measured electric field of Jade Gauge in volts per metre.",
     "Electric field: 12 V/m per second.", False),
    ("query_negative_proposition", "Establish experimentally that Jade Gauge has no effect.",
     "An experiment found no effect.", True),
    ("query_no_omit", "Do not omit the confidence interval for Jade Gauge.",
     "A symbolic diagram.", False),
]
started = datetime.now(timezone.utc).isoformat()
results = []
for name, query, description, expected in rows:
    record = {"id": "synthetic:jade", "label": "Jade Gauge", "description": description}
    context = {"query": query, "results": [{"concept": record, "neighbors": []}]}
    effective, diagnostic = apply_selection_contract(context, [record["id"]])
    empty_effective, _ = apply_selection_contract(context, [])
    results.append({"id": name, "query": query, "description": description,
                    "expected_accepted": expected, "observed_accepted": bool(effective),
                    "passed": bool(effective) == expected, "effective_ids": effective,
                    "requested_fields": diagnostic["contract"]["requested_fields"],
                    "literal_support": diagnostic["contract"]["record_field_support"],
                    "request_hints": selector_request_hints(context),
                    "empty_raw_effective_ids": empty_effective})
after = sha(source)
report = {"schema": "keum.independent-scientific-adversarial-review.v1",
          "started_at_utc": started, "finished_at_utc": datetime.now(timezone.utc).isoformat(),
          "script_sha256": sha(Path(__file__)), "source_sha256_before": {"concept_engine/selection_policy.py": before},
          "source_sha256_after": {"concept_engine/selection_policy.py": after},
          "sources_unchanged": before == after, "case_count": len(results),
          "pass_count": sum(row["passed"] for row in results),
          "failure_ids": [row["id"] for row in results if not row["passed"]], "results": results,
          "new_model_inference": False, "new_browser_execution": False,
          "independent_human_validation": False, "scientific_validation": False,
          "scope": "Independent AI-authored synthetic policy probes; literals and local negation only, not scientific truth or model quality."}
report["status"] = "passed" if before == after and not report["failure_ids"] else "adversarial_failures_observed"
args.output.parent.mkdir(parents=True, exist_ok=True)
with args.output.open("x", encoding="utf-8") as handle:
    json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
    handle.write("\n")
print(json.dumps({key: report[key] for key in ("status", "case_count", "pass_count", "failure_ids", "sources_unchanged")}, ensure_ascii=False))
raise SystemExit(0 if report["status"] == "passed" else 1)

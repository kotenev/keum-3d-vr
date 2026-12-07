"""Replay original v9 responses against sealed v9/v10 policy source; never infer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def worker(source, input_path, output_path):
    def offline(event, _):
        if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn")) or event == "os.system":
            raise RuntimeError("Network and child execution are prohibited in policy replay")
    sys.addaudithook(offline)
    sys.path.insert(0, str(source))
    import knowledge_graph
    from grounded_answer import evidence, grounded_answer
    from selection_policy import POLICY_VERSION, selector_request_hints
    knowledge_graph.ROOT = ROOT
    graph = knowledge_graph.build()
    nodes = {node["id"]: node for node in graph["nodes"]}
    cases = json.loads(input_path.read_text())
    results = []
    for row in cases:
        context = ({"query": row["query"], "retrieval": "fixed editor-labelled candidate fixture",
                    "results": [{"concept": nodes[cid], "neighbors": []} for cid in row["retrieved_ids"]]}
                   if row["retrieval_mode"] == "fixture" else knowledge_graph.retrieve(graph, row["query"], row["k"]))
        hints = selector_request_hints(context)
        raw = row["response"]
        def replay(_):
            if raw.get("status") != "response":
                raise RuntimeError("Unexpected attempt to replay a noncalled case")
            return raw["response"]
        answer = grounded_answer(context, replay)
        results.append({"suite": row["suite"], "id": row["id"],
                        "context_sha256": digest({"query": row["query"], "evidence": evidence(context)}),
                        "hints": hints, "hints_sha256": digest(hints),
                        "raw_ids": answer["selected_concept_ids"],
                        "selection_status": answer["selection_status"],
                        "effective_ids": answer["effective_concept_ids"],
                        "policy_reason": answer["selection_policy"].get("reason")})
    output_path.write_text(json.dumps({"policy_version": POLICY_VERSION, "cases": results}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=3)
    args = parser.parse_args()
    if args.worker:
        worker(*(Path(value) for value in args.worker))
        return
    sys.path.insert(0, str(ROOT))
    from evidence_tools.bundle import archive_members, read, require, safe_path
    manifest = read(HERE / "inputs.json")
    for path, expected in manifest["repository_inputs_sha256"].items():
        require(sha(safe_path(ROOT, path).read_bytes()) == expected, "Canonical input changed: " + path)
    for path, expected in manifest["snapshot_files_sha256"].items():
        require(sha(safe_path(HERE, path).read_bytes()) == expected, "Policy snapshot changed: " + path)
    sources = read(safe_path(ROOT, manifest["source_manifest"]))
    require(digest(sources) == manifest["source_manifest_sha256"], "Original run bindings changed")
    cases, cache = [], {}
    for suite, versions in sources["suites"].items():
        spec = versions["after"]
        path = safe_path(ROOT, spec["zip"])
        require(sha(path.read_bytes()) == spec["zip_sha256"], "Original artifact bytes changed")
        if path not in cache:
            cache[path] = archive_members(path)
        raw = cache[path][spec["member"]]
        require(sha(raw) == spec["report_sha256"], "Original report changed")
        report = json.loads(raw)
        for case in report["cases"]:
            cases.append({"suite": suite, "id": case["id"], "query": case["query"],
                          "retrieval_mode": report["retrieval_mode"], "k": report["k"],
                          "retrieved_ids": case["retrieved_ids"],
                          "expected_ids": case["expected_ids"], "response": case["selector_response"],
                          "raw_ids": case["selected_ids"], "effective_ids": case["effective_selected_ids"],
                          "selection_status": case["selection_status"],
                          "context_sha256": case["selector_context_sha256"],
                          "hints_sha256": case["selector_request_analysis_sha256"]})
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        input_path = folder / "cases.json"
        input_path.write_text(json.dumps(cases, ensure_ascii=False))
        versions = {}
        for version in ("v9", "v10"):
            output_path = folder / (version + ".json")
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker",
                            str(HERE / "source" / version), str(input_path), str(output_path)],
                           check=True, cwd=ROOT, env={**os.environ, "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1"}, timeout=120)
            versions[version] = read(output_path)
    require(len(versions["v9"]["cases"]) == len(cases) == len(versions["v10"]["cases"]), "Replay case set differs")
    rows, hint_changes, output_changes = [], [], []
    positive_blockers = {"v9": [], "v10": []}
    exact = {"v9": 0, "v10": 0}
    for original, before, after in zip(cases, versions["v9"]["cases"], versions["v10"]["cases"]):
        for row in (before, after):
            for key in ("suite", "id", "context_sha256", "raw_ids", "selection_status"):
                require(row[key] == original[key], "Replay altered immutable input/raw field: " + original["suite"] + ":" + original["id"] + ":" + key)
        require(before["effective_ids"] == original["effective_ids"] and before["hints_sha256"] == original["hints_sha256"],
                "Exact v9 source did not reproduce its original policy and hints")
        entry = {"suite": original["suite"], "id": original["id"], "query": original["query"],
                 "expected_ids": original["expected_ids"], "raw_response": original["response"],
                 "raw_ids": original["raw_ids"], "context_sha256": original["context_sha256"],
                 "hints_before": before["hints"], "hints_after": after["hints"],
                 "hints_sha256_before": before["hints_sha256"], "hints_sha256_after": after["hints_sha256"],
                 "effective_ids_before": before["effective_ids"], "effective_ids_after": after["effective_ids"],
                 "policy_reason_after": after["policy_reason"]}
        for version, value in (("v9", before), ("v10", after)):
            exact[version] += int(set(value["effective_ids"]) == set(original["expected_ids"]))
            if original["expected_ids"] and (value["hints"].get("missing_literal_fields") or value["hints"].get("missing_literal_calibration")):
                positive_blockers[version].append({"suite": original["suite"], "id": original["id"]})
        rows.append(entry)
        if before["hints"] != after["hints"]:
            hint_changes.append(entry)
        if set(before["effective_ids"]) != set(after["effective_ids"]):
            output_changes.append(entry)
    result = {"schema": "keum.v9-to-v10-policy-only-replay.v1", "status": "reproduced",
              "new_model_inference": False, "raw_responses_unchanged": True,
              "independent_holdout": False, "independent_human_validation": False,
              "scope": "Exposed posthoc policy-only replay. No effect on future raw model decisions is established.",
              "inputs_sha256": digest(manifest), "case_count": len(cases),
              "original_model_responses": sum(case["response"].get("status") == "response" for case in cases),
              "positive_case_count": sum(bool(case["expected_ids"]) for case in cases),
              "pipeline_exact": exact, "positive_missing_flags": positive_blockers,
              "changed_hints_count": len(hint_changes), "changed_outputs_count": len(output_changes),
              "changed_hints": hint_changes, "changed_outputs": output_changes, "cases": rows}
    (HERE / "replay.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in result.items() if key not in {"cases", "changed_hints", "changed_outputs"}}, ensure_ascii=False))


if __name__ == "__main__":
    main()

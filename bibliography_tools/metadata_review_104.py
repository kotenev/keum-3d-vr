"""Rebuild dated decisions from a pinned review, never from live candidates."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from concept_engine.metadata_conflicts import digest, field_assertions, verify_resolution
from . import metadata_remediation as mr

DIRECTORY = "data/bibliography_drift_2026-12-27"
OUTPUT = "build/bibliography/review-104"
REVIEWS = {
    "remediation": (12, "cc15c728deb9ac81b068ab20bd9aa34a67b289731030feb56ea0a11096657c94"),
    "audit": (3, "dc38d92d633d9b43c14f8dd1ec6e9e519ea31f18b5d6cf406e7733fdf6d7fa48"),
}


def require(condition, reason):
    if not condition:
        raise ValueError("Bibliography review #104: " + reason)


def check(decision, finding, root):
    if decision["verification"]["type"] == "publisher_deposited_identity_review":
        return mr.verify_identity_resolution(decision, finding, root)
    return verify_resolution(decision, finding, root, "pinned_metadata_extraction")


def registry(stage, root=mr.ROOT):
    """Replace only the reviewed rows, in place by index in a private copy."""
    count, checksum = REVIEWS[stage]
    binding = {"path": f"{DIRECTORY}/{stage}.json", "sha256": checksum}
    review = json.loads(mr.bound_bytes(binding, root))
    base = review["predecessor"]
    doc = json.loads(mr.bound_bytes(base, root))
    rows = doc["decisions"]
    index = {d["conflict_id"]: i for i, d in enumerate(rows)}
    ids = {r["conflict_id"] for r in review["reviews"]}
    require(len(index) == len(rows) and ids <= index.keys() and
            len(ids) == len(review["reviews"]) == count and review["stage"] == stage,
            "unexpected or duplicate decision")
    for item in review["reviews"]:
        cid = item["conflict_id"]
        old = rows[index[cid]]
        finding = item["finding"]
        require(digest(old) == item["previous_decision_sha256"] and
                digest(finding) == item["input_finding_sha256"] and
                all(finding[k] == item[k] for k in ("conflict_id", "subject", "field")) and
                old["selected_value"] == item["selected_value"] and
                old["verification"]["outcome"] == item["outcome"], "review scope mismatch")
        try:
            check(old, finding, root)
        except ValueError as exc:
            if str(exc) != "field_observations_changed":
                raise
        else:
            raise ValueError("Predecessor no longer reproduces the reviewed failure")
        assertions = {digest(a): a for a in old["reviewed_field_assertions"]}
        current = field_assertions(finding["observed_values"])
        additions = [a for a in current if digest(a) not in assertions]
        require(additions and all(a["source_kind"] == "discovery_provider" and
                                  a["provider"] == "openalex" for a in additions),
                "unexpected change outside OpenAlex")
        assertions.update({digest(a): a for a in additions})
        values = [assertions[k] for k in sorted(assertions)]
        revised = {
            **old, "resolution_id": item["resolution_id"],
            "reviewer": review["reviewer"], "reviewer_kind": review["reviewer_kind"],
            "reviewed_at": review["reviewed_at"], "rationale": item["rationale"],
            "reviewed_field_assertions": values, "evidence_sha256": digest(values),
            "required_bindings": [*old["required_bindings"], base, binding],
            "supersedes": {"resolution_id": old["resolution_id"], "decision_sha256": digest(old),
                           "field_evidence_sha256": old["evidence_sha256"],
                           "registry_path": base["path"], "registry_sha256": base["sha256"]},
        }
        check(revised, finding, root)
        rows[index[cid]] = revised
    return {"schema": doc["schema"], "reviewed_at": review["reviewed_at"],
            "review": binding, "replaces_registry": base, "decisions": rows,
            "withdrawals": doc.get("withdrawals", [])}


def store(root, filename, data):
    """Keep the exact runtime registry alongside the CI reports."""
    relative = f"{OUTPUT}/{filename}"
    path = Path(root) / relative
    require(path.resolve() == Path(root).resolve() / relative, "unexpected output path")
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    try:
        with path.open("xb") as stream:
            stream.write(raw)
    except FileExistsError:
        require(path.read_bytes() == raw, "different output already exists: " + relative)
    return {"path": relative, "sha256": hashlib.sha256(raw).hexdigest()}


def apply(report, root=mr.ROOT):
    """Retain the December 11 replay and compare every unrelated finding."""
    from . import live_metadata_revisions as previous

    baseline, old_audit = previous.apply(report, root)
    active = registry("remediation", root)
    require(active["replaces_registry"] == old_audit["active_registry"],
            "incorrect live predecessor")
    ledger = mr.read_json(Path(root) / previous.LEDGER)
    ledger["active_registry"] = store(root, "active.json", active)
    ledger["reviewed_at"] = active["reviewed_at"]
    ledger_binding = store(root, "ledger.json", ledger)
    # Both replays must see the same inputs. Upstream stale decisions stay stale.
    after, audit = mr.apply_remediation(report, root, ledger_binding["path"])
    revisions = json.loads(mr.bound_bytes(active["review"], root))
    revised = {row["conflict_id"] for row in revisions["reviews"]}
    for left, right in zip(baseline["findings"], after["findings"], strict=True):
        cid = left["conflict_id"]
        require(cid == right["conflict_id"] and
                left["observed_values"] == right["observed_values"] and
                (cid in revised or left == right), "unreviewed finding changed")
    audit["live_revision_review"] = old_audit["live_revision_review"]
    audit["review_104"] = {
        "review": active["review"], "ledger": ledger_binding,
        "previous_registry": active["replaces_registry"],
        "previous_counts": old_audit["counts"], "reviewed_ids": sorted(revised),
        "previous_stale_decisions": [row for row in old_audit["decisions"] if row["status"] == "stale"],
    }
    return after, audit


if __name__ == "__main__":
    print(json.dumps(store(mr.ROOT, "followup.json", registry("audit"))))

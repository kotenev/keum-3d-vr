"""Compare review packets and stage explicit declarations without applying them."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
import re

from . import editorial_review as review


def historical_packet(raw):
    """Check internal bindings; this cannot revalidate unavailable old inputs."""
    packet, sha = review._document_bytes(raw, "packet")
    if not isinstance(packet, dict) or packet.get("schema") != review.PACKET_SCHEMA:
        raise ValueError("unsupported_historical_packet")
    review._stamp(packet.get("generated_at"))
    manifest = packet.get("input_manifest")
    if not isinstance(manifest, dict) or set(manifest) != set(review.INPUT_FILES):
        raise ValueError("historical_input_manifest_invalid")
    if any(not isinstance(value, dict) or set(value) != {"path", "sha256"} or
           not review._text(value["path"]) or not review._sha(value["sha256"]) for value in manifest.values()):
        raise ValueError("historical_input_binding_invalid")
    expected_id = "editorial-packet-" + review.digest({key: value for key, value in packet.items()
                                                     if key not in {"generated_at", "packet_id"}})
    if packet.get("packet_id") != expected_id:
        raise ValueError("historical_packet_identity_mismatch")
    items = packet.get("items")
    if not isinstance(items, list):
        raise ValueError("historical_packet_items_invalid")
    ids = set()
    for item in items:
        if not isinstance(item, dict) or not review._text(item.get("item_id")) or item["item_id"] in ids:
            raise ValueError("historical_item_identity_invalid")
        ids.add(item["item_id"])
        if item.get("item_sha256") != review.digest({key: value for key, value in item.items() if key != "item_sha256"}):
            raise ValueError("historical_item_hash_mismatch")
        if not review._sha(item.get("source_row_sha256")) or item.get("canonical_promotion_permitted") is not False:
            raise ValueError("historical_item_scope_invalid")
    return packet, sha


def _latest(packet, packet_sha, ledger_raw):
    entries = review.read_ledger(ledger_raw)
    latest = {}
    for entry in entries:
        if entry["packet_sha256"] != packet_sha:
            continue
        _, decisions = review.validate_decisions({"schema": review.DECISION_SCHEMA,
            "packet_id": packet["packet_id"], "packet_sha256": packet_sha,
            "reviewer": entry["reviewer"], "decisions": [entry["decision"]]},
            packet, packet_sha, review._stamp(entry["imported_at"]))
        if decisions[0]["source_version_bindings"] != entry.get("source_version_bindings"):
            raise ValueError("ledger_source_bindings_disagree_with_attestation")
        latest[(entry["decision"]["item_id"], entry["reviewer"]["reviewer_id"])] = entry
    return latest


def compare_packets(old_raw, current_raw, inputs, ledger_raw=b""):
    old, old_sha = historical_packet(old_raw)
    current, current_sha = review._document_bytes(current_raw, "packet")
    review.validate_packet(current, inputs)
    old_items = {item["item_id"]: item for item in old["items"]}
    new_items = {item["item_id"]: item for item in current["items"]}
    historical = _latest(old, old_sha, ledger_raw)
    rows = []
    for identifier in sorted(set(old_items) | set(new_items)):
        before, after = old_items.get(identifier), new_items.get(identifier)
        if before is None:
            state = "added"
        elif after is None:
            state = "removed"
        elif before["item_sha256"] == after["item_sha256"]:
            state = "exact_item_unchanged"
        else:
            state = "changed"
        changed = [] if before is None or after is None else sorted(
            key for key in set(before) | set(after) if key != "item_sha256" and before.get(key) != after.get(key))
        prior = [entry for (item_id, _), entry in historical.items() if item_id == identifier]
        rows.append({"item_id": identifier, "status": state, "changed_components": changed,
            "old_item_sha256": before.get("item_sha256") if before else None,
            "new_item_sha256": after.get("item_sha256") if after else None,
            "source_row_unchanged": bool(before and after and before["source_row_sha256"] == after["source_row_sha256"]),
            "historical_decisions": [{"entry_sha256": entry["entry_sha256"], "reviewer_id": entry["reviewer"]["reviewer_id"],
                "decision": entry["decision"]["decision"], "scope": "historical_packet_only"} for entry in prior],
            "approval_transferred": False})
    return {"schema": "keum.editorial-packet-diff.v1", "old_packet_sha256": old_sha,
        "current_packet_sha256": current_sha, "current_input_bindings_verified": True,
        "historical_input_files_revalidated": False,
        "changed_input_bindings": sorted(name for name in review.INPUT_FILES
                                         if old["input_manifest"][name] != current["input_manifest"][name]),
        "counts": dict(sorted(Counter(row["status"] for row in rows).items())), "items": rows,
        "approvals_transferred": 0, "canonical_records_changed": 0,
        "scope": "Historical decisions are context only. Each new packet requires explicit new decisions, even when individual items are unchanged."}


def stage_declarations(packet_raw, ledger_raw, inputs, *, expected_ledger_sha256):
    """Return a reviewable annotation proposal, never a new approval or apply."""
    if not review._sha(expected_ledger_sha256) or review.raw_digest(ledger_raw) != expected_ledger_sha256:
        raise ValueError("ledger_changed_since_expected_hash")
    packet, packet_sha = review._document_bytes(packet_raw, "packet")
    report = review.check_packet(packet_raw, inputs, ledger_raw)
    latest = _latest(packet, packet_sha, ledger_raw)
    if not latest:
        raise ValueError("no_current_packet_decisions_to_stage")
    grouped = defaultdict(list)
    for (identifier, _), entry in latest.items():
        grouped[identifier].append(entry)
    lookup = {item["item_id"]: item for item in packet["items"]}
    proposals = []
    for identifier in sorted(grouped):
        item = lookup[identifier]
        source_name = item["source_binding"]["input"]
        field, index = item["source_binding"]["pointer"].strip("/").split("/")
        original = inputs[source_name]["data"][field][int(index)]
        if review.digest(original) != item["source_row_sha256"]:
            raise ValueError("proposal_source_row_changed")
        declarations = []
        for entry in sorted(grouped[identifier], key=lambda value: value["reviewer"]["reviewer_id"]):
            declarations.append({"schema": "keum.editorial-declaration.v1", "entry_sha256": entry["entry_sha256"],
                "packet_sha256": packet_sha, "reviewer": deepcopy(entry["reviewer"]),
                "decision": deepcopy(entry["decision"]), "source_version_bindings": deepcopy(entry["source_version_bindings"]),
                "imported_at": entry["imported_at"], "identity_authenticated": False,
                "source_bytes_revalidated": False, "scientific_claim_verified": False,
                "scope": "Explicit reviewer self-attestation only; canonical status and source provenance remain unchanged."})
        existing = original.get("editorial_review_declarations", [])
        if not isinstance(existing, list):
            raise ValueError("existing_editorial_declarations_invalid")
        changed = deepcopy(original)
        changed["editorial_review_declarations"] = deepcopy(existing) + declarations
        proposals.append({"item_id": identifier, "target_input": source_name,
            "target_path": inputs[source_name]["label"], "pointer": item["source_binding"]["pointer"],
            "expected_document_sha256": inputs[source_name]["sha256"], "expected_row_sha256": review.digest(original),
            "proposed_row_sha256": review.digest(changed), "allowed_changed_fields": ["editorial_review_declarations"],
            "declarations": declarations, "proposed_row": changed,
            "reviewer_outcomes_disagree": len({d["decision"]["decision"] for d in declarations}) > 1,
            "canonical_status_unchanged": True, "requires_separate_editorial_application": True})
    return {"schema": "keum.editorial-declaration-proposal.v1", "packet_sha256": packet_sha,
        "ledger_sha256": expected_ledger_sha256, "input_manifest": deepcopy(packet["input_manifest"]),
        "review_check": report, "proposals": proposals, "proposed_items": len(proposals),
        "canonical_records_changed": 0, "scientific_claims_promoted": 0, "apply_supported": False,
        "scope": "Stage-only declarations from latest validated events for this exact packet. No status is promoted; no canonical file is written."}


def write_artifact(path, value, inputs, protected_paths=()):
    path = review._protected(path, inputs, protected_paths)
    raw = review.encoded(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("existing_proposal_differs_choose_another_output")
        return path
    with path.open("xb") as stream:
        stream.write(raw)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("diff", "stage"):
        child = commands.add_parser(name)
        child.add_argument("--packet", required=True, type=Path)
        child.add_argument("--ledger", type=Path, required=name == "stage")
        child.add_argument("--output", type=Path, required=True)
        if name == "diff":
            child.add_argument("--old-packet", required=True, type=Path)
        else:
            child.add_argument("--expected-ledger-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        inputs = review.read_inputs()
        ledger_raw = review.ledger_snapshot(args.ledger) if args.ledger else b""
        if args.command == "diff":
            result = compare_packets(args.old_packet.read_bytes(), args.packet.read_bytes(), inputs, ledger_raw)
        else:
            result = stage_declarations(args.packet.read_bytes(), ledger_raw, inputs,
                                        expected_ledger_sha256=args.expected_ledger_sha256)
        protected = [p for p in (args.packet, args.ledger, getattr(args, "old_packet", None)) if p]
        write_artifact(args.output, result, inputs, protected)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)) else type(exc).__name__
        parser.exit(2, json.dumps({"status": "blocked", "reason": reason}) + "\n")
    print(json.dumps({"status": "prepared", "output": str(args.output), "canonical_records_changed": 0}))


if __name__ == "__main__":
    main()

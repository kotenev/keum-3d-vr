"""Typed CSV entry and blinded provenance preflight; generates no observations."""
import argparse
import csv
import json
import math
from pathlib import Path
import re

if __package__:
    from . import empirical_protocol as protocol
else:
    import empirical_protocol as protocol

ProtocolError = protocol.ProtocolError
TABLES = {
    "raw_sources": {"plant_id": "text", "path": "text", "sha256": "sha256",
                    "acquisition_started_at": "utc", "acquisition_ended_at": "utc"},
    "angle_records": {"plant_id": "text", "block": "text", "status": "status", "missing_reason": "text",
        "baseline_angles_degrees": "numbers", "outcome_angles_degrees": "numbers", "frame_times": "times",
        "increment_frame_indices": "integers", "increment_ordinals": "integers", "fixed_chirality": "chirality",
        "chirality_fixed_at": "utc", "annotated_at": "utc", "annotator_blinded_to_arm": "bool",
        "quality.valid_order": "bool", "quality.valid_apical_axis": "bool", "quality.within_frozen_calibration": "bool"},
    "contrast_records": {"plant_id": "text", "pair_id": "text", "block": "text", "status": "status", "missing_reason": "text",
        "exposure_started_at": "utc", "npa_concentration_micromolar_if_assigned": "number", "sector_intensities": "numbers",
        "annotated_at": "utc", "annotator_blinded_to_arm": "bool", "quality.valid_mask": "bool",
        "quality.background_calibrated": "bool", "quality.l1_injury_fraction": "number", "quality.substantial_phototoxicity": "bool"},
}
LOCK_FIELDS = ("measurement_lock_sha256", "measurement_lock_reference", "measurements_locked_at", "allocation_revealed_to_analyst_at")
MEASUREMENT_FIELDS = {"schema", "mode", "frozen_manifest_sha256", "data_entry", *LOCK_FIELDS, *TABLES}
ENTRY_FIELDS = {"schema", "status", "protocol_sha256", "new_real_observations_generated", "scope", "source_csv_sha256"}


class CsvImportError(ProtocolError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("; ".join(errors))


def declared_rosters(value):
    """Use only explicitly supplied IDs, including an incomplete draft roster."""
    cohorts = value.get("cohorts", {})
    blocks, angles, paired, all_ids = cohorts.get("blocks"), {}, {}, set()
    if not isinstance(blocks, list) or not blocks or any(not isinstance(b, str) or not b.strip() for b in blocks) or len(set(blocks)) != len(blocks):
        raise ProtocolError("Declared cohort blocks must be unique nonempty strings")
    for kind in ("angle_plants", "contrast_pairs"):
        if not isinstance(cohorts.get(kind), list):
            raise ProtocolError("Declared roster must be a list: " + kind)
    pair_ids = set()
    for row in cohorts["angle_plants"]:
        if not isinstance(row, dict) or row.get("block") not in blocks:
            raise ProtocolError("Angle roster has an unknown block")
        identifier = protocol._text(row.get("id"), "declared plant ID")
        if identifier in all_ids:
            raise ProtocolError("Duplicate declared plant ID: " + identifier)
        all_ids.add(identifier)
        angles[identifier] = {"plant_id": identifier, "block": row["block"]}
    for row in cohorts["contrast_pairs"]:
        if not isinstance(row, dict) or row.get("block") not in blocks:
            raise ProtocolError("Pair roster has an unknown block")
        pair_id = protocol._text(row.get("id"), "declared pair ID")
        if pair_id in pair_ids:
            raise ProtocolError("Duplicate declared pair ID: " + pair_id)
        pair_ids.add(pair_id)
        for key in ("plant_a", "plant_b"):
            identifier = protocol._text(row.get(key), "declared paired plant ID")
            if identifier in all_ids:
                raise ProtocolError("Duplicate declared biological plant: " + identifier)
            all_ids.add(identifier)
            paired[identifier] = {"plant_id": identifier, "pair_id": pair_id, "block": row["block"]}
    return angles, paired


def entry_context(value, data_root, *, mode):
    if mode not in {"real", "synthetic"} or not isinstance(value, dict) or value.get("mode") != mode:
        raise ProtocolError("Explicit entry mode and supplied protocol/manifest mode must agree")
    if value.get("schema") == protocol.MANIFEST_SCHEMA:
        current = protocol.validate_public_manifest(value, data_root)
        frozen = value["manifest_sha256"]
    elif value.get("schema") == protocol.PROTOCOL_SCHEMA:
        current, frozen = value, None
    else:
        raise ProtocolError("A declared protocol or a public frozen manifest is required")
    declared_rosters(current)
    return {"protocol": current, "mode": mode, "frozen_manifest_sha256": frozen,
            "protocol_sha256": protocol.canonical_sha256(current),
            "protocol_blockers": protocol.protocol_blockers(current, data_root)}


def entry_envelope(context):
    return {"schema": protocol.DATA_SCHEMA, "mode": context["mode"],
            "frozen_manifest_sha256": context["frozen_manifest_sha256"],
            **dict.fromkeys(LOCK_FIELDS), **{key: [] for key in TABLES},
            "data_entry": {"schema": "keum.empirical.csv-entry.v1", "status": "draft",
                           "protocol_sha256": context["protocol_sha256"], "new_real_observations_generated": 0,
                           "scope": "Entry container only; no lock, acquisition, annotation or blinding assertion is generated"}}


def write_templates(context, directory):
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise ProtocolError("Template output directory must be new or empty")
    directory.mkdir(parents=True, exist_ok=True)
    angles, paired = declared_rosters(context["protocol"])
    rows = {"raw_sources": [{"plant_id": identifier} for identifier in (*angles, *paired)],
            "angle_records": list(angles.values()), "contrast_records": list(paired.values())}
    for table, fields in TABLES.items():
        with (directory / (table + ".csv")).open("x", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows[table])
    protocol._write_new(directory / "entry-envelope.json", entry_envelope(context))
    report = {"schema": "keum.empirical.csv-template.v1", "status": "draft_entry_templates",
              "mode": context["mode"], "frozen_manifest_sha256": context["frozen_manifest_sha256"],
              "protocol_sha256": context["protocol_sha256"], "row_counts": {key: len(value) for key, value in rows.items()},
              "column_types": TABLES, "protocol_blockers": context["protocol_blockers"],
              "protocol_blocker_count": len(context["protocol_blockers"]), "new_real_observations_generated": 0,
              "unknown_observation_and_self_attestation_cells": "blank", "allocation_loaded": False}
    protocol._write_new(directory / "entry-readiness.json", report)
    return report


def _json_cell(value):
    def constant(_):
        raise ProtocolError("nonfinite JSON value is forbidden")
    try:
        return json.loads(value, object_pairs_hook=protocol._unique_pairs, parse_constant=constant)
    except (ValueError, TypeError) as error:
        raise ProtocolError("expected a strict JSON value: " + str(error)) from error


def parse_cell(value, kind, field):
    if value is None or value.strip() == "":
        return None
    value = value.strip()
    if kind == "text":
        return protocol._text(value, field)
    if kind == "sha256":
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ProtocolError("expected a lowercase SHA-256 digest")
        return value
    if kind == "utc":
        protocol._utc(value, field)
        return value
    if kind == "bool":
        if value not in {"true", "false"}:
            raise ProtocolError("expected true or false; leave an unknown observation blank")
        return value == "true"
    if kind == "status":
        if value not in {"observed", "missing"}:
            raise ProtocolError("expected observed or missing; leave an unknown status blank")
        return value
    parsed = _json_cell(value)
    if kind in {"number", "chirality"}:
        protocol._number(parsed, field)
        if kind == "chirality" and (type(parsed) is not int or parsed not in (-1, 1)):
            raise ProtocolError("fixed chirality must be integer -1 or 1, or blank while unresolved")
        return parsed
    if not isinstance(parsed, list):
        raise ProtocolError("expected a JSON array")
    for item in parsed:
        if kind == "numbers":
            if item is not None:
                protocol._number(item, field)
        elif kind == "integers":
            if type(item) is not int:
                raise ProtocolError("array entries must be integers, not strings, booleans or null")
        elif kind == "times":
            if not isinstance(item, str):
                raise ProtocolError("frame-time array entries must be UTC timestamp strings")
            protocol._utc(item, field)
        else:
            raise ProtocolError("unknown column type")
    return parsed


def read_table(path, table, context):
    fields, errors, records, seen = TABLES[table], [], [], {}
    angles, paired = declared_rosters(context["protocol"])
    known = angles if table == "angle_records" else paired if table == "contrast_records" else {**angles, **paired}
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        try:
            header = next(reader, None)
        except csv.Error as error:
            raise CsvImportError([Path(path).name + ":1: invalid CSV header: " + str(error)]) from error
        if not header or len(header) != len(set(header)) or set(header) != set(fields):
            raise CsvImportError([Path(path).name + ":1: columns must contain each declared typed field exactly once"])
        try:
            for cells in reader:
                line = reader.line_num
                if not any(cell.strip() for cell in cells):
                    continue
                prefix = Path(path).name + ":" + str(line) + ": "
                if len(cells) != len(header):
                    errors.append(prefix + "field count differs from the CSV header")
                    continue
                row, bad = {}, False
                for field, cell in zip(header, cells):
                    try:
                        value = parse_cell(cell, fields[field], field)
                    except ProtocolError as error:
                        errors.append(prefix + field + ": " + str(error)); bad = True
                        continue
                    if value is not None:
                        if field.startswith("quality."):
                            row.setdefault("quality", {})[field.split(".", 1)[1]] = value
                        else:
                            row[field] = value
                identifier = row.get("plant_id")
                if identifier not in known:
                    errors.append(prefix + "plant_id is absent from the declared cohort roster"); bad = True
                elif identifier in seen:
                    errors.append(prefix + "duplicate plant_id; first seen on line " + str(seen[identifier])); bad = True
                else:
                    seen[identifier] = line
                    for field in ("block", "pair_id"):
                        if field in fields and row.get(field) != known[identifier].get(field):
                            errors.append(prefix + field + " differs from the declared roster"); bad = True
                if not bad:
                    records.append(row)
        except csv.Error as error:
            errors.append(Path(path).name + ":" + str(reader.line_num) + ": invalid CSV: " + str(error))
    if errors:
        raise CsvImportError(errors)
    return records


def import_tables(context, directory, envelope=None):
    data = entry_envelope(context)
    if envelope is not None:
        if not isinstance(envelope, dict) or set(envelope) - set(data):
            raise ProtocolError("Entry envelope contains unsupported fields")
        for key in ("schema", "mode", "frozen_manifest_sha256"):
            if envelope.get(key) != data[key]:
                raise ProtocolError("Entry envelope " + key + " differs from the explicit input binding")
        metadata = envelope.get("data_entry")
        if metadata is not None and (not isinstance(metadata, dict) or metadata.get("schema") != "keum.empirical.csv-entry.v1" or metadata.get("protocol_sha256") != context["protocol_sha256"]):
            raise ProtocolError("Entry envelope protocol snapshot binding differs")
        if "data_entry" in envelope:
            validate_entry_metadata(metadata, context["protocol"])
        if any(envelope.get(table) not in (None, []) for table in TABLES):
            raise ProtocolError("Entry envelope must not contain a second measurement payload")
        for key in LOCK_FIELDS:
            value = envelope.get(key)
            if value is not None:
                parse_cell(str(value), "sha256" if key.endswith("sha256") else "utc" if key.endswith("_at") else "text", key)
            data[key] = value
    errors = []
    for table in TABLES:
        path = Path(directory) / (table + ".csv")
        try:
            data[table] = read_table(path, table, context)
        except CsvImportError as error:
            errors.extend(error.errors)
        except OSError as error:
            errors.append(path.name + ": " + str(error))
    if errors:
        raise CsvImportError(errors)
    data["data_entry"]["source_csv_sha256"] = {table + ".csv": protocol.file_sha256(Path(directory) / (table + ".csv")) for table in TABLES}
    return data


def validate_entry_metadata(metadata, current_protocol):
    protocol._closed_fields(metadata, ENTRY_FIELDS, "data_entry", required=ENTRY_FIELDS - {"source_csv_sha256"})
    if (metadata["schema"] != "keum.empirical.csv-entry.v1" or metadata["status"] != "draft"
            or metadata["protocol_sha256"] != protocol.canonical_sha256(current_protocol)
            or type(metadata["new_real_observations_generated"]) is not int
            or metadata["new_real_observations_generated"] != 0):
        raise ProtocolError("data_entry schema, protocol binding or zero-generated-observation contract differs")
    protocol._text(metadata["scope"], "data_entry scope")
    if "source_csv_sha256" in metadata:
        names = {table + ".csv" for table in TABLES}
        protocol._closed_fields(metadata["source_csv_sha256"], names, "data_entry CSV bindings", required=names)
        for name, value in metadata["source_csv_sha256"].items():
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ProtocolError("data_entry CSV binding requires a SHA-256 digest: " + name)


def validate_blinded_measurement_shape(data, current_protocol):
    """Reject explicit allocation/arm payloads hidden in ignored JSON fields."""
    protocol._closed_fields(data, MEASUREMENT_FIELDS, "blinded measurements", required=MEASUREMENT_FIELDS - {"data_entry"})
    if "data_entry" in data:
        validate_entry_metadata(data["data_entry"], current_protocol)
    for table, columns in TABLES.items():
        rows = data[table]
        if not isinstance(rows, list):
            raise ProtocolError(table + " must be a list")
        fields = {name.split(".", 1)[0] for name in columns}
        quality_fields = {name.split(".", 1)[1] for name in columns if name.startswith("quality.")}
        for index, row in enumerate(rows, 1):
            label = table + " row " + str(index)
            protocol._closed_fields(row, fields, label, required={"plant_id"})
            if "quality" in row:
                protocol._closed_fields(row["quality"], quality_fields, label + " quality")


def blinded_preflight(manifest, data, data_root, *, mode):
    report = {"schema": "keum.empirical.blinded-preflight.v1", "mode": mode, "status": "blocked",
              "errors": [], "allocation_loaded": False, "private_allocation_checked": False,
              "effect_estimates_computed": False, "analysis_allowed": False,
              "new_real_observations_generated": 0, "scientific_claim_promotions": 0,
              "scope": "Public freeze, supplied source bytes, timing, quality and missingness only; no arm labels, effect estimates or authentication of biology"}
    try:
        current = protocol.validate_public_manifest(manifest, data_root)
        if mode not in {"real", "synthetic"} or mode != current["mode"] or not isinstance(data, dict) or data.get("mode") != mode or data.get("schema") != protocol.DATA_SCHEMA:
            raise ProtocolError("Explicit preflight mode, public manifest and measurements must agree")
        validate_blinded_measurement_shape(data, current)
        if data.get("frozen_manifest_sha256") != manifest["manifest_sha256"]:
            raise ProtocolError("Measurements are not bound to this public frozen manifest")
        report["frozen_manifest_sha256"] = manifest["manifest_sha256"]
        report["protocol_blockers"] = protocol.protocol_blockers(current, data_root)
        report["protocol_blocker_count"] = len(report["protocol_blockers"])
        payload_sha = protocol.canonical_sha256(protocol.measurement_payload(data))
        report["observed_payload_sha256"] = payload_sha
        if data.get("measurement_lock_sha256") != payload_sha:
            report["errors"].append("Existing measurement lock is absent or does not bind this payload; no lock was created")
        try:
            protocol._text(data.get("measurement_lock_reference"), "measurement lock reference", real=mode == "real")
            freeze_time = protocol._utc(manifest["created_at"], "freeze")
            lock_time = protocol._utc(data.get("measurements_locked_at"), "measurement lock")
            if not freeze_time < lock_time or (mode == "real" and lock_time > protocol.utcnow()):
                raise ProtocolError("The supplied measurement lock must follow freeze and cannot be future real data")
        except ProtocolError as error:
            report["errors"].append(str(error))
            return report
        if data.get("allocation_revealed_to_analyst_at") is not None:
            report["errors"].append("Allocation is already declared revealed; this cannot be a blinded pre-disclosure preflight")
        _, planned_angles, pairs, all_plants = protocol._rosters(current)
        member_ids = {plant for pair in pairs.values() for plant in (pair["plant_a"], pair["plant_b"])}
        protocol._record_map(data.get("raw_sources"), "plant_id", all_plants, "raw source")
        protocol._record_map(data.get("angle_records"), "plant_id", planned_angles, "angle")
        protocol._record_map(data.get("contrast_records"), "plant_id", member_ids, "contrast")
        # Roster-only blank template rows do not assert observations or files.
        checked = dict(data)
        checked["raw_sources"] = [row for row in data.get("raw_sources", []) if set(row) != {"plant_id"}]
        for table in ("angle_records", "contrast_records"):
            identities = {"plant_id", "block"} if table == "angle_records" else {"plant_id", "block", "pair_id"}
            checked[table] = [row for row in data.get(table, []) if set(row) != identities]
        sources = protocol._primary_sources(checked, current, data_root, freeze_time, lock_time)
        angles, angle_missing = protocol._angle_units(checked, current, sources, lock_time, validation_only=True)
        members, contrast_missing, injury = protocol._contrast_units(checked, current, sources, freeze_time, lock_time, validation_only=True)
        complete_pairs = sum(pair["plant_a"] in members and pair["plant_b"] in members for pair in pairs.values())
        report.update(raw_source_count=len(sources), supplied_primary_record_count=sum(row.get("status") == "observed" for table in ("angle_records", "contrast_records") for row in checked[table]),
                      angle_complete_units=len(angles), angle_assigned_units=len(planned_angles),
                      contrast_complete_pairs=complete_pairs, contrast_assigned_pairs=len(pairs),
                      missing_angle_records=angle_missing, missing_contrast_records=contrast_missing,
                      injury_or_phototoxicity_flag_count=len(injury),
                      status="blocked" if report["errors"] else "ready_for_custodian_review" if len(angles) == len(planned_angles) and complete_pairs == len(pairs) else "incomplete_blinded_measurements")
    except (ProtocolError, OSError, ValueError, TypeError, KeyError) as error:
        report["errors"].append(str(error))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("templates", "import"):
        command = actions.add_parser(name)
        source = command.add_mutually_exclusive_group(required=True)
        source.add_argument("--protocol", type=Path)
        source.add_argument("--manifest", type=Path)
        command.add_argument("--data-root", type=Path, required=True)
        command.add_argument("--mode", choices=("real", "synthetic"), required=True)
        if name == "templates":
            command.add_argument("--out-dir", type=Path, required=True)
        else:
            command.add_argument("--csv-dir", type=Path, required=True)
            command.add_argument("--envelope", type=Path)
            command.add_argument("--out", type=Path, required=True)
    command = actions.add_parser("preflight")
    for name in ("manifest", "data", "data-root", "out"):
        command.add_argument("--" + name, type=Path, required=True)
    command.add_argument("--mode", choices=("real", "synthetic"), required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "preflight":
            result = blinded_preflight(protocol.load_json(args.manifest), protocol.load_json(args.data), args.data_root, mode=args.mode)
            protocol._write_new(args.out, result)
            print(json.dumps({key: result[key] for key in ("status", "allocation_loaded", "effect_estimates_computed", "new_real_observations_generated", "errors")}))
            return 0 if result["status"] == "ready_for_custodian_review" else 2
        source = protocol.load_json(args.manifest if args.manifest else args.protocol)
        context = entry_context(source, args.data_root, mode=args.mode)
        if args.action == "templates":
            result = write_templates(context, args.out_dir)
            print(json.dumps({key: result[key] for key in ("status", "row_counts", "protocol_blocker_count", "new_real_observations_generated")}))
        else:
            result = import_tables(context, args.csv_dir, protocol.load_json(args.envelope) if args.envelope else None)
            protocol._write_new(args.out, result)
            print(json.dumps({"status": "draft_imported", "mode": args.mode, "frozen_manifest_sha256": context["frozen_manifest_sha256"],
                              "row_counts": {key: len(result[key]) for key in TABLES}, "new_real_observations_generated": 0,
                              "measurement_lock_created": False, "protocol_blocker_count": len(context["protocol_blockers"])}))
        return 0
    except (ProtocolError, OSError, ValueError, TypeError, KeyError) as error:
        print(json.dumps({"status": "blocked", "errors": getattr(error, "errors", [str(error)]), "new_real_observations_generated": 0}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

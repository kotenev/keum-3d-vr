from contextlib import ExitStack
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import empirical_csv as entry
import empirical_protocol as protocol


class EmpiricalCsvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name) / "fixture"
        cls.plan, cls.manifest, cls.allocation, cls.data = protocol.synthetic_fixture(cls.root)
        cls.context = entry.entry_context(cls.manifest, cls.root, mode="synthetic")

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.write_rows(self.data)

    def write_rows(self, data):
        for table, fields in entry.TABLES.items():
            with (self.directory / (table + ".csv")).open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                for row in data[table]:
                    flat = {}
                    for field in fields:
                        value = row.get("quality", {}).get(field.split(".", 1)[1]) if field.startswith("quality.") else row.get(field)
                        flat[field] = "" if value is None else json.dumps(value) if isinstance(value, (list, bool)) else value
                    writer.writerow(flat)

    def edit_cell(self, table, column, value):
        path = self.directory / (table + ".csv")
        with path.open(newline="") as handle:
            rows = list(csv.reader(handle))
        rows[1][rows[0].index(column)] = value
        with path.open("w", newline="") as handle:
            csv.writer(handle).writerows(rows)

    def locked_data(self):
        data = deepcopy(self.data)
        data["allocation_revealed_to_analyst_at"] = None
        return data

    def relock(self, data):
        data["measurement_lock_sha256"] = protocol.canonical_sha256(protocol.measurement_payload(data))
        return data

    def test_empty_real_template_has_only_headers_and_retains_26_blockers(self):
        context = entry.entry_context(protocol.protocol_template("real"), self.root, mode="real")
        target = self.directory / "empty-real"
        report = entry.write_templates(context, target)
        self.assertEqual(report["row_counts"], dict.fromkeys(entry.TABLES, 0))
        self.assertEqual(report["protocol_blocker_count"], 26)
        envelope = protocol.load_json(target / "entry-envelope.json")
        self.assertIsNone(envelope["frozen_manifest_sha256"])
        self.assertTrue(all(envelope[key] is None for key in entry.LOCK_FIELDS))
        self.assertEqual(report["new_real_observations_generated"], 0)
        for table in entry.TABLES:
            self.assertEqual(len((target / (table + ".csv")).read_text().splitlines()), 1)

    def test_template_uses_only_declared_ids_without_measurement_self_attestations(self):
        target = self.directory / "declared"
        report = entry.write_templates(self.context, target)
        self.assertEqual(report["row_counts"], {"raw_sources": 144, "angle_records": 48, "contrast_records": 96})
        for table in entry.TABLES:
            with (target / (table + ".csv")).open(newline="") as handle:
                for row in csv.DictReader(handle):
                    for key, value in row.items():
                        if key not in {"plant_id", "block", "pair_id"}:
                            self.assertEqual(value, "")
        partial = protocol.protocol_template("real")
        partial["cohorts"]["angle_plants"] = [{"id": "lab-supplied-17", "block": "block-1"}]
        context = entry.entry_context(partial, self.root, mode="real")
        partial_report = entry.write_templates(context, self.directory / "partial")
        self.assertEqual(partial_report["row_counts"], {"raw_sources": 1, "angle_records": 1, "contrast_records": 0})

    def test_typed_import_roundtrip_preserves_supplied_payload_but_creates_no_lock(self):
        data = entry.import_tables(self.context, self.directory)
        self.assertEqual(protocol.measurement_payload(data), protocol.measurement_payload(self.data))
        self.assertTrue(all(data[key] is None for key in entry.LOCK_FIELDS))
        self.assertEqual(data["frozen_manifest_sha256"], self.manifest["manifest_sha256"])
        self.assertEqual(data["data_entry"]["new_real_observations_generated"], 0)

    def test_supplied_lock_metadata_is_preserved_and_binding_cannot_be_overridden(self):
        envelope = entry.entry_envelope(self.context)
        for key in entry.LOCK_FIELDS:
            envelope[key] = self.locked_data()[key]
        data = entry.import_tables(self.context, self.directory, envelope)
        self.assertEqual(data["measurement_lock_sha256"], self.data["measurement_lock_sha256"])
        self.assertEqual(entry.blinded_preflight(self.manifest, data, self.root, mode="synthetic")["status"], "ready_for_custodian_review")
        for change in ({"mode": "real"}, {"frozen_manifest_sha256": "0" * 64}, {"raw_sources": [{"plant_id": "other"}]},
                       {"data_entry": {**envelope["data_entry"], "allocation": deepcopy(self.allocation)}}):
            with self.subTest(change=change), self.assertRaises(protocol.ProtocolError):
                entry.import_tables(self.context, self.directory, {**envelope, **change})

    def test_invalid_boolean_nonfinite_number_and_typed_arrays_have_line_errors(self):
        bad_cells = [("angle_records", "annotator_blinded_to_arm", "1"),
                     ("angle_records", "quality.valid_order", "TRUE"),
                     ("angle_records", "baseline_angles_degrees", '["137"]'),
                     ("angle_records", "baseline_angles_degrees", "[true]"),
                     ("angle_records", "increment_frame_indices", "[1.0]"),
                     ("angle_records", "frame_times", "[false]"),
                     ("contrast_records", "quality.l1_injury_fraction", "NaN"),
                     ("contrast_records", "quality.l1_injury_fraction", "1e309"),
                     ("contrast_records", "sector_intensities", "[Infinity]"),
                     ("contrast_records", "sector_intensities", '{"a":1,"a":2}')]
        for table, field, value in bad_cells:
            self.write_rows(self.data)
            self.edit_cell(table, field, value)
            with self.subTest(field=field, value=value), self.assertRaises(entry.CsvImportError) as raised:
                entry.import_tables(self.context, self.directory)
            self.assertTrue(any(table + ".csv:2:" in message and field in message for message in raised.exception.errors))

    def test_duplicates_unknown_units_and_wrong_block_fail_before_draft_write(self):
        altered = deepcopy(self.data)
        altered["raw_sources"].append(deepcopy(altered["raw_sources"][0]))
        self.write_rows(altered)
        with self.assertRaisesRegex(entry.CsvImportError, "duplicate plant_id"):
            entry.import_tables(self.context, self.directory)
        for table, field, value in (("raw_sources", "plant_id", "unregistered"),
                                    ("angle_records", "block", "block-2"),
                                    ("contrast_records", "pair_id", "wrong-pair")):
            self.write_rows(self.data)
            self.edit_cell(table, field, value)
            with self.assertRaises(entry.CsvImportError):
                entry.import_tables(self.context, self.directory)

    def test_duplicate_columns_and_malformed_csv_header_report_line_one(self):
        path = self.directory / "raw_sources.csv"
        for content in ('plant_id,plant_id\nx,x\n', '"unclosed header\n'):
            path.write_text(content)
            with self.assertRaisesRegex(entry.CsvImportError, "raw_sources.csv:1"):
                entry.import_tables(self.context, self.directory)

    def test_public_preflight_never_loads_allocation_or_computes_effects(self):
        data = self.locked_data()
        with ExitStack() as stack:
            for name in ("_allocation", "plant_golden_error", "sector_contrast", "bootstrap_mean_interval"):
                mock = stack.enter_context(patch.object(protocol, name, side_effect=AssertionError("private allocation or effect calculation called")))
            report = entry.blinded_preflight(self.manifest, data, self.root, mode="synthetic")
        self.assertEqual(report["status"], "ready_for_custodian_review", report)
        self.assertEqual((report["angle_complete_units"], report["contrast_complete_pairs"]), (48, 48))
        for key in ("allocation_loaded", "private_allocation_checked", "effect_estimates_computed", "analysis_allowed"):
            self.assertIs(report[key], False)
        self.assertNotIn("endpoints", report)
        self.assertNotIn("unit_values", report)
        self.assertEqual(protocol.analyze(self.manifest, {}, data, self.root, mode="synthetic")["status"], "invalid_input")

    def test_missing_unit_and_zero_signal_remain_missing_without_effect_estimates(self):
        for mutate in (lambda d: d["angle_records"].pop(),
                       lambda d: d["contrast_records"][0].update(sector_intensities=[0] * 24)):
            data = self.locked_data()
            mutate(data)
            report = entry.blinded_preflight(self.manifest, self.relock(data), self.root, mode="synthetic")
            self.assertEqual(report["status"], "incomplete_blinded_measurements", report)
            self.assertFalse(report["effect_estimates_computed"])

    def test_wrong_hash_raw_reuse_chronology_and_revealed_allocation_block_preflight(self):
        mutations = [lambda d: d["raw_sources"][0].update(sha256="0" * 64),
                     lambda d: d["raw_sources"][1].update(path=d["raw_sources"][0]["path"], sha256=d["raw_sources"][0]["sha256"]),
                     lambda d: d["raw_sources"][0].update(acquisition_started_at="2029-01-01T00:00:00Z"),
                     lambda d: d["angle_records"][0].update(annotated_at="2029-01-01T00:00:00Z"),
                     lambda d: d.update(allocation_revealed_to_analyst_at=self.data["allocation_revealed_to_analyst_at"])]
        for mutate in mutations:
            data = self.locked_data()
            mutate(data)
            report = entry.blinded_preflight(self.manifest, self.relock(data), self.root, mode="synthetic")
            self.assertEqual(report["status"], "blocked", report)
            self.assertTrue(report["errors"])

    def test_unlocked_data_and_tampered_public_manifest_cannot_become_ready(self):
        draft = entry.import_tables(self.context, self.directory)
        before = deepcopy(draft)
        report = entry.blinded_preflight(self.manifest, draft, self.root, mode="synthetic")
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(draft, before)
        self.assertIsNone(draft["measurement_lock_sha256"])
        bad = deepcopy(self.manifest)
        bad["protocol"]["design"]["angles"]["threshold_degrees"] = 45
        self.assertEqual(entry.blinded_preflight(bad, self.locked_data(), self.root, mode="synthetic")["status"], "blocked")

    def test_templates_never_overwrite_existing_files(self):
        before = (self.directory / "raw_sources.csv").read_bytes()
        with self.assertRaises(protocol.ProtocolError):
            entry.write_templates(self.context, self.directory)
        self.assertEqual((self.directory / "raw_sources.csv").read_bytes(), before)

    def test_direct_json_cannot_embed_allocation_or_arm_labels_in_ignored_fields(self):
        mutations = [lambda d: d.update(allocation=deepcopy(self.allocation)),
                     lambda d: d["raw_sources"][0].update(arm="NPA"),
                     lambda d: d["angle_records"][0].update(arm="NPA"),
                     lambda d: d["contrast_records"][0].update(arm="NPA"),
                     lambda d: d["contrast_records"][0]["quality"].update(arm="NPA"),
                     lambda d: d["data_entry"].update(allocation=deepcopy(self.allocation)),
                     lambda d: d["data_entry"].update(source_csv_sha256={"allocation": "a" * 64})]
        for mutate in mutations:
            data = self.locked_data()
            data["data_entry"] = entry.entry_envelope(self.context)["data_entry"]
            mutate(data)
            report = entry.blinded_preflight(self.manifest, self.relock(data), self.root, mode="synthetic")
            self.assertEqual(report["status"], "blocked", report)
            self.assertTrue(any("unknown fields" in error for error in report["errors"]), report)
            self.assertNotIn("angle_complete_units", report)
            self.assertFalse(report["effect_estimates_computed"])

    def test_public_manifest_rejects_rehashed_private_extensions_at_every_container(self):
        mutations = [lambda m: m.update(allocation=deepcopy(self.allocation)),
                     lambda m: m["runtime"].update(assignments=deepcopy(self.allocation["assignments"])),
                     lambda m: m["protocol"]["laboratory"].update(arm="NPA"),
                     lambda m: m["protocol"]["pilot"].update(allocation=deepcopy(self.allocation)),
                     lambda m: m["protocol"]["pilot"]["report"].update(arm="NPA"),
                     lambda m: m["protocol"]["cohorts"].update(assignments=deepcopy(self.allocation["assignments"]))]
        for mutate in mutations:
            manifest = deepcopy(self.manifest)
            mutate(manifest)
            manifest["protocol_sha256"] = protocol.canonical_sha256(manifest["protocol"])
            manifest["manifest_sha256"] = protocol.canonical_sha256({key: value for key, value in manifest.items() if key != "manifest_sha256"})
            data = self.locked_data()
            data["frozen_manifest_sha256"] = manifest["manifest_sha256"]
            report = entry.blinded_preflight(manifest, data, self.root, mode="synthetic")
            self.assertEqual(report["status"], "blocked", report)
            self.assertTrue(any("unknown fields" in error for error in report["errors"]), report)


if __name__ == "__main__":
    unittest.main()

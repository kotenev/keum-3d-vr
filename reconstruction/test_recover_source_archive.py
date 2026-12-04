import contextlib
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock
import warnings
import zipfile

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recover_source_archive as recovery


class SourceArchiveRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.build = self.root / "build"
        patcher = mock.patch.object(recovery, "BUILD_ROOT", self.build)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.archive = self.root / "user-traces.zip"
        self.manifest = self.root / "sources.json"
        self.output = self.build / "recovered"
        success, encoded = cv2.imencode(".jpg", np.full((12, 16, 3), 190, np.uint8))
        self.assertTrue(success)
        self.jpeg = encoded.tobytes()
        self.svg = (b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="12" viewBox="0 0 16 12">'
                    b'<title>Synthetic contour fixture</title><desc>Unverified.</desc>'
                    b'<rect width="100%" height="100%" fill="white"/>'
                    b'<path fill="black" fill-rule="evenodd" d="M1,1 14,1 14,10 1,10Z"/></svg>')
        self.sources = {"schema": "keum.reconstruction.v1", "count": 2, "verified_count": 2, "records": []}
        self.claims, self.assets = [], {}
        for image_id, filename in ((7, "synthetic-a.jpg"), (41, "synthetic-b.jpg")):
            self.sources["records"].append({"image_id": image_id, "source_filename": filename,
                "sha256": hashlib.sha256(self.jpeg).hexdigest(), "original_size": [16, 12], "status": "verified"})
            svg_path = f"svg/{image_id:02d}_{Path(filename).stem}.svg"
            self.claims.append({"index": image_id, "original": filename, "svg": svg_path,
                                "width": 16, "height": 12, "contours": 1, "vertices": 4,
                                "method": "automatic contour trace", "semantic_accuracy": "not verified"})
            self.assets[f"{recovery.ARCHIVE_ROOT}/originals/{filename}"] = self.jpeg
            self.assets[f"{recovery.ARCHIVE_ROOT}/{svg_path}"] = self.svg
        self.assets[recovery.ARCHIVE_ROOT + "/viewer.html"] = b'<script>Never copy or execute this viewer</script>'
        self.write_inputs()

    def write_inputs(self, *, extra=(), manifest_bytes=None):
        self.manifest.write_text(json.dumps(self.sources))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(self.archive, "w", zipfile.ZIP_DEFLATED) as zipped:
                zipped.writestr(recovery.ARCHIVE_ROOT + "/manifest.json",
                                json.dumps(self.claims).encode() if manifest_bytes is None else manifest_bytes)
                for name, data in self.assets.items():
                    zipped.writestr(name, data)
                for name, data in extra:
                    zipped.writestr(name, data)

    def recover(self, **kwargs):
        return recovery.recover_archive(self.archive, manifest=self.manifest, output=self.output, **kwargs)

    def assert_rejected_before_writes(self, expression=None):
        with self.assertRaises((ValueError, zipfile.BadZipFile)) as caught:
            self.recover()
        if expression is not None:
            self.assertRegex(str(caught.exception), expression)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.build.exists(), "invalid input must not even create the output parent")

    def test_import_binds_sparse_slots_and_duplicate_sources_without_approvals_or_concept_ids(self):
        expected = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        result = self.recover(expected_sha256=expected)
        self.assertEqual(result["write_status"], "created")
        self.assertTrue(result["expected_archive_sha256_checked"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["copied_asset_count"], 4)
        self.assertEqual(result["contours"], 2)
        self.assertEqual(result["vertices"], 8)
        self.assertEqual(result["duplicate_source_bytes_preserved"][0]["image_ids"], [7, 41])
        index = json.loads((self.output / "index.json").read_text())
        queue = json.loads((self.output / "manual_review_queue.json").read_text())
        self.assertEqual([row["image_id"] for row in index["records"]], [7, 41])
        self.assertEqual(len(queue["records"]), 2)
        for row in index["records"]:
            self.assertFalse(row["geometry_verified"])
            self.assertFalse(row["semantic_verified"])
            self.assertFalse(row["independent_expert_review_established"])
            for binding in (row["source"], row["model"]):
                self.assertEqual(hashlib.sha256((self.output / binding["path"]).read_bytes()).hexdigest(), binding["sha256"])
            self.assertEqual(row["source"]["sha256"], row["model"]["source_sha256"])
        combined = (self.output / "index.json").read_text() + (self.output / "manual_review_queue.json").read_text()
        self.assertNotIn('"concept_id"', combined)
        self.assertNotIn(str(self.root), combined)
        self.assertFalse(list(self.output.rglob("*.html")))
        self.assertEqual(result["ignored_members_not_copied"], [recovery.ARCHIVE_ROOT + "/viewer.html"])

    def test_repeated_identical_import_checks_all_bytes_without_rewriting(self):
        self.recover(expected_sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest())
        before = {p.relative_to(self.output): (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in self.output.rglob("*") if p.is_file()}
        repeated = self.recover()
        self.assertEqual(repeated["write_status"], "already_present")
        after = {p.relative_to(self.output): (p.read_bytes(), p.stat().st_mtime_ns)
                 for p in self.output.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_wrong_expected_whole_archive_hash_fails_before_output_creation(self):
        with self.assertRaisesRegex(ValueError, "whole archive SHA-256 mismatch"):
            self.recover(expected_sha256="0" * 64)
        self.assertFalse(self.build.exists())

    def test_late_source_hash_mismatch_does_not_leave_earlier_valid_assets(self):
        self.assets[recovery.ARCHIVE_ROOT + "/originals/synthetic-b.jpg"] += b"different bytes"
        self.write_inputs()
        self.assert_rejected_before_writes("source SHA")

    def test_actual_jpeg_dimensions_must_match_both_manifest_claims(self):
        self.sources["records"][0]["original_size"] = [17, 12]
        self.claims[0]["width"] = 17
        self.write_inputs()
        self.assert_rejected_before_writes("source dimensions")

    def test_matching_hash_alone_does_not_make_an_invalid_jpeg_valid(self):
        data = b"not an image"
        self.sources["records"][0]["sha256"] = hashlib.sha256(data).hexdigest()
        self.assets[recovery.ARCHIVE_ROOT + "/originals/synthetic-a.jpg"] = data
        self.write_inputs()
        self.assert_rejected_before_writes("complete JPEG")

    def test_pixel_bomb_header_is_rejected_before_decoder_allocation(self):
        data = bytearray(self.jpeg)
        offset = data.index(b"\xff\xc0")
        data[offset + 5:offset + 7] = (65535).to_bytes(2, "big")
        self.sources["records"][0]["sha256"] = hashlib.sha256(data).hexdigest()
        self.assets[recovery.ARCHIVE_ROOT + "/originals/synthetic-a.jpg"] = bytes(data)
        self.write_inputs()
        with mock.patch.object(recovery.cv2, "imdecode", side_effect=AssertionError("decoder must not run")):
            self.assert_rejected_before_writes("pixel limit")

    def test_missing_original_svg_and_archive_manifest_fail_closed(self):
        original_assets = dict(self.assets)
        for name in (recovery.ARCHIVE_ROOT + "/originals/synthetic-b.jpg", recovery.ARCHIVE_ROOT + "/svg/41_synthetic-b.svg"):
            with self.subTest(name=name):
                self.assets = {k: v for k, v in original_assets.items() if k != name}
                self.write_inputs()
                self.assert_rejected_before_writes("missing whitelisted")
        with zipfile.ZipFile(self.archive, "w") as zipped:
            zipped.writestr("irrelevant.txt", "no manifest")
        self.assert_rejected_before_writes("missing whitelisted")

    def test_archive_id_filename_dimensions_and_shape_claims_are_checked(self):
        initial = json.dumps(self.claims)
        for field, value in (("index", 7), ("index", 99), ("original", "../synthetic-b.jpg"),
                             ("svg", "svg/07_synthetic-a.svg"), ("width", 17), ("height", True),
                             ("contours", 2), ("vertices", 5)):
            with self.subTest(field=field, value=value):
                self.claims = json.loads(initial)
                self.claims[1][field] = value
                self.write_inputs()
                self.assert_rejected_before_writes()

    def test_source_manifest_requires_unique_ids_filenames_valid_hash_dimensions_and_count(self):
        initial = json.dumps(self.sources)
        changes = (("image_id", 7), ("image_id", True), ("source_filename", "synthetic-a.jpg"),
                   ("source_filename", "../escape.jpg"), ("sha256", "x" * 64),
                   ("original_size", [0, 12]), ("original_size", [100000, 12]))
        for field, value in changes:
            with self.subTest(field=field, value=value):
                self.sources = json.loads(initial)
                self.sources["records"][1][field] = value
                self.write_inputs()
                self.assert_rejected_before_writes()
        self.sources = json.loads(initial)
        self.sources["count"] = 3
        self.write_inputs()
        self.assert_rejected_before_writes("count")

    def test_duplicate_json_keys_are_rejected_in_either_manifest(self):
        claims = json.dumps(self.claims).replace('"index": 7', '"index": 7, "index": 7')
        self.write_inputs(manifest_bytes=claims.encode())
        self.assert_rejected_before_writes("duplicate JSON")
        self.write_inputs()
        self.manifest.write_text(self.manifest.read_text().replace('"count": 2', '"count": 2, "count": 2'))
        self.assert_rejected_before_writes("duplicate JSON")

    def test_duplicate_member_names_including_ignored_members_are_rejected(self):
        for name, data in ((recovery.ARCHIVE_ROOT + "/viewer.html", b"extra"),
                           (recovery.ARCHIVE_ROOT + "/originals/synthetic-a.jpg", self.jpeg)):
            with self.subTest(name=name):
                self.write_inputs(extra=[(name, data)])
                self.assert_rejected_before_writes("duplicate ZIP")

    def test_path_traversal_absolute_backslash_empty_and_nul_names_are_rejected(self):
        for name in ("../escape.txt", "x/../escape.txt", "/escape.txt", "C:/escape.txt",
                     "x\\escape.txt", "x//escape.txt", "./escape.txt"):
            with self.subTest(name=name):
                self.write_inputs(extra=[(name, b"ignored but unsafe")])
                self.assert_rejected_before_writes("unsafe ZIP")
        self.write_inputs(extra=[("evilXname.txt", b"unsafe")])
        self.archive.write_bytes(self.archive.read_bytes().replace(b"evilXname.txt", b"evil\0name.txt"))
        self.assert_rejected_before_writes("unsafe ZIP")

    def test_symlink_special_and_file_directory_collisions_fail_even_if_not_whitelisted(self):
        for kind in (stat.S_IFLNK, stat.S_IFIFO):
            with self.subTest(kind=kind):
                info = zipfile.ZipInfo("unselected-link")
                info.create_system = 3
                info.external_attr = (kind | 0o777) << 16
                self.write_inputs(extra=[(info, b"../private")])
                self.assert_rejected_before_writes("symlink or special")
        self.write_inputs(extra=[("parent", b"file"), ("parent/child.txt", b"child")])
        self.assert_rejected_before_writes("collision")
        self.write_inputs(extra=[("parent", b"file"), ("parent/", b"")])
        self.assert_rejected_before_writes("duplicate ZIP")

    def test_archive_member_total_count_and_compression_limits_apply_before_writes(self):
        with zipfile.ZipFile(self.archive) as zipped:
            infos = zipped.infolist()
        limits = {"MAX_ARCHIVE_BYTES": self.archive.stat().st_size - 1,
                  "MAX_MEMBER_BYTES": max(i.file_size for i in infos) - 1,
                  "MAX_TOTAL_BYTES": sum(i.file_size for i in infos) - 1,
                  "MAX_MEMBERS": len(infos) - 1}
        for name, value in limits.items():
            with self.subTest(limit=name), mock.patch.object(recovery, name, value):
                self.assert_rejected_before_writes("limit|exceeds")
        self.write_inputs(extra=[("ignored-bomb.txt", b"0" * 100000)])
        self.assert_rejected_before_writes("expansion")

    def test_svg_rejects_active_external_alternate_encoding_and_invalid_geometry(self):
        text = self.svg.decode()
        invalid = [
            text.replace('<title>', '<script>').replace('</title>', '</script>'),
            text.replace('width="16"', 'onload="alert(1)" width="16"'),
            text.replace('fill="black"', 'fill="url(https://example.test/paint)"'),
            text.replace('<path ', '<path href="https://example.test/object" '),
            '<?xml-stylesheet href="https://example.test/style"?>' + text,
            '<!DOCTYPE svg [<!ENTITY x "expanded">]>' + text,
            text.replace('width="16"', 'width="17"'),
            text.replace('viewBox="0 0 16 12"', 'viewBox="1 0 16 12"'),
            text.replace('M1,1 14,1 14,10 1,10Z', ''),
            text.replace('M1,1 14,1 14,10 1,10Z', 'M1,1 14,1Z'),
            text.replace('M1,1 14,1 14,10 1,10Z', 'M1,1 14,1 14,10'),
            text.replace('M1,1 14,1 14,10 1,10Z', 'M1,1 99,1 14,10 1,10Z'),
            text.replace('M1,1 14,1 14,10 1,10Z', 'M1,1 1e309,1 14,10 1,10Z'),
            text.replace('<path fill="black" fill-rule="evenodd" d="M1,1 14,1 14,10 1,10Z"/>', ''),
            b'\xff\xfe' + text.encode('utf-16-le'),
            text.encode('utf-16-le'),
        ]
        for index, value in enumerate(invalid):
            with self.subTest(index=index):
                self.assets[recovery.ARCHIVE_ROOT + "/svg/41_synthetic-b.svg"] = value if isinstance(value, bytes) else value.encode()
                self.write_inputs()
                self.assert_rejected_before_writes("SVG")

    def test_existing_foreign_modified_missing_or_symlink_outputs_are_never_overwritten(self):
        for change in ("extra-file", "extra-dir", "modified", "missing", "symlink"):
            with self.subTest(change=change):
                self.output = self.build / change
                self.recover()
                source = self.output / "originals/synthetic-a.jpg"
                if change == "extra-file":
                    (self.output / "foreign.txt").write_text("keep this")
                elif change == "extra-dir":
                    (self.output / "foreign-dir").mkdir()
                elif change == "modified":
                    source.write_bytes(b"keep modified bytes")
                else:
                    source.unlink()
                    if change == "symlink":
                        source.symlink_to(self.manifest)
                with self.assertRaisesRegex(ValueError, "refusing overwrite"):
                    self.recover()
                if change == "extra-file":
                    self.assertEqual((self.output / "foreign.txt").read_text(), "keep this")
                if change == "modified":
                    self.assertEqual(source.read_bytes(), b"keep modified bytes")

    def test_output_must_stay_inside_build_without_symlink_parents_or_input_aliases(self):
        for output in (self.root / "canonical", self.build, recovery.ROOT / "reconstruction/results", self.build / ".." / "outside"):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "inside ignored build"):
                recovery.recover_archive(self.archive, manifest=self.manifest, output=output)
        self.build.mkdir()
        (self.build / "link").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            recovery.recover_archive(self.archive, manifest=self.manifest, output=self.build / "link/recovered")
        input_directory = self.build / "input"
        input_directory.mkdir()
        archive_inside = input_directory / "archive.zip"
        archive_inside.write_bytes(self.archive.read_bytes())
        with self.assertRaisesRegex(ValueError, "contain an input"):
            recovery.recover_archive(archive_inside, manifest=self.manifest, output=input_directory)

    def test_failed_output_write_rolls_back_only_its_own_files(self):
        original_open = Path.open

        def fail_svg(path, mode="r", *args, **kwargs):
            if mode == "xb" and path.suffix == ".svg":
                raise OSError("simulated full disk")
            return original_open(path, mode, *args, **kwargs)

        with mock.patch.object(Path, "open", fail_svg), self.assertRaisesRegex(OSError, "full disk"):
            self.recover()
        self.assertFalse(self.output.exists())
        self.assertFalse(self.build.exists())
        self.assertTrue(self.archive.is_file())
        self.assertTrue(self.manifest.is_file())

    def test_failed_write_does_not_delete_a_foreign_file_that_appears_in_output(self):
        original_open = Path.open

        def fail_after_foreign_file(path, mode="r", *args, **kwargs):
            if mode == "xb" and path.suffix == ".svg":
                with original_open(self.output / "foreign.txt", "w") as handle:
                    handle.write("must survive rollback")
                raise OSError("simulated write failure")
            return original_open(path, mode, *args, **kwargs)

        with mock.patch.object(Path, "open", fail_after_foreign_file), self.assertRaises(OSError):
            self.recover()
        self.assertEqual((self.output / "foreign.txt").read_text(), "must survive rollback")
        self.assertFalse((self.output / "audit.json").exists())

    def test_cli_prints_a_compact_audit_without_private_paths(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            recovery.main(["--archive", str(self.archive), "--manifest", str(self.manifest),
                           "--output", str(self.output), "--expected-sha256", hashlib.sha256(self.archive.read_bytes()).hexdigest()])
        result = json.loads(stream.getvalue())
        self.assertEqual(result["write_status"], "created")
        self.assertEqual(result["manual_review_queue_count"], 2)
        self.assertNotIn(str(self.root), stream.getvalue())


if __name__ == "__main__":
    unittest.main()

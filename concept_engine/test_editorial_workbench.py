"""Synthetic-only tests of the local editorial workflow and concurrent journal."""
import copy
import errno
import json
import multiprocessing
from pathlib import Path
import re
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request

from concept_engine import editorial_review as review
from concept_engine.editorial_server import ReviewApplication, make_server
from concept_engine.editorial_workflow import compare_packets, stage_declarations, write_artifact
from concept_engine import test_editorial_review as fixtures


def concurrent_append(paths, packet_raw, decision_raw, ledger, start, outcomes):
    """Runs in a separate process on both spawn-only Windows and POSIX."""
    start.wait(10)
    try:
        result = review.append_decisions(ledger, packet_raw, decision_raw, review.read_inputs(paths))
        outcomes.put(("appended", result["entries_appended"]))
    except Exception as exc:
        outcomes.put(("error", type(exc).__name__ + ":" + str(exc)))


class EditorialWorkbenchTest(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.EditorialReviewTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root, self.inputs = self.fixture.root, self.fixture.inputs
        self.packet_raw = review.encoded(self.fixture.packet)
        self.ledger = self.root / "local-decisions.jsonl"
        self.packet_path = self.root / "packet.json"
        self.packet_path.write_bytes(self.packet_raw)
        self.application = ReviewApplication(input_paths=self.fixture.paths, output_dir=self.root / "packet-output",
                                             ledger_path=self.ledger, packet_path=self.packet_path)

    def body(self):
        return {"decisions_text": review.encoded(self.fixture.completed()).decode()}

    def test_application_requires_two_distinct_explicit_steps_and_exact_bytes(self):
        before = {name: path.read_bytes() for name, path in self.fixture.paths.items()}
        state = self.application.state()
        self.assertEqual(state["report"]["total_tasks"], 2)
        self.assertIsNone(state["template"]["reviewer"]["human_self_attested"])
        body = self.body()
        proof = self.application.dispatch("validate", body)
        self.assertFalse(self.ledger.exists())
        append = {**body, "validation_ticket": proof["validation_ticket"], "confirm_append": False}
        with self.assertRaisesRegex(ValueError, "explicit_append"):
            self.application.dispatch("append", append)
        append["confirm_append"] = True
        append["decisions_text"] += "\n"
        with self.assertRaisesRegex(ValueError, "exact_validated"):
            self.application.dispatch("append", append)
        append["decisions_text"] = body["decisions_text"]
        result = self.application.dispatch("append", append)
        self.assertEqual(result["append"]["entries_appended"], 1)
        self.assertEqual(result["state"]["report"]["current_packet_self_attested_decisions"], 1)
        self.assertEqual(before, {name: path.read_bytes() for name, path in self.fixture.paths.items()})
        with self.assertRaisesRegex(ValueError, "explicit_append"):
            self.application.dispatch("append", append)

    def test_stale_ticket_or_packet_cannot_append_and_blank_templates_stay_unreviewed(self):
        blank = self.application.state()["template"]
        with self.assertRaisesRegex(ValueError, "self_attestation_incomplete"):
            self.application.dispatch("validate", {"decisions_text": review.encoded(blank).decode()})
        body = self.body(); proof = self.application.dispatch("validate", body)
        external = self.fixture.completed(index=1)
        review.append_decisions(self.ledger, self.packet_raw, review.encoded(external), self.inputs)
        original = self.ledger.read_bytes()
        with self.assertRaisesRegex(ValueError, "ledger_changed"):
            self.application.dispatch("append", {**body, "validation_ticket": proof["validation_ticket"], "confirm_append": True})
        self.assertEqual(self.ledger.read_bytes(), original)
        self.fixture.paths["references"].write_bytes(self.fixture.paths["references"].read_bytes() + b"\n")
        with self.assertRaises(ValueError):
            self.application.dispatch("validate", body)

    def test_postcommit_view_failure_keeps_successful_http_receipt_and_consumes_ticket(self):
        body = self.body()
        proof = self.application.dispatch("validate", body)
        server = make_server(self.application)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(3)))
        base = f"http://127.0.0.1:{server.server_port}"
        token = re.search(r'name="review-token" content="([^"]+)"', urllib.request.urlopen(base).read().decode())[1]
        append = {**body, "validation_ticket": proof["validation_ticket"], "confirm_append": True}
        request = urllib.request.Request(base + "/api/append", data=review.encoded(append),
            headers={"Content-Type": "application/json", "X-Review-Token": token, "Origin": base})
        with mock.patch.object(self.application, "state", side_effect=ValueError("input_bindings_changed")):
            response = urllib.request.urlopen(request)
            self.assertEqual(response.status, 200)
            result = json.load(response)
        self.assertEqual(result["status"], "appended_self_attested_decisions")
        self.assertEqual(result["state_refresh"], "failed")
        self.assertEqual(result["state_error"], "input_bindings_changed")
        self.assertIsNone(result["state"])
        self.assertEqual(result["append"]["entries_appended"], 1)
        raw = review.ledger_snapshot(self.ledger)
        self.assertEqual(result["append"]["ledger_sha256"], review.raw_digest(raw))
        self.assertEqual(len(review.read_ledger(raw)), 1)
        self.assertFalse(self.application.tickets)
        with self.assertRaisesRegex(ValueError, "explicit_append"):
            self.application.dispatch("append", append)
        self.assertEqual(review.ledger_snapshot(self.ledger), raw)

    def test_http_is_loopback_same_origin_token_bound_and_has_no_arbitrary_file_routes(self):
        server = make_server(self.application)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(3)))
        base = f"http://127.0.0.1:{server.server_port}"
        html = urllib.request.urlopen(base).read().decode()
        token = re.search(r'name="review-token" content="([^"]+)"', html)[1]
        def request(path, body=None, **headers):
            data = review.encoded(body) if body is not None else None
            default = {"Content-Type": "application/json", "X-Review-Token": token, "Origin": base}
            default.update(headers)
            return urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=default))
        self.assertEqual(json.load(request("/api/state"))["report"]["total_tasks"], 2)
        for headers in ({"X-Review-Token": "wrong"}, {"Origin": "https://attacker.example"}, {"Host": "attacker.example"}):
            with self.subTest(headers=headers), self.assertRaises(urllib.error.HTTPError) as rejected:
                request("/api/validate", self.body(), **headers)
            self.assertEqual(rejected.exception.code, 403)
        for path in ("/data/catalog.json", "/../../etc/passwd", "/api/apply"):
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as rejected:
                request(path)
            self.assertEqual(rejected.exception.code, 404)
        self.assertFalse(self.ledger.exists())

    def test_concurrent_processes_preserve_chain_and_existing_bytes(self):
        context = multiprocessing.get_context("spawn")
        event, outcomes = context.Event(), context.Queue()
        processes = []
        for reviewer_id in ("synthetic-first", "synthetic-second"):
            document = self.fixture.completed()
            document["reviewer"]["reviewer_id"] = reviewer_id
            process = context.Process(target=concurrent_append, args=(self.fixture.paths, self.packet_raw,
                review.encoded(document), self.ledger, event, outcomes))
            processes.append(process); process.start()
        event.set()
        for process in processes:
            process.join(15)
            if process.is_alive():
                process.terminate(); process.join()
                self.fail("Concurrent ledger process did not finish")
            self.assertEqual(process.exitcode, 0)
        self.assertEqual([outcomes.get(timeout=2)[0] for _ in processes], ["appended", "appended"])
        first = review.ledger_snapshot(self.ledger)
        entries = review.read_ledger(first)
        self.assertEqual([entry["sequence"] for entry in entries], [1, 2])
        third = self.fixture.completed(index=1)
        review.append_decisions(self.ledger, self.packet_raw, review.encoded(third), self.inputs)
        self.assertTrue(review.ledger_snapshot(self.ledger).startswith(first))

    def test_windows_range_is_consistent_and_unsupported_or_failed_lock_stops_append(self):
        with self.root.joinpath("range-fixture").open("w+b", buffering=0) as stream:
            events = []
            def locking(fd, mode, size):
                events.append((stream.tell(), mode, size))
            fake = mock.Mock(LK_NBLCK=2, LK_UNLCK=0, locking=locking)
            with mock.patch.object(review, "lock_backend", return_value="windows_byte_range"), mock.patch.object(review, "msvcrt", fake):
                with review.ledger_lock(stream):
                    stream.write(b"synthetic")
            self.assertEqual(events, [(0, 2, 1), (0, 0, 1)])
            broken = mock.Mock(LK_NBLCK=2, LK_UNLCK=0)
            broken.locking.side_effect = OSError(errno.ENOTSUP, "synthetic unsupported filesystem")
            with mock.patch.object(review, "lock_backend", return_value="windows_byte_range"), mock.patch.object(review, "msvcrt", broken):
                with self.assertRaisesRegex(ValueError, "lock_unavailable"):
                    with review.ledger_lock(stream):
                        self.fail("Unprotected body was executed")
        with mock.patch.object(review, "lock_backend", side_effect=ValueError("unsupported_ledger_lock_platform")):
            with self.assertRaisesRegex(ValueError, "unsupported_ledger_lock"):
                review.append_decisions(self.ledger, self.packet_raw, review.encoded(self.fixture.completed()), self.inputs)
        self.assertFalse(self.ledger.exists())

    def test_io_failure_restores_only_the_uncommitted_suffix(self):
        review.append_decisions(self.ledger, self.packet_raw, review.encoded(self.fixture.completed()), self.inputs)
        before = self.ledger.read_bytes()
        with mock.patch.object(review.os, "fsync", side_effect=[OSError("synthetic disk error"), None]):
            with self.assertRaises(OSError):
                review.append_decisions(self.ledger, self.packet_raw, review.encoded(self.fixture.completed(index=1)), self.inputs)
        self.assertEqual(before, self.ledger.read_bytes())
        self.assertEqual(len(review.read_ledger(before)), 1)

    def test_diff_keeps_old_decisions_historical_even_for_unchanged_items(self):
        review.append_decisions(self.ledger, self.packet_raw, review.encoded(self.fixture.completed()), self.inputs)
        # A change in one whole-file binding need not change individual items.
        self.fixture.documents["references"]["note"] = "Synthetic registry note"
        self.fixture.write_inputs(); current_inputs = review.read_inputs(self.fixture.paths)
        current = review.build_packet(current_inputs, fixtures.CREATED)
        diff = compare_packets(self.packet_raw, review.encoded(current), current_inputs, self.ledger.read_bytes())
        self.assertEqual(diff["counts"], {"exact_item_unchanged": 2})
        self.assertEqual(diff["changed_input_bindings"], ["references"])
        self.assertFalse(diff["historical_input_files_revalidated"])
        self.assertTrue(any(row["historical_decisions"] for row in diff["items"]))
        self.assertTrue(all(not row["approval_transferred"] for row in diff["items"]))
        with self.assertRaisesRegex(ValueError, "no_current_packet"):
            stage_declarations(review.encoded(current), self.ledger.read_bytes(), current_inputs,
                               expected_ledger_sha256=review.raw_digest(self.ledger.read_bytes()))
        changed = copy.deepcopy(self.fixture.packet)
        changed["items"][0]["statement"] = "Tampered historical content"
        with self.assertRaises(ValueError):
            compare_packets(review.encoded(changed), review.encoded(current), current_inputs)

    def test_stage_uses_latest_current_events_and_changes_only_annotation(self):
        first = self.fixture.completed()
        review.append_decisions(self.ledger, self.packet_raw, review.encoded(first), self.inputs)
        first_sha = review.read_ledger(self.ledger.read_bytes())[-1]["entry_sha256"]
        revised = self.fixture.completed(outcome="request_changes")
        revised["decisions"][0]["supersedes_entry_sha256"] = first_sha
        review.append_decisions(self.ledger, self.packet_raw, review.encoded(revised), self.inputs)
        raw = self.ledger.read_bytes()
        proposal = stage_declarations(self.packet_raw, raw, self.inputs, expected_ledger_sha256=review.raw_digest(raw))
        self.assertEqual(proposal["proposed_items"], 1)
        row = proposal["proposals"][0]
        self.assertEqual(row["allowed_changed_fields"], ["editorial_review_declarations"])
        self.assertEqual(len(row["declarations"]), 1)
        self.assertEqual(row["declarations"][0]["decision"]["decision"], "request_changes")
        self.assertNotEqual(row["declarations"][0]["entry_sha256"], first_sha)
        self.assertEqual(row["proposed_row"]["review_status"], "pending")
        self.assertFalse(proposal["apply_supported"])
        before = self.fixture.paths["claims"].read_bytes()
        with self.assertRaises(ValueError):
            write_artifact(self.fixture.paths["claims"], proposal, self.inputs)
        self.assertEqual(before, self.fixture.paths["claims"].read_bytes())
        with self.assertRaisesRegex(ValueError, "ledger_changed"):
            stage_declarations(self.packet_raw, raw + b"\n", self.inputs, expected_ledger_sha256=review.raw_digest(raw))


if __name__ == "__main__":
    unittest.main()

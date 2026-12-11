"""Failure-injection tests; no provider requests and no actual waiting."""
import copy
import io
import json
import tempfile
import time
import unittest
import urllib.error
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import patch

from concept_engine import bibliography_http as http
from concept_engine import discover_bibliography as discovery
from concept_engine import audit_online_bibliography as audit_module


def response(data):
    return io.BytesIO(json.dumps(data).encode())


def error(status, headers=None, body=None):
    return urllib.error.HTTPError("https://api.openalex.org/works?api_key=SECRET_VALUE", status,
        "SECRET_VALUE", headers or {}, response(body or {}))


class RetryTests(unittest.TestCase):
    def test_seconds_and_http_date(self):
        self.assertEqual(http.retry_after("31", now=100), 31)
        date = format_datetime(datetime.fromtimestamp(131, timezone.utc), usegmt=True)
        self.assertEqual(http.retry_after(date, now=100), 31)
        self.assertIsNone(http.retry_after("invalid"))
        self.assertIsNone(http.retry_after("nan"))

    def test_nonfinite_retry_budget_is_rejected(self):
        for value in (float("nan"), float("inf"), -1, 0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                http.get_json("https://api.openalex.org/works", max_elapsed=value)

    def test_429_waits_at_least_retry_after_and_preserves_recovered_failure(self):
        receipts = []
        with patch.object(http.urllib.request, "urlopen", side_effect=[
            error(429, {"Retry-After": "31"}, {"retryAfter": 39}), response({"results": []})]), \
                patch.object(http.time, "sleep") as sleep, patch.object(http.random, "uniform", return_value=0):
            result = http.get_json("https://api.openalex.org/works?api_key=SECRET_VALUE", observer=receipts.append)
        self.assertEqual(result, {"results": []})
        sleep.assert_called_once_with(39)
        self.assertEqual(receipts[0]["network_attempts"], 2)
        self.assertEqual(receipts[0]["attempt_errors"][0]["http_status"], 429)
        self.assertNotIn("SECRET_VALUE", json.dumps(receipts))

    def test_server_wait_larger_than_budget_is_not_shortened(self):
        with patch.object(http.urllib.request, "urlopen", side_effect=error(503, {"Retry-After": "3600"})) as call, \
                patch.object(http.time, "sleep") as sleep:
            result = http.get_json("https://api.openalex.org/works", max_elapsed=10)
        self.assertEqual(call.call_count, 1)
        sleep.assert_not_called()
        self.assertEqual(result["_http"]["stop_reason"], "retry_budget_exhausted")
        self.assertEqual(result["_http"]["retry_after_seconds"], 3600)

    def test_daily_budget_is_not_retried_and_reason_survives(self):
        with patch.object(http.urllib.request, "urlopen", side_effect=error(429, {}, {"reason": "daily_budget"})) as call, \
                patch.object(http.time, "sleep") as sleep:
            result = http.get_json("https://api.openalex.org/works")
        self.assertEqual(call.call_count, 1)
        sleep.assert_not_called()
        self.assertFalse(result["_http"]["retryable"])
        self.assertEqual(result["_http"]["stop_reason"], "daily_budget_exhausted")
        self.assertIsInstance(result["_http"]["recorded_at_unix"], float)

    def test_503_backoff_then_success(self):
        with patch.object(http.urllib.request, "urlopen", side_effect=[error(503), response({"results": []})]), \
                patch.object(http.time, "sleep") as sleep, patch.object(http.random, "uniform", return_value=0):
            self.assertEqual(http.get_json("https://api.openalex.org/works"), {"results": []})
        sleep.assert_called_once_with(2)

    def test_permanent_error_is_not_retried_or_echoed(self):
        with patch.object(http.urllib.request, "urlopen", side_effect=error(403, {}, {"message": "SECRET_VALUE"})) as call:
            result = http.get_json("https://api.openalex.org/works?api_key=SECRET_VALUE")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(result["_http"]["stop_reason"], "non_retryable_error")
        self.assertNotIn("SECRET_VALUE", json.dumps(result))

    def test_malformed_error_reason_does_not_crash_or_leak_body(self):
        with patch.object(http.urllib.request, "urlopen", side_effect=error(429, {}, {"reason": {}, "error": [], "message": "SECRET_VALUE"})):
            result = http.get_json("https://api.openalex.org/works", retries=0)
        self.assertEqual(result["_http"]["http_status"], 429)
        self.assertNotIn("SECRET_VALUE", json.dumps(result))

    def test_bad_json_then_recovery(self):
        with patch.object(http.urllib.request, "urlopen", side_effect=[io.BytesIO(b"not json"), response({})]), \
                patch.object(http.time, "sleep"):
            self.assertEqual(http.get_json("https://api.crossref.org/works"), {})


class CheckpointTests(unittest.TestCase):
    url = "https://api.openalex.org/works?search=cosmology&api_key=SECRET_VALUE"

    def test_successful_resume_has_same_payload_but_no_new_network_observation(self):
        with tempfile.TemporaryDirectory() as directory:
            first = http.JsonSession(directory)
            with patch.object(http.urllib.request, "urlopen", return_value=response({"results": [{"id": "W1"}]})):
                expected = first.get_json(self.url)
            resumed = http.JsonSession(directory)
            with patch.object(http.urllib.request, "urlopen") as call:
                self.assertEqual(resumed.get_json(self.url.replace("SECRET_VALUE", "DIFFERENT_KEY")), expected)
            call.assert_not_called()
            self.assertEqual(resumed.summary()["checkpoint_hits"], 1)
            self.assertEqual(resumed.receipts[0]["fetched_at_unix"], first.receipts[0]["fetched_at_unix"])
            self.assertNotIn("SECRET_VALUE", next(Path(directory).glob("*.json")).read_text())

    def test_corrupt_expired_and_future_checkpoints_are_refetched(self):
        for mutation in ("corrupt", "expired", "future"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                with patch.object(http.urllib.request, "urlopen", return_value=response({"results": []})):
                    http.JsonSession(directory).get_json(self.url)
                path = next(Path(directory).glob("*.json"))
                saved = json.loads(path.read_text())
                if mutation == "corrupt":
                    saved["response"] = {"results": [{"id": "FORGED"}]}
                else:
                    saved["receipt"]["fetched_at_unix"] = time.time() + (60 if mutation == "future" else -21601)
                path.write_text(json.dumps(saved))
                with patch.object(http.urllib.request, "urlopen", return_value=response({"results": [{"id": "FRESH"}]})) as call:
                    result = http.JsonSession(directory).get_json(self.url)
                self.assertEqual(call.call_count, 1)
                self.assertEqual(result["results"][0]["id"], "FRESH")

    def test_different_queries_cannot_reuse_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(http.urllib.request, "urlopen", return_value=response({"results": []})):
                http.JsonSession(directory).get_json(self.url)
            with patch.object(http.urllib.request, "urlopen", return_value=response({"results": []})) as call:
                http.JsonSession(directory).get_json(self.url.replace("cosmology", "holography"))
            self.assertEqual(call.call_count, 1)

    def test_failure_is_never_cached_and_other_provider_can_continue(self):
        with tempfile.TemporaryDirectory() as directory:
            session = http.JsonSession(directory, retries=0)
            with patch.object(http.urllib.request, "urlopen", side_effect=[error(429), response({"message": {"items": []}})]) as call:
                self.assertIn("_error", session.get_json(self.url))
                pending = session.get_json(self.url.replace("cosmology", "holography"))
                self.assertEqual(pending["_http"]["source"], "deferred")
                self.assertNotIn("_error", session.get_json("https://api.crossref.org/works"))
            self.assertEqual(call.call_count, 2)
            self.assertEqual(len(list(Path(directory).glob("*.json"))), 1)
            self.assertEqual(session.summary()["deferred_calls"], 1)

    def test_checkpoint_age_cannot_be_extended_beyond_policy(self):
        with self.assertRaises(ValueError):
            http.JsonSession(max_age=21601)

    def test_malformed_cache_envelope_is_refetched(self):
        with tempfile.TemporaryDirectory() as directory:
            session = http.JsonSession(directory)
            path = session._cache_path(http.public_url(self.url))
            path.write_text('{"receipt": [], "response": {}}')
            with patch.object(http.urllib.request, "urlopen", return_value=response({"results": []})) as call:
                self.assertEqual(session.get_json(self.url), {"results": []})
            self.assertEqual(call.call_count, 1)

    def test_provider_rejected_200_payload_is_removed_before_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            session = http.JsonSession(directory)
            with patch.object(http.urllib.request, "urlopen", return_value=response({"unexpected": []})):
                rows, failure = discovery.openalex_rows("cosmology", 20, transport=session)
            self.assertEqual(rows, [])
            self.assertIsNotNone(failure)
            self.assertEqual(list(Path(directory).glob("*.json")), [])
            self.assertEqual(session.receipts[0]["payload_validation"], "rejected")

    def test_crossref_projection_preserves_every_consumed_field_without_abstracts(self):
        record = {"DOI": "10.1234/one", "URL": "https://doi.org/10.1234/one", "title": ["One"],
                  "issued": {"date-parts": [[2000]]}, "author": [{"family": "Author"}],
                  "language": "en", "abstract": "UNNEEDED_FULL_ABSTRACT", "reference": [{"unstructured": "unneeded"}]}
        payload = {"message": {"items": [record]}}
        with patch.object(discovery, "get_json", return_value=copy.deepcopy(payload)):
            original = discovery.crossref_rows("cosmology", 20)
        with tempfile.TemporaryDirectory() as directory:
            session = http.JsonSession(directory)
            with patch.object(http.urllib.request, "urlopen", return_value=response(payload)):
                projected = discovery.crossref_rows("cosmology", 20, transport=session)
            self.assertEqual(projected, original)
            saved = next(Path(directory).glob("*.json")).read_text()
            self.assertNotIn("UNNEEDED_FULL_ABSTRACT", saved)
            self.assertNotIn('"reference"', saved)
            self.assertEqual(projected[0][0]["provider_metadata"]["language"], "en")
            receipt = session.receipts[0]
            self.assertEqual(receipt["representation"], http.CROSSREF_REPRESENTATION)
            self.assertEqual(receipt["network_response_sha256"], http.digest(payload))
            self.assertNotEqual(receipt["network_response_sha256"], receipt["response_sha256"])

    def test_old_raw_or_rehashed_nonprojected_cache_is_never_reused(self):
        url = "https://api.crossref.org/works?query.bibliographic=cosmology&rows=20"
        for mutation in ("old_schema", "injected_abstract"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                with patch.object(http.urllib.request, "urlopen", return_value=response({"message": {"items": [{"title": ["One"]}]}})):
                    http.JsonSession(directory).get_json(url)
                path = next(Path(directory).glob("*.json"))
                entry = json.loads(path.read_text())
                if mutation == "old_schema":
                    entry["schema"] = "keum.bibliography.http-checkpoint.v1"
                else:
                    entry["response"]["message"]["items"][0]["abstract"] = "UNNEEDED_FULL_ABSTRACT"
                    entry["receipt"]["response_sha256"] = http.digest(entry["response"])
                path.write_text(json.dumps(entry))
                with patch.object(http.urllib.request, "urlopen", return_value=response({"message": {"items": []}})) as call:
                    http.JsonSession(directory).get_json(url)
                self.assertEqual(call.call_count, 1)
                self.assertNotIn("UNNEEDED_FULL_ABSTRACT", path.read_text())


class DiscoveryReceiptTests(unittest.TestCase):
    topics = {"Cosmology": ["physical cosmology"]}

    def complete_report(self, directory):
        session = http.JsonSession(directory)
        with patch.object(discovery, "TOPICS", self.topics), \
                patch.object(http.urllib.request, "urlopen", side_effect=[
                    response({"results": []}), response({"message": {"items": []}})]):
            return discovery.discover([], [], online=True, pause=0, transport=session)

    def test_resumed_report_retains_full_query_coverage_and_no_new_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            first = self.complete_report(directory)
            session = http.JsonSession(directory)
            with patch.object(discovery, "TOPICS", self.topics), patch.object(http.urllib.request, "urlopen") as call:
                resumed = discovery.discover([], [], online=True, pause=0, transport=session)
            call.assert_not_called()
            self.assertEqual(resumed["request_summary"]["provider_calls"], {"crossref": 1, "openalex": 1})
            self.assertEqual(resumed["request_summary"]["transport"]["checkpoint_hits"], 2)
            self.assertEqual(first["candidate_count"], resumed["candidate_count"])
            with patch.object(audit_module, "TOPICS", self.topics):
                self.assertEqual(audit_module.audit_http_receipts(resumed), [])

    def test_missing_duplicate_stale_or_failed_receipt_never_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            original = self.complete_report(directory)
        for kind in ("missing", "duplicate", "stale", "failed", "hash", "false_counts"):
            with self.subTest(kind=kind):
                report = copy.deepcopy(original)
                if kind == "missing":
                    report["http_requests"].pop()
                elif kind == "duplicate":
                    report["http_requests"][1] = report["http_requests"][0]
                elif kind == "stale":
                    report["http_requests"][0]["fetched_at_unix"] = time.time() - 21601
                elif kind == "failed":
                    report["http_requests"][0]["http_status"] = 429
                elif kind == "hash":
                    report["http_requests"][0]["response_sha256"] = "missing"
                else:
                    report["request_summary"]["transport"]["checkpoint_hits"] = 48
                with patch.object(audit_module, "TOPICS", self.topics):
                    self.assertTrue(audit_module.audit_http_receipts(report))


if __name__ == "__main__":
    unittest.main()

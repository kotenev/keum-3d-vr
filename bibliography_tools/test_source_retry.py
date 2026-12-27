"""Offline contract tests for the strict passage-source retry step."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import source_retry as sr
from concept_engine.check_page_sources import MAX_SOURCE_BYTES, POLICY, cache_path


def report(errors=None, cached=()):
    """Three synthetic HTML sources in the v1 source-check report format."""
    rows = []
    for i in range(3):
        row = dict(review_id=f"review-{i}", reference_id=f"ref-{i}", concept_id=i + 1,
                   locator_kind="html_section", source_url=f"https://example.org/{i}.html",
                   source_version_pinned=True, passage_anchor_representation="exact_token_digest",
                   scientific_support_established=False, whole_work_reviewed=False, ledger_modified=False)
        error = (errors or {}).get(i)
        if error:
            row.update(status="blocked", error="source_http_error" if isinstance(error, int) else error)
            if isinstance(error, int):
                row["http_status"] = error
        else:
            raw = row["source_url"].encode()
            row.update(status="matched_section_excerpt", observed_sha256=hashlib.sha256(raw).hexdigest(),
                       source_bytes=len(raw), digest_match=True, paragraph_locator_verified=False,
                       source_origin="local_cache" if i in cached else "https_download",
                       heading_match="exact_normalized_heading", excerpt_match="exact_normalized_text_within_heading_scope")
        rows.append(row)
    counts = Counter(r["status"] for r in rows)
    return dict(schema="keum.page-source-checks.v1", mode="online", policy=POLICY,
                checked_reviews=3, results=rows, status_counts=dict(counts),
                source_origins=dict(Counter(r["source_origin"] for r in rows if "source_origin" in r)),
                unique_source_representations=3, failed_source_representations=counts["blocked"],
                max_source_bytes=MAX_SOURCE_BYTES, matched_count=3 - counts["blocked"],
                blocked_count=counts["blocked"], ledger_modified=False, scientific_claims_approved=0,
                new_passage_reviews=0)


class SourceRetryTests(unittest.TestCase):
    def exercise(self, *steps, success=False, final=None):
        paths, caches, delays = [], [], []

        def invoke(path, cache):
            code, document = steps[len(paths)]
            self.assertNotIn(path, paths)
            self.assertNotEqual(path, output)
            self.assertFalse(path.exists())
            cache.mkdir(parents=True, exist_ok=True)
            if caches:
                self.assertEqual(cache, caches[0])
                self.assertTrue(any(cache.iterdir()), "successful downloads must survive retries")
            else:
                self.assertFalse(any(cache.iterdir()), "each job must start with an isolated cache")
            paths.append(path)
            caches.append(cache)
            if isinstance(document, dict):
                for row in document.get("results", []):
                    if row.get("source_origin") == "https_download":
                        item = cache_path(cache, dict(source_url=row["source_url"], locator={"kind": "html_section"}))
                        item.write_bytes(row["source_url"].encode())
                path.write_text(json.dumps(document))
            elif document is not None:
                path.write_text(document)
            return code

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "page-source-checks.json"
            code = sr.run(output, invoke=invoke, sleep=delays.append)
            self.assertEqual(code == 0, success)
            self.assertEqual(len(paths), len(steps))
            self.assertEqual(len(delays), len(steps) - 1)
            self.assertTrue(all(delay > 0 for delay in delays))
            self.assertFalse(caches[0].exists(), "temporary source bytes must not be published")
            if final is not None:
                self.assertEqual(json.loads(output.read_bytes()), final)

    def test_complete_first_pass(self):
        self.exercise((0, report()), success=True, final=report())

    def test_incomplete_second_report_cannot_replace_the_first(self):
        first = report({1: "source_timeout"})
        self.exercise((2, first), (0, {}), final=first)

    def test_transient_failures_recover_with_cached_successes(self):
        for error in ("source_network_error", "source_timeout", 408, 429, 500, 502, 503, 504):
            with self.subTest(error=error):
                first = report({1: error, 2: "source_network_error"})
                second = report({2: "source_timeout"}, cached={0})
                last = report(cached={0, 1})
                self.exercise((2, first), (2, second), (0, last), success=True, final=last)

    def test_exhaustion_preserves_last_failure(self):
        failures = [report({2: error}, cached={0, 1} if index else ())
                    for index, error in enumerate((503, "source_timeout", 429, "source_network_error"))]
        self.exercise(*[(2, r) for r in failures], final=failures[-1])

    def test_mixed_permanent_failure_stops_immediately(self):
        for error in (403, 404, 501, "source_sha256_mismatch", "local_cache_io_error",
                      "pdf_tool_timeout", "excerpt_not_found_in_declared_html_section"):
            with self.subTest(error=error):
                self.exercise((2, report({1: error, 2: "source_network_error"})))

    def test_exit_status_and_report_must_agree(self):
        failed = report({2: "source_timeout"})
        for code, payload in ((0, failed), (2, report()), (1, failed), (7, report()), (2, None),
                              (0, "{"), (2, {}), (2, dict(failed, checked_reviews=4)),
                              (0, dict(report(), results=[])), (0, dict(report(), blocked_count=1))):
            with self.subTest(code=code, case=str(payload)[:50]):
                self.exercise((code, payload))

    def test_retry_cannot_substitute_sources_or_lose_cache_continuity(self):
        first = report({2: "source_timeout"})
        for index, key, value in ((2, "source_url", "https://example.org/other.html"),
                                  (2, "review_id", "other"), (0, "observed_sha256", "a" * 64)):
            with self.subTest(key=key):
                changed = report(cached={0, 1})
                changed["results"][index][key] = value
                self.exercise((2, first), (0, changed))
        for cached in ({1}, {0, 1, 2}):
            with self.subTest(cached=cached):
                self.exercise((2, first), (0, report(cached=cached)))
        self.exercise((2, first), (2, report({0: "source_timeout"}, cached={1})))

    def test_real_cache_only_downloads_missing_sources_and_rechecks_prior_hits(self):
        from unittest.mock import patch
        from concept_engine import check_page_sources as checker
        from concept_engine.test_check_page_sources import SourceReproductionTest

        fixture = SourceReproductionTest()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        first = fixture.html_row()
        second = dict(first, id="PAGE-2", source_url="https://example.org/other")
        doc = {"schema": "keum.page-attributions.v1", "reviews": [first, second]}
        sample = b"<h2>What is the evidence?</h2><p>A short exact located passage</p>"

        def invoke(path, cache):
            data = checker.check_sources(doc, fixture.catalog, fixture.refs, cache, online=True)
            path.write_text(json.dumps(data))
            return 2 if data["blocked_count"] else 0

        with patch.object(checker, "_download", side_effect=[
                sample, checker.SourceCheckError("source_network_error"), sample]) as download, \
                patch.object(checker, "_check_html", wraps=checker._check_html) as check:
            output = fixture.cache / "summary.json"
            self.assertEqual(sr.run(output, invoke=invoke, sleep=lambda _: None), 0)
            self.assertEqual([call.args[0] for call in download.call_args_list],
                             [first["source_url"], second["source_url"], second["source_url"]])
            self.assertEqual(check.call_count, 3)
            self.assertEqual(json.loads(output.read_bytes())["matched_count"], 2)

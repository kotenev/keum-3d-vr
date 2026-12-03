import unittest
import copy
import json
import tempfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from concept_engine import discover_bibliography as d
from concept_engine.discovery_identity import audit_candidates, normalized_doi, record_dois

class DiscoveryTest(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(d.normalize("Теория — A"), "теория a")
        self.assertEqual(d.keys({"doi":"https://doi.org/10.1/ABC"})[0],("doi","10.1/abc"))

    def test_offline(self):
        with patch.object(d,"openalex_rows") as provider:
            report=d.discover([{"id":1,"name":"X","category":"Космология"}],[])
            provider.assert_not_called()
        self.assertEqual(report["candidate_count"],0)
        self.assertEqual(len(report["concept_queue"]),1)

    def test_deduplication(self):
        row={"title":"Test","year":2020,"doi":"10.1/test","url":"https://doi.org/10.1/test"}
        with patch.object(d,"TOPICS",{"Космология":["x","y"]}), patch.object(d,"openalex_rows",return_value=([row],None)), patch.object(d,"crossref_rows",return_value=([row],None)):
            report=d.discover([{"id":1,"name":"X","category":"Космология"}],[],True,pause=0)
        self.assertEqual(report["candidate_count"],1)
        self.assertEqual(report["candidates"][0]["status"],"manual_review_required")


class ConservativeDiscoveryTest(unittest.TestCase):
    catalog = [{"id":1,"name":"History","category":"History"}]

    def row(self, **changes):
        value = {"title":"Magic and Mysticism", "author":"Arthur Versluis", "year":2007,
                 "doi":"10.5040/9798216402510", "url":"https://doi.org/10.5040/9798216402510",
                 "type":"book"}
        value.update(changes)
        return value

    def discover(self, rows, others=(), refs=(), queries=("one", "two")):
        with patch.object(d,"TOPICS",{"History":list(queries)}), \
             patch.object(d,"openalex_rows",return_value=(list(rows),None)), \
             patch.object(d,"crossref_rows",return_value=(list(others),None)):
            return d.discover(self.catalog,list(refs),True,pause=0)

    def test_equal_title_year_different_authors_and_dois_are_retained(self):
        x = self.row()
        y = self.row(author="Another Writer",doi="10.1234/other",url="https://doi.org/10.1234/other")
        report = self.discover([x,y])
        self.assertEqual(report["candidate_count"],2)
        self.assertEqual(report["counts"]["unique_normalized_dois"],2)
        self.assertEqual(report["counts"]["complete_title_author_year_signatures"],2)

    def test_differing_doi_same_metadata_never_fused_through_doi_less_bridge(self):
        x = self.row()
        y = self.row(doi="10.1234/other",url="https://doi.org/10.1234/other")
        bridge = self.row(doi=None,url="https://openalex.org/W655601060")
        report = self.discover([x,bridge,y])
        self.assertEqual(report["candidate_count"],3)
        self.assertTrue(any(q["relation"]=="same_metadata_distinct_doi"
                            for q in report["identity_review_queue"]))

    def test_versluis_subtitle_is_review_cue_not_second_verified_work(self):
        full = self.row(doi=None,url="https://openalex.org/W655601060",
                        title="Magic and mysticism: an introduction to Western esotericism")
        report = self.discover([full],[self.row()])
        self.assertEqual(report["candidate_count"],2)
        self.assertEqual(report["counts"]["unique_normalized_dois"],1)
        self.assertIsNone(report["counts"]["independent_work_count"])
        self.assertEqual(report["identity_review_queue"][0]["relation"],"subtitle_alias_candidate")

    def test_review_is_preserved_as_separate_publication(self):
        review = self.row(author="Michael D. Bailey", type="book-review",
                          doi="10.1353/mrw.0.0145",url="https://doi.org/10.1353/mrw.0.0145")
        report = self.discover([self.row(),review])
        self.assertEqual(report["candidate_count"],2)
        self.assertEqual(report["identity_review_queue"],[])

    def test_same_doi_conflicting_author_blocks_candidate_and_retains_observations(self):
        a = self.row(author="A Writer")
        b = self.row(author="B Writer")
        incomplete = self.row(author=None)
        report = self.discover([a,incomplete],[b])
        self.assertEqual(report["candidate_count"],1)
        row = report["candidates"][0]
        self.assertEqual(row["status"],"blocked_identity_conflict")
        self.assertIn("author",{x["field"] for x in row["identity_conflicts"]})
        self.assertEqual(len(row["metadata_variants"]),3)

    def test_conflicting_doi_fields_block_instead_of_choosing_first(self):
        report = self.discover([self.row(url="https://doi.org/10.1234/other")])
        self.assertEqual(report["candidates"][0]["status"],"blocked_identity_conflict")
        self.assertEqual(report["counts"]["conflicting_identifier_records"],1)
        self.assertEqual(report["counts"]["unique_normalized_dois"],2)

    def test_stable_ids_and_full_report_are_order_independent(self):
        a = self.row()
        b = self.row(title="Other",doi=None,url="https://example.org/b")
        c = self.row(title="Magic and Mysticism: An Introduction to Western Esotericism")
        first = self.discover([a,b],[c],queries=("one","two"))
        second = self.discover([b,a],[c],queries=("two","one"))
        self.assertEqual(first,second)
        original_id = first["candidates"][next(i for i,r in enumerate(first["candidates"]) if r.get("doi"))]["id"]
        extended = self.discover([a,b,self.row(title="New",doi="10.1234/new",url="https://doi.org/10.1234/new")],[c])
        self.assertIn(original_id,{r["id"] for r in extended["candidates"]})
        self.assertTrue(original_id.startswith("candidate-sha256-"))

    def test_complete_metadata_and_provider_alternatives_survive(self):
        sparse = self.row(author=None, provider="openalex",provider_id="W1",
                          provider_metadata={"authorships":[],"publication_year":2007})
        full = self.row(title="Magic and Mysticism: An Introduction to Western Esotericism",
                        provider="crossref",provider_metadata={"ISBN":["9780742558366"],"publisher":"Rowman & Littlefield"})
        report = self.discover([sparse],[full])
        row = report["candidates"][0]
        self.assertEqual(row["author"],"Arthur Versluis")
        self.assertEqual(row["title"],full["title"])
        self.assertEqual(row["providers"],["crossref","openalex"])
        self.assertEqual(row["metadata_variants"][0]["provider_metadata"]["ISBN"],["9780742558366"])
        self.assertEqual(len(row["source_observations"]),2)
        self.assertEqual(row["identity_conflicts"],[])

    def test_existing_different_doi_is_not_silently_removed(self):
        reference = self.row(id="R",doi="10.1234/existing",url="https://doi.org/10.1234/existing")
        report = self.discover([self.row()],refs=[reference])
        self.assertEqual(report["candidate_count"],1)
        self.assertTrue(any(q["relation"]=="same_metadata_distinct_doi" for q in report["identity_review_queue"]))

    def test_existing_same_doi_keeps_provenance_and_conflicts(self):
        reference = self.row(id="R")
        good = self.discover([self.row()],refs=[reference])
        self.assertEqual(good["candidate_count"],0)
        self.assertEqual(good["already_indexed_observations"][0]["existing_reference_ids"],["R"])
        bad = self.discover([self.row(author="Different Author")],refs=[reference])
        self.assertEqual(bad["candidate_count"],1)
        self.assertEqual(bad["candidates"][0]["status"],"blocked_identity_conflict")

    def test_old_snapshot_audit_does_not_mutate_or_reassign_ids(self):
        rows = [self.row(id="candidate-00185"),self.row(id="candidate-02204",doi=None,
                url="https://openalex.org/W655601060", title="Magic and mysticism: an introduction to Western esotericism")]
        before = copy.deepcopy(rows)
        report = audit_candidates(rows)
        self.assertEqual(rows,before)
        self.assertEqual(report["candidate_records"],2)
        self.assertIsNone(report["independent_work_count"])
        self.assertEqual(report["identity_review_queue"][0]["left"],"candidate:candidate-00185")

    def test_arbitrary_url_with_doi_text_is_not_identifier(self):
        self.assertEqual(record_dois({"url":"https://example.org/10.1234/fake"}),())
        self.assertIsNone(normalized_doi("https://example.org/10.1234/fake"))
        self.assertEqual(normalized_doi("https://DX.DOI.ORG/10.1234/AbC?tracking=yes#fragment"),"10.1234/abc")
        self.assertEqual(normalized_doi("doi:10.1234/ABC"),"10.1234/abc")

    def test_api_error_reports_status_without_exposing_api_key(self):
        secret = "SHOULD_NEVER_APPEAR"
        with patch.object(d,"get_json",return_value={"_error":"HTTP Error 429: https://api.openalex.org/works?api_key="+secret}):
            rows,error=d.openalex_rows("history",3)
        self.assertEqual(rows,[])
        self.assertEqual(error["http_status"],429)
        self.assertTrue(error["retryable"])
        self.assertNotIn(secret,json.dumps(error))

    def test_malformed_provider_response_is_an_error_not_empty_success(self):
        with patch.object(d,"get_json",return_value={"unexpected":[]}):
            self.assertEqual(d.crossref_rows("history",3)[1]["error_type"],"invalid_response")
            self.assertEqual(d.openalex_rows("history",3)[1]["error_type"],"invalid_response")
        with patch.object(d,"get_json",return_value={"message":{"items":[{"issued":{"date-parts":[[]]}}]}}):
            self.assertEqual(d.crossref_rows("history",3)[1]["error_type"],"invalid_response")
        with patch.object(d,"get_json",return_value={"results":[{"authorships":[None]}]}):
            self.assertEqual(d.openalex_rows("history",3)[1]["error_type"],"invalid_response")

    def test_strict_cli_preserves_report_before_failing_provider_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/"data").mkdir()
            (root/"data/catalog.json").write_text(json.dumps(self.catalog))
            (root/"data/references.json").write_text('{"records":[]}')
            output = root/"result.json"
            with patch.object(d,"ROOT",root), patch.object(d,"TOPICS",{"History":["one"]}), \
                 patch.object(d,"openalex_rows",return_value=([],d._provider_error("openalex",{"_error":"HTTP Error 429"}))), \
                 patch.object(d,"crossref_rows",return_value=([self.row()],None)), \
                 patch("sys.argv",["discover", "--online", "--fail-on-provider-error", "--output",str(output)]), \
                 patch.object(d.time,"sleep"), redirect_stdout(StringIO()):
                status = d.main()
            self.assertEqual(status,2)
            report=json.loads(output.read_text())
            self.assertEqual(report["candidate_count"],1)
            self.assertEqual(report["errors"][0]["http_status"],429)
            self.assertEqual(report["request_summary"]["failed_calls"],1)

    def test_provider_bibliographic_metadata_preserved(self):
        deposited = {"DOI":"10.1234/book","title":["Book"],"subtitle":["Subtitle"],
                     "URL":"https://doi.org/10.1234/book","issued":{"date-parts":[[2007]]},
                     "author":[{"given":"Arthur","family":"Versluis"}],"ISBN":["9780742558366"],
                     "publisher":"Publisher","type":"book"}
        with patch.object(d,"get_json",return_value={"message":{"items":[deposited]}}):
            rows,error = d.crossref_rows("history",3)
        self.assertIsNone(error)
        self.assertEqual(rows[0]["provider_metadata"],deposited)


class ConceptRoutingTest(unittest.TestCase):
    def test_phyllotaxis_cross_category_and_generic_spiral_exclusion(self):
        concepts = [
            {"id": 577, "name": "Phyllotaxis spiral parastichies", "category": "geometry"},
            {"id": 579, "name": "Symbolic inward spiral", "category": "spirals"},
        ]
        rows = [
            {"id": "plant", "title": "Mathematical Phyllotaxis", "categories": ["spirals"]},
            {"id": "generic", "title": "Spiral geometry", "categories": ["geometry"]},
            {"id": "symbol", "title": "Symbolic inward spiral", "categories": ["spirals"]},
        ]
        queues = d.rank_concept_queue(concepts, rows)
        self.assertEqual(queues[0]["candidate_ids"], ["plant"])
        self.assertEqual(queues[1]["candidate_ids"], ["symbol"])
        self.assertEqual(queues[0]["routing_evidence"][0]["matched_title_terms"], ["phyllotaxis"])
        self.assertFalse(queues[0]["routing_evidence"][0]["same_category"])
        self.assertEqual(queues, d.rank_concept_queue(concepts, list(reversed(rows))))

    def test_empty_queue_does_not_invent_relevance(self):
        result = d.rank_concept_queue(
            [{"id": 1, "name": "Unknown", "category": "X"}],
            [{"id": "a", "title": "Another title", "categories": ["X"], "queries": ["Unknown"]}])
        self.assertEqual(result[0]["candidate_ids"], [])
        self.assertEqual(result[0]["status"], "targeted_search_required")

    def test_variant_and_limit_do_not_mutate_candidates(self):
        rows = [{"id": str(i), "title": "Other", "metadata_variants": [{"title": "Phyllotaxis"}]}
                for i in range(60)]
        original = copy.deepcopy(rows)
        result = d.rank_concept_queue([{"id": 1, "name": "Phyllotaxis", "category": "X"}], rows)
        self.assertEqual(result[0]["matched_count"], 60)
        self.assertEqual(len(result[0]["candidate_ids"]), 50)
        self.assertEqual(rows, original)


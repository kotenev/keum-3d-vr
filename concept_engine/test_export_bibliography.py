import json
from pathlib import Path
import tempfile
import unittest
from concept_engine.export_bibliography import export


class CitationExportTest(unittest.TestCase):
    def test_url_only_doi_is_exported_in_every_format_without_status_promotion(self):
        record = {"id": "legacy", "author": "A. Author", "title": "Legacy paper",
                  "year": "2005", "url": "https://doi.org/10.1103/RevModPhys.77.137?ref=library#abstract",
                  "verification": "bibliographic-search", "source_type": "peer-reviewed"}
        with tempfile.TemporaryDirectory() as tmp:
            export([record], Path(tmp))
            self.assertIn("doi = {10.1103/revmodphys.77.137}", (Path(tmp)/"keum.bib").read_text())
            self.assertIn("DO  - 10.1103/revmodphys.77.137", (Path(tmp)/"keum.ris").read_text())
            item = json.loads((Path(tmp)/"keum.csl.json").read_text())[0]
        self.assertEqual(item["DOI"], "10.1103/revmodphys.77.137")
        self.assertEqual(item["note"], "bibliographic-search")
        self.assertNotIn("doi", record)

    def test_conflicting_doi_is_not_silently_exported(self):
        record = {"id": "conflict", "doi": "10.1234/one", "url": "https://doi.org/10.1234/two"}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Conflicting DOI"):
                export([record], Path(tmp))

    def test_chapter_is_not_exported_as_book_or_generic_document(self):
        record = {"id":"chapter", "author":"Ada Smith; Bob Jones", "title":"A {chapter}", "year":"2020", "url":"https://doi.org/10.1234/x", "doi":"10.1234/x", "source_type":"scientific-chapter", "publication_type":"book-chapter", "container_title":"Collected papers", "pages":"25–40", "verification":"editor-reviewed-metadata", "container_isbn":["9780306406157"]}
        with tempfile.TemporaryDirectory() as tmp:
            export([record], Path(tmp))
            bib=(Path(tmp)/"keum.bib").read_text(); ris=(Path(tmp)/"keum.ris").read_text(); item=json.loads((Path(tmp)/"keum.csl.json").read_text())[0]
        self.assertIn("@incollection{chapter", bib)
        self.assertIn("booktitle = {Collected papers}", bib)
        self.assertIn("author = {Ada Smith and Bob Jones}", bib)
        self.assertIn(r"A \{chapter\}", bib)
        self.assertIn("TY  - CHAP", ris)
        self.assertEqual(ris.count("AU  - "), 2)
        self.assertEqual(item["type"], "chapter")
        self.assertEqual(item["page"], "25–40")
        self.assertNotIn("ISBN", item)

    def test_editor_is_preserved_and_journal_type_overrides_context_role(self):
        base={"year":"2020", "url":"https://example.org", "verification":"editor-reviewed-metadata"}
        records=[{**base,"id":"edited","title":"A book","author":"Ada Smith; Bob Jones","editor":"Ada Smith; Bob Jones","contributor_role":"editor","publication_type":"edited-book","source_type":"academic-book"},
                 {**base,"id":"journal","title":"History paper","author":"A. Smith","publication_type":"journal-article","source_type":"historical-secondary","container_title":"Historical Journal","volume":"2","issue":"3"}]
        with tempfile.TemporaryDirectory() as tmp:
            export(records, Path(tmp)); items=json.loads((Path(tmp)/"keum.csl.json").read_text())
        self.assertNotIn("author", items[0]); self.assertEqual(len(items[0]["editor"]),2)
        self.assertEqual(items[1]["type"],"article-journal")
        self.assertEqual(items[1]["container-title"],"Historical Journal")


if __name__ == "__main__":
    unittest.main()

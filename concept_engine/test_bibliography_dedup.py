import unittest
from bibliography_dedup import audit

class DuplicateAuditTests(unittest.TestCase):
    def test_preserve_editions(self):
        rows=[{"id":"a","title":"A Book","author":"A. Author","year":"1900"},
              {"id":"b","title":"A book","author":"A Author","year":"2000"}]
        result=audit(rows)
        self.assertEqual(len(result["same_title_author_candidates"]),1)
        self.assertEqual(result["same_title_author_year_candidates"],[])
        self.assertIsNone(result["work_count_verified"])
        self.assertEqual(len(rows),2)
    def test_doi_normalization(self):
        rows=[{"id":"a","doi":"10.1234/ABC"},{"id":"b","url":"https://doi.org/10.1234/abc"}]
        result=audit(rows)
        self.assertEqual(result["unique_doi_count"],1)
        self.assertEqual(len(result["doi_duplicate_groups"]),1)
    def test_isbn_checksum_and_conversion(self):
        from bibliography_dedup import isbn13
        self.assertEqual(isbn13("0-306-40615-2"),"9780306406157")
        self.assertIsNone(isbn13("9780306406158"))
    def test_same_title_distinct_doi_not_merged(self):
        from bibliography_dedup import identity_audit
        rows=[{"id":"a","title":"Same","author":"A","doi":"10.1234/a"},
              {"id":"b","title":"Same","author":"A","doi":"10.1234/b"}]
        self.assertEqual(identity_audit(rows)["provisional_work_count"],2)
    def test_transitive_conflict(self):
        from bibliography_dedup import identity_audit
        rows=[{"id":i} for i in ("a","b","c")]
        def d(a,b,relation):
            return {"left":a,"right":b,"relation":relation,"reason":"test","evidence_urls":["https://example.org"],"reviewed_at":"2026-12-03"}
        result=identity_audit(rows,[d("a","c","distinct_work"),d("a","b","same_work"),d("b","c","same_work")])
        self.assertEqual(result["provisional_work_count"],2)
        self.assertEqual(len(result["conflicts"]),1)
    def test_same_work_different_editions(self):
        from bibliography_dedup import identity_audit
        rows=[{"id":"a","year":"1878"},{"id":"b","year":"1900"}]
        d={"left":"a","right":"b","relation":"same_work","reason":"catalog","evidence_urls":["https://example.org"],"reviewed_at":"2026-12-03"}
        self.assertEqual(identity_audit(rows,[d])["provisional_work_count"],1)
        self.assertEqual(len(rows),2)

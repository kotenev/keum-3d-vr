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

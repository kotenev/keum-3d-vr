"""Field-level guards for new explicit publisher locators; no identity inference."""
import copy
import unittest

from concept_engine.metadata_conflicts import _assertion_matches_literal


class PublisherLiteralTests(unittest.TestCase):
    def test_explicit_author_separator_preserves_individual_name_boundaries(self):
        entry = {"title": "Fixture"}
        claim = {"field": "author", "qualifier": "author", "value": ["C. L. Siegel", "Jürgen K. Moser"],
                 "locator": {"type": "html_text", "exact_text": "Authors : C. L. Siegel, Jürgen K. Moser", "separator": ", "}}
        _assertion_matches_literal(entry, claim)
        for value in (["C. L. Siegel Jürgen K. Moser"], ["Carl Ludwig Siegel", "Jürgen K. Moser"],
                      ["Jürgen K. Moser", "C. L. Siegel"]):
            bad = copy.deepcopy(claim); bad["value"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                _assertion_matches_literal(entry, bad)

    def test_explicit_author_separator_and_role_cannot_be_relabelled(self):
        claim = {"field": "author", "qualifier": "editor", "value": ["A. A.", "B. B."],
                 "locator": {"type": "pdf_text", "exact_text": "Editors: A. A.; B. B.", "separator": "; "}}
        _assertion_matches_literal({}, claim)
        for separator in (", ", " ", "", None, []):
            bad = copy.deepcopy(claim); bad["locator"]["separator"] = separator
            with self.subTest(separator=separator), self.assertRaises(ValueError):
                _assertion_matches_literal({}, bad)
        bad = copy.deepcopy(claim); bad["qualifier"] = "author"
        with self.assertRaises(ValueError):
            _assertion_matches_literal({}, bad)

    def test_edition_number_requires_exact_typed_label_and_value(self):
        claim = {"field": "edition", "qualifier": "edition", "value": "3",
                 "locator": {"type": "html_text", "exact_text": "Edition number : 3", "edition_label": "Edition number"}}
        _assertion_matches_literal({}, claim)
        for text in ("Volume number: 3", "Edition number : 2", "Number : 3", "3"):
            bad = copy.deepcopy(claim); bad["locator"]["exact_text"] = text
            with self.subTest(text=text), self.assertRaises(ValueError):
                _assertion_matches_literal({}, bad)
        claim["locator"]["edition_label"] = "Volume number"
        with self.assertRaises(ValueError):
            _assertion_matches_literal({}, claim)

    def test_legacy_semicolon_literal_remains_replayable(self):
        _assertion_matches_literal({}, {"field": "author", "qualifier": "author",
            "value": ["Alice Smith", "B. Jones"],
            "locator": {"type": "html_text", "exact_text": "Authors: Alice Smith; B. Jones"}})


if __name__ == "__main__":
    unittest.main()

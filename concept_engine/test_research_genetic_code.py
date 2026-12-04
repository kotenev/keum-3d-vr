"""Domain, provenance, and non-universality regressions for the research note."""
from copy import deepcopy
from hashlib import sha256
import json
import unittest

try:
    from .research_genetic_code import (
        DEFAULT_SNAPSHOT, decode_word, encode_word, extract_ncbi_tables,
        finite_checks, translation_table, verify_snapshot, word_count,
    )
except ImportError:
    from research_genetic_code import (
        DEFAULT_SNAPSHOT, decode_word, encode_word, extract_ncbi_tables,
        finite_checks, translation_table, verify_snapshot, word_count,
    )


class GeneticCodeResearchTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = json.loads(DEFAULT_SNAPSHOT.read_text(encoding="utf-8"))

    def html(self):
        pieces = []
        for key, rows in self.snapshot["tables"].items():
            pieces.append(f"<h2>Code (transl_table={key})</h2><pre>\n")
            pieces.extend(f"{name} = {value}\n" for name, value in rows.items())
            pieces.append("</pre>")
        return "".join(pieces).encode()

    def test_bijection_has_64_distinct_ordered_triplets(self):
        words = [decode_word(i, 3) for i in range(64)]
        self.assertEqual(len(set(words)), 64)
        self.assertEqual([encode_word(word) for word in words], list(range(64)))
        self.assertNotEqual(encode_word("AUG"), encode_word("GUA"))
        self.assertEqual(word_count("UCAG", 3), 64)

    def test_product_rule_domain_is_explicit(self):
        self.assertEqual(word_count("01", 4), 16)
        self.assertEqual(word_count("UCAG", 0), 1)
        self.assertEqual(decode_word(0, 0), "")
        self.assertEqual(encode_word(""), 0)
        for alphabet in ("", "UUAG", ["A", "long"]):
            with self.assertRaises(ValueError):
                word_count(alphabet, 3)
        for length in (-1, 3.0, True):
            with self.assertRaises(ValueError):
                word_count("UCAG", length)
        for index in (-1, 64, False, 3.0):
            with self.assertRaises(ValueError):
                decode_word(index, 3)
        with self.assertRaises(ValueError):
            encode_word("ATG")

    def test_standard_table_counts_do_not_imply_a_universal_mapping(self):
        result = finite_checks(self.snapshot)
        self.assertTrue(result["all_finite_checks_pass"])
        self.assertEqual(result["standard_table_counts"], dict(triplets=64, sense_codons=61, stop_codons=3, distinct_amino_acid_labels=20))
        self.assertEqual(result["standard_stop_codons_rna"], ["UAA", "UAG", "UGA"])
        self.assertIn(dict(dna_triplet="TGA", rna_triplet="UGA", table_1="*", table_2="W"), result["table_differences"])
        self.assertFalse(result["raw_source_revalidated"])
        self.assertFalse(result["finite_checks_are_universal_proof"])
        self.assertFalse(result["canonical_records_changed"])

    def test_complete_table_is_required_before_zipping(self):
        for name in ("AAs", "Starts", "Base1", "Base2", "Base3"):
            rows = deepcopy(self.snapshot["tables"]["1"])
            rows[name] = rows[name][:-1]
            with self.assertRaises(ValueError):
                translation_table(rows)
        rows = deepcopy(self.snapshot["tables"]["1"])
        rows["Base3"] = "T" * 64
        with self.assertRaises(ValueError):
            translation_table(rows)
        rows = deepcopy(self.snapshot["tables"]["1"])
        rows["AAs"] = "?" + rows["AAs"][1:]
        with self.assertRaises(ValueError):
            translation_table(rows)

    def test_source_rows_are_extracted_under_the_correct_heading(self):
        self.assertEqual(extract_ncbi_tables(self.html()), self.snapshot["tables"])
        with self.assertRaises(ValueError):
            extract_ncbi_tables(self.html().replace(b"transl_table=2", b"transl_table=3"))
        with self.assertRaises(ValueError):
            extract_ncbi_tables(self.html() + self.html())
        with self.assertRaises(ValueError):
            extract_ncbi_tables(b"<pre>AAs = " + b"F" * 64 + b"</pre>")
        with self.assertRaises(ValueError):
            extract_ncbi_tables(self.html(), (1, 1))

    def test_raw_capture_cannot_silently_change(self):
        raw = self.html()
        self.snapshot["source"]["raw_source_sha256"] = sha256(raw).hexdigest()
        self.assertTrue(finite_checks(self.snapshot, raw)["raw_source_revalidated"])
        with self.assertRaisesRegex(ValueError, "digest"):
            verify_snapshot(self.snapshot, raw + b" ")
        self.snapshot["tables"]["1"]["AAs"] = "W" + self.snapshot["tables"]["1"]["AAs"][1:]
        with self.assertRaisesRegex(ValueError, "rows differ"):
            verify_snapshot(self.snapshot, raw)

    def test_checked_counterexample_is_not_assumed_after_data_mutation(self):
        self.snapshot["tables"]["2"]["AAs"] = self.snapshot["tables"]["1"]["AAs"]
        result = finite_checks(self.snapshot)
        self.assertFalse(result["all_finite_checks_pass"])
        self.assertFalse(result["uga_counterexample_verified"])
        self.assertEqual(result["table_differences"], [])


if __name__ == "__main__":
    unittest.main()

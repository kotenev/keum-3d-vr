"""Check units, primary-source binding and genuine inconsistencies in published data."""
import copy
from fractions import Fraction
import json
from pathlib import Path
import shutil
import tempfile
import unittest

try:
    from . import published_phyllotaxis as ph
except ImportError:
    import published_phyllotaxis as ph


class PublishedPhyllotaxisTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(ph.DEFAULT_EXTRACT.read_bytes())

    def test_published_direction_counts_are_not_head_count(self):
        result = ph.audit(self.data)
        self.assertEqual(result['datasets']['authors']['total'], 768)
        self.assertEqual(result['datasets']['authors']['strict_fibonacci']['exact_fraction'], '565/768')
        self.assertEqual(result['paired_head_analysis']['total'], 368)
        self.assertEqual(result['paired_head_analysis']['strict_fibonacci_pair']['exact_fraction'], '245/368')
        self.assertEqual(result['paired_head_analysis']['implied_unpaired_total'], 32)
        self.assertFalse(result['scope']['individual_dryad_rows_analyzed'])
        self.assertFalse(result['scope']['population_prevalence_estimated'])
        self.assertEqual(result['scope']['new_laboratory_observations'], 0)
        self.assertFalse(result['source_bytes_revalidated'])

    def test_three_findings_keep_the_original_values(self):
        findings = {f['id']: f for f in ph.audit(self.data)['findings']}
        self.assertEqual(set(findings), {'PHY-TABLE-TOTALS', 'PHY-SAMPLE-IDENTITY', 'PHY-BINOMIAL-CONVENTION'})
        self.assertEqual(findings['PHY-TABLE-TOTALS']['difference'], 2)
        self.assertEqual(findings['PHY-SAMPLE-IDENTITY']['table3_caption_id'], '191')
        self.assertEqual(findings['PHY-SAMPLE-IDENTITY']['figure17_caption_id'], '36')
        self.assertEqual(findings['PHY-SAMPLE-IDENTITY']['table4_ids_for_same_pair'], ['36'])

    def test_selected_examples_are_preserved_and_not_generalized(self):
        result = ph.audit(self.data)['table4_analysis']
        self.assertEqual(result['selected_example_count'], 15)
        self.assertEqual(result['classified_count'], 366)
        example = next(e for e in result['selected_examples'] if e['source_sample_id'] == '161')
        self.assertEqual(example['parastichy_pair_as_printed'], [50, 48])
        self.assertEqual(example['larger_to_smaller_exact'], '25/24')

    def test_empty_rounded_percentage_cells_are_not_zero_counts(self):
        result = ph.audit(self.data)['ambiguity_percentages']
        self.assertTrue(result['empty_cells_preserved'])
        self.assertFalse(result['denominators_known'])
        self.assertFalse(result['counts_reconstructed'])
        self.assertIn('', result['table']['rows'][0])

    def test_binomial_boundary_matches_small_enumerable_sample(self):
        self.assertEqual(ph.binomial_upper(4, 3), Fraction(5, 16))
        self.assertEqual(ph.binomial_upper(4, 3, inclusive=False), Fraction(1, 16))
        self.assertEqual(ph.binomial_upper(4, 4, inclusive=False), 0)
        self.assertEqual(ph.binomial_upper(4, 0), 1)

    def test_published_probability_keeps_conventions_separate(self):
        finding = ph.audit(self.data)['findings'][2]
        tails = finding['recomputed_tails']
        self.assertAlmostEqual(tails['inclusive_two_sided_symmetric']['value'], 0.0001014771231679886)
        self.assertAlmostEqual(tails['strict_doubled_tail']['value'], 0.00003328235017032062)
        self.assertAlmostEqual(finding['reported_value'], 0.000033)
        self.assertEqual(finding['rounding_comparison']['matching_tails'], ['strict_doubled_tail'])

    def test_changed_probability_cannot_keep_a_false_matching_claim(self):
        bad = copy.deepcopy(self.data); bad['published_binomial']['reported_value'] = 0.9
        finding = ph.audit(bad)['findings'][2]
        self.assertEqual(finding['rounding_comparison']['matching_tails'], [])
        self.assertIn('does not match', finding['meaning'])
        for value in (True, '0.000033', float('nan'), float('inf'), -0.1, 1.1):
            bad['published_binomial']['reported_value'] = value
            with self.assertRaisesRegex(ValueError, 'finite numeric'):
                ph.audit(bad)

    def test_corrupted_source_bytes_cannot_be_revalidated(self):
        with self.assertRaisesRegex(ValueError, 'Source bytes differ'):
            ph.audit(self.data, b'<article/>')

    def test_unknown_article_rejected(self):
        with self.assertRaisesRegex(ValueError, 'DOI'):
            ph.extract_jats(b'<article><front><article-meta><article-id pub-id-type="doi">10.1/other</article-id></article-meta></front></article>')

    def test_xml_entities_rejected(self):
        with self.assertRaisesRegex(ValueError, 'entity-bearing'):
            ph.extract_jats(b'<!DOCTYPE article [<!ENTITY x "bad">]><article/>')

    def test_alternate_xml_encoding_cannot_bypass_entity_check(self):
        for raw in ('<!DOCTYPE article [<!ENTITY x "bad">]><article/>'.encode('utf-16'),
                    b'<?xml version="1.0" encoding="ISO-8859-1"?><article/>'):
            with self.assertRaisesRegex(ValueError, 'UTF-8'):
                ph.extract_jats(raw)

    def test_reordered_same_width_headings_rejected(self):
        for i in range(4):
            bad = copy.deepcopy(self.data)
            headings = bad['tables'][i]['headings']
            headings[0], headings[1] = headings[1], headings[0]
            with self.assertRaisesRegex(ValueError, 'column identity'):
                ph.audit(bad)

    def test_missing_and_duplicate_table_rejected(self):
        for altered in (self.data['tables'][:-1], self.data['tables'] + [self.data['tables'][0]]):
            bad = copy.deepcopy(self.data); bad['tables'] = altered
            with self.assertRaises(ValueError):
                ph.audit(bad)

    def test_wrong_units_and_bad_subtotals_rejected(self):
        for value in ('657', '768.0', '-1', ''):
            bad = copy.deepcopy(self.data); bad['tables'][0]['rows'][0][2] = value
            with self.assertRaises(ValueError):
                ph.audit(bad)

    def test_unknown_or_duplicate_pair_category_rejected(self):
        bad = copy.deepcopy(self.data); bad['tables'][2]['rows'][0][0] = 'golden/all'
        with self.assertRaises(ValueError):
            ph.audit(bad)
        bad = copy.deepcopy(self.data); bad['tables'][2]['rows'].append(bad['tables'][2]['rows'][0])
        with self.assertRaises(ValueError):
            ph.audit(bad)

    def test_marginal_inconsistency_rejected(self):
        bad = copy.deepcopy(self.data); bad['tables'][2]['rows'][0][1] = '768'
        with self.assertRaisesRegex(ValueError, 'marginals'):
            ph.audit(bad)

    def test_duplicate_specimen_and_trailing_text_rejected(self):
        for value in ('63(83,49), 63(79,47), 220(84,54), 296(49,32), 569(55,38)',
                      '63(83,49), 151(79,47), 220(84,54), 296(49,32), 569(55,38) unknown'):
            bad = copy.deepcopy(self.data); bad['tables'][3]['rows'][5][3] = value
            with self.assertRaises(ValueError):
                ph.audit(bad)

    def test_probability_uses_observed_counts(self):
        bad = copy.deepcopy(self.data); bad['published_binomial']['successes'] = 48
        with self.assertRaisesRegex(ValueError, 'Probability counts'):
            ph.audit(bad)

    def test_bundle_replay_does_not_claim_new_source_download(self):
        result = ph.verify_bundle()
        self.assertEqual(result['status'], 'passed')
        self.assertFalse(result['source_bytes_revalidated'])
        self.assertTrue(result['historical_source_verification_replayed'])
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'bundle'
            shutil.copytree(ph.DEFAULT_EXTRACT.parent, target)
            (target / 'tables.json').write_bytes((target / 'tables.json').read_bytes() + b'\n')
            with self.assertRaisesRegex(ValueError, 'bundle bytes differ'):
                ph.verify_bundle(target)

    def test_bundle_requires_exact_bindings_and_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'bundle'
            shutil.copytree(ph.DEFAULT_EXTRACT.parent, target)
            path = target / 'manifest.json'
            original = json.loads(path.read_bytes())
            for key, value in (('files', {}), ('primary_article_doi', '10.1/other'),
                               ('dataset_doi', '10.1/other'), ('full_article_republished', True),
                               ('new_own_experiment_results', 1)):
                bad = copy.deepcopy(original); bad[key] = value
                path.write_bytes(ph.encoded(bad))
                with self.assertRaises(ValueError):
                    ph.verify_bundle(target)


if __name__ == '__main__':
    unittest.main()

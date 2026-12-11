"""Meaningful regressions for the exposed competing-record failure and scope."""
import copy
import json
from pathlib import Path
import unittest

from research_tools import selector_explicit_constraints as candidate
from scripts import selector_independent_challenge as first

ROOT = Path(__file__).resolve().parents[1]
SECOND = ROOT/'data/research_followup_2026-12-11/selector-second-challenge'


def context(query, description, name='Aster-7'):
    return {'query': query, 'results': [{'concept': {'id': 'opaque:1', 'label': name,
                                                   'description': description}, 'neighbors': []}]}


def second_context(case):
    ctx = copy.deepcopy(case['context'])
    for row in ctx['results']:
        row['concept']['label'] = row['concept']['name']
    return ctx


class ExplicitConstraintTests(unittest.TestCase):
    def test_second_disclosed_challenge_and_topology(self):
        suite = json.loads((SECOND/'suite.json').read_bytes())
        for case in suite['cases']:
            with self.subTest(case=case['case_id']):
                ids, policy = candidate.apply_policy(second_context(case), case['raw_selected_ids'])
                self.assertEqual(set(ids), set(case['expected_ids']))
                for expected in case.get('expected_topology_asserted', {}).values():
                    self.assertIs(policy['topology_asserted'], expected)
                self.assertFalse(policy['scientific_validation'])

    def test_earlier_disclosed_challenge_keeps_all_contracts(self):
        suite = first.read(first.DEFAULT_DIR/'challenge-sealed.json')
        for case in suite['cases']:
            with self.subTest(case=case['id']):
                ids, policy = candidate.apply_policy(first.case_context(case), case['raw_selected_ids'])
                self.assertEqual(set(ids), set(case['expected_ids']))
                if case.get('expected_qualified_match'):
                    self.assertFalse(policy['topology_asserted'])

    def test_names_ids_candidate_order_and_raw_order_do_not_supply_answers(self):
        suite = json.loads((SECOND/'suite.json').read_bytes())
        for case in suite['cases']:
            with self.subTest(case=case['case_id']):
                ctx = second_context(case)
                mapping = {row['concept']['id']: f'opaque:{8721-i}' for i, row in enumerate(ctx['results'])}
                for row in ctx['results']:
                    row['concept']['id'] = mapping[row['concept']['id']]
                ctx['results'].reverse()
                ids, _ = candidate.apply_policy(ctx, list(reversed(list(mapping.values()))))
                self.assertEqual(set(ids), {mapping[x] for x in case['expected_ids']})

    def test_new_names_values_and_page_numbers_are_not_hard_coded(self):
        ctx = {'query': 'Find the numerical radius of the Xenron-528 ring on printed page 917.', 'results': [
            {'concept': {'id': 'x', 'label': 'Xenron-528', 'description': 'Printed page 917. The radius of the Xenron-528 ring is 34.8 mm.'}, 'neighbors': []},
            {'concept': {'id': 'y', 'label': 'Xenron-528', 'description': 'Printed page 916. The radius of the Xenron-528 ring is 34.8 mm.'}, 'neighbors': []}]}
        self.assertEqual(candidate.apply_policy(ctx, ['y', 'x'])[0], ['x'])

    def test_both_fields_must_belong_to_same_owner_even_in_one_sentence(self):
        ctx = context('Find the diameter and frequency of the Aster-7 specimen.',
                      'The Aster-7 specimen has a diameter of 4 mm and the frequency of Karo is 18 Hz.')
        self.assertEqual(candidate.apply_policy(ctx, ['opaque:1'])[0], [])

    def test_ambiguous_pronouns_do_not_transfer_properties(self):
        for text in ('Aster-7 is compared with Karo. Its radius is 4 mm.',
                     'Lena Plom authored Aster-7 and Karo. This ring has a radius of 4 mm.'):
            with self.subTest(description=text):
                ctx = context('Find the numerical radius of Aster-7.', text)
                self.assertEqual(candidate.apply_policy(ctx, ['opaque:1'])[0], [])

    def test_positive_then_explicitly_disputed_fact_is_not_confirmed(self):
        ctx = context('Find the measured frequency of Aster-7.',
                      'Aster-7 has a frequency of 4 Hz. The frequency of Aster-7 is not 4 Hz.')
        self.assertEqual(candidate.apply_policy(ctx, ['opaque:1'])[0], [])
        ctx = context('Confirm that Aster-7 is to the left of Karo.',
                      'Aster-7 is to the left of Karo. Aster-7 is not to the left of Karo.')
        self.assertEqual(candidate.apply_policy(ctx, ['opaque:1'])[0], [])

    def test_drawing_relation_does_not_establish_physical_relation(self):
        ctx = context('Confirm that in the physical Aster-7 model, the core is inside the shell.',
                      'The drawing Aster-7 depicts the core inside the shell.')
        ids, policy = candidate.apply_policy(ctx, ['opaque:1'])
        self.assertEqual(ids, [])
        self.assertFalse(policy['topology_asserted'])

    def test_page_references_are_not_printed_page_provenance(self):
        for text in ('PDF page 19. Aster-7 is described here. See printed page 48.',
                     'Printed page 49. Aster-7 is described here. A reference points to printed page 48.'):
            with self.subTest(description=text):
                ctx = context('Find the description of Aster-7 on printed page 48.', text)
                self.assertEqual(candidate.apply_policy(ctx, ['opaque:1'])[0], [])

    def test_duplicate_valid_fragments_are_both_preserved(self):
        ctx = context('Find the numerical radius of Aster-7.', 'The radius of Aster-7 is 7 mm.')
        second = copy.deepcopy(ctx['results'][0])
        second['concept']['id'] = 'opaque:2'
        ctx['results'].append(second)
        self.assertEqual(candidate.apply_policy(ctx, ['opaque:1', 'opaque:2'])[0], ['opaque:1', 'opaque:2'])

    def test_unknown_extra_fact_is_not_dropped_from_ambiguous_name_query(self):
        ctx = context('Find the numerical radius and temperature of Aster-7.', 'The radius of Aster-7 is 7 mm.')
        second = copy.deepcopy(ctx['results'][0]); second['concept']['id'] = 'opaque:2'
        ctx['results'].append(second)
        ids, policy = candidate.apply_policy(ctx, ['opaque:1', 'opaque:2'])
        self.assertEqual(ids, [])
        self.assertIn('temperature', policy['generic_contract']['unsupported_requirements'])

    def test_invalid_or_unavailable_model_reply_is_not_repaired(self):
        ctx = context('Find the numerical radius of Aster-7.', 'The radius of Aster-7 is 7 mm.')
        for selector in (None, lambda _: 'broken', lambda _: '{"concept_ids":["absent:id"]}'):
            with self.subTest(selector=selector):
                result = candidate.answer(ctx, selector)
                self.assertFalse(result['extension_applied'])
                self.assertEqual(result['effective_concept_ids'], [])


if __name__ == '__main__':
    unittest.main()

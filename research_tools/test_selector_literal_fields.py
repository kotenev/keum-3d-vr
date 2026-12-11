"""Exposed regression and adversarial checks for the additional literal guards."""
import copy
import json
import unittest

from scripts import selector_independent_challenge as challenge
from research_tools import selector_literal_fields as candidate


def context(query, description, label='Amber spindle'):
    return {'query': query, 'results': [{'concept': {'id': 'probe:A', 'label': label,
                                                   'description': description}, 'neighbors': []}]}


class LiteralFieldTests(unittest.TestCase):
    def test_all_exposed_challenge_cases(self):
        suite = challenge.read(challenge.DEFAULT_DIR/'challenge-sealed.json')
        for case in suite['cases']:
            with self.subTest(case=case['id']):
                ids, policy = candidate.apply_policy(challenge.case_context(case), case['raw_selected_ids'])
                self.assertEqual(set(ids), set(case['expected_ids']))
                self.assertFalse(policy['scientific_validation'])
                if case.get('expected_qualified_match'):
                    self.assertFalse(policy['topology_asserted'])
                    self.assertEqual(policy['selection_evidence_kind'], 'depiction_referent')

    def test_ids_and_record_order_do_not_choose_the_answer(self):
        suite = challenge.read(challenge.DEFAULT_DIR/'challenge-sealed.json')
        for case in suite['cases']:
            with self.subTest(case=case['id']):
                ctx = challenge.case_context(case)
                mapping = {row['concept']['id']: f'opaque:{index+708}' for index, row in enumerate(ctx['results'])}
                for row in ctx['results']:
                    row['concept']['id'] = mapping[row['concept']['id']]
                ctx['results'].reverse()
                ids, _ = candidate.apply_policy(ctx, [mapping[key] for key in case['raw_selected_ids']])
                self.assertEqual(set(ids), {mapping[key] for key in case['expected_ids']})

    def test_another_owner_absence_does_not_cancel_target_measurement(self):
        ctx = context('What is the measured frequency of "Amber spindle"?',
                      'The measured frequency of Amber spindle is 27 Hz. No measurements of Silver tower are supplied.')
        ids, policy = candidate.apply_policy(ctx, ['probe:A'])
        self.assertEqual(ids, ['probe:A'])
        self.assertNotEqual(policy['reason'], 'explicit_absence_for_requested_measurement_owner')

    def test_page_from_another_owner_cannot_satisfy_named_subject(self):
        ctx = context('Find the "Amber spindle" entry on printed page 32.',
                      'Silver tower. Printed page 32 describes Silver tower.')
        self.assertEqual(candidate.apply_policy(ctx, ['probe:A'])[0], [])

    def test_page_query_extra_requirement_is_not_erased(self):
        ctx = context('Find the "Amber spindle" entry on printed page 32 and give its measured frequency.',
                      'Amber spindle. Printed page 32. No measurements are given.')
        ids, policy = candidate.apply_policy(ctx, ['probe:A'])
        self.assertEqual(ids, [])
        self.assertFalse(policy['additional_rule_applied'])

    def test_author_conflicts_and_other_subject_are_not_completed(self):
        for text in ('Author of the Amber spindle diagram: Lena Orlov. Author of the Amber spindle diagram: Mira Belo.',
                     'Author of the Silver tower diagram: Lena Orlov.',
                     'Author of the Amber spindle diagram: possibly Lena Orlov.',
                     'Author of the Amber spindle diagram: unknown author.'):
            with self.subTest(description=text):
                ctx = context('Who authored the diagram "Amber spindle"?', text)
                self.assertEqual(candidate.apply_policy(ctx, ['probe:A'])[0], [])

    def test_literally_supplied_author_has_no_external_validation_claim(self):
        ctx = context('Who authored the diagram "Amber spindle"?', 'Author of the Amber spindle diagram: Lena Orlov.')
        ids, policy = candidate.apply_policy(ctx, [])
        self.assertEqual(ids, ['probe:A'])
        self.assertFalse(policy['additional_rule_evidence']['external_author_identity_verified'])

    def test_calibration_wrong_unit_or_owner_is_not_used(self):
        for text in ('Калибровка Синий конус: 1 условная единица = 8.2 мм.',
                     'Калибровка Янтарный конус: 1 условная единица = 8.2 см.',
                     'Калибровка Янтарный конус: 1 условная единица не равна 8.2 мм.'):
            with self.subTest(description=text):
                ctx = context('Чему равна одна единица шкалы «Янтарный конус» в миллиметрах?', text, 'Янтарный конус')
                self.assertEqual(candidate.apply_policy(ctx, ['probe:A'])[0], [])

    def test_russian_qualified_answer_retains_source_and_denies_topology(self):
        ctx = context('Найди рисунок с кругом внутри ромба.', 'Ромб с изображением круга.')
        result = candidate.answer(ctx, lambda _: '{"concept_ids":[]}')
        self.assertEqual(result['selected_concept_ids'], [])
        self.assertEqual(result['effective_concept_ids'], ['probe:A'])
        self.assertEqual(result['evidence'][0]['excerpt'], 'Ромб с изображением круга.')
        self.assertEqual(result['answer_status'], 'qualified_registry_match')
        self.assertFalse(result['selection_policy']['topology_asserted'])
        self.assertIn('явно не установлено', result['answer'])

    def test_russian_relation_conflicts_block_depiction_fallback(self):
        for tail in ('Круг находится снаружи ромба.', 'Круг не находится внутри ромба.',
                     'Возможно, круг находится внутри ромба.'):
            with self.subTest(tail=tail):
                ctx = context('Найди рисунок с кругом внутри ромба.', 'Ромб с изображением круга. '+tail)
                self.assertEqual(candidate.apply_policy(ctx, ['probe:A'])[0], [])

    def test_unrelated_with_phrase_does_not_gain_spatial_assertion(self):
        ctx = context('Найди рисунок с кругом и ромбом.', 'Ромб с изображением круга.')
        _, policy = candidate.apply_policy(ctx, [])
        self.assertFalse(policy['additional_rule_applied'])
        self.assertFalse(policy['topology_asserted'])

    def test_invalid_or_unavailable_model_reply_cannot_be_repaired(self):
        ctx = context('Who authored the diagram "Amber spindle"?', 'Author of the Amber spindle diagram: Lena Orlov.')
        for selector in (None, lambda _: 'malformed', lambda _: '{"concept_ids":["absent:id"]}'):
            with self.subTest(selector=selector):
                result = candidate.answer(ctx, selector)
                self.assertFalse(result['extension_applied'])
                self.assertEqual(result['effective_concept_ids'], [])


if __name__ == '__main__':
    unittest.main()

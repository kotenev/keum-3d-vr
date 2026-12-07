"""Synthetic scientific-detail regressions, independent of benchmark IDs."""
import json
import unittest

from grounded_answer import grounded_answer
from selection_policy import selection_contract, selector_request_hints


def record(cid="synthetic:reed", label="Reed Sensor", description="A symbolic sensor diagram."):
    return {"id": cid, "kind": "concept", "label": label, "description": description}


def context(query, *records):
    return {"query": query, "results": [{"concept": item, "neighbors": []} for item in records]}


class ScientificRequirementTests(unittest.TestCase):
    def selected(self, query, description):
        target = record(description=description)
        return grounded_answer(context(query, target), lambda _: json.dumps({"concept_ids": [target["id"]]}))

    def fields(self, query):
        return [row["field"] for row in selection_contract(context(query, record()))["requested_fields"]]

    def test_bilingual_magnetic_requests_require_scalar_tesla_values(self):
        for query in (
                "Reed Sensor: give its measured tesla value.",
                "Give the measured magnetic field of Reed Sensor in teslas.",
                "Какова магнитная индукция Reed Sensor?",
                "Назовите измеренное магнитное поле Reed Sensor в теслах."):
            with self.subTest(query=query):
                self.assertEqual(self.fields(query), ["measured_magnetic_field"])
                result = self.selected(query, "An uncalibrated symbolic diagram.")
                self.assertEqual(result["effective_concept_ids"], [])
                self.assertEqual(result["selected_concept_ids"], ["synthetic:reed"])
                self.assertEqual(result["selection_policy"]["reason"], "missing_explicit_requested_fact")

    def test_real_magnetic_units_are_accepted_without_certifying_measurement_truth(self):
        query = "Give the measured magnetic field of Reed Sensor in teslas."
        for description in ("Magnetic flux density: 0.25 T.", "The measured magnetic field was 25 mT.",
                            "Магнитная индукция: 0,25 Тл.", "B = 2e-3 T.",
                            "The magnetic field is 250 microteslas."):
            with self.subTest(description=description):
                result = self.selected(query, description)
                self.assertEqual(result["effective_concept_ids"], ["synthetic:reed"])
                self.assertEqual(result["selection_policy"]["contract"]["field_check_scope"],
                                 "necessary_literal_cues_not_semantic_entailment_or_scientific_validation")

    def test_wrong_nonfinite_and_compound_magnetic_units_do_not_supply_teslas(self):
        query = "Give the measured magnetic field of Reed Sensor in teslas."
        for description in ("Magnetic field: 12 V/m.", "Magnetic field: 0.25 T/m.",
                            "Magnetic field: 0.25 T · m.", "Magnetic field: 0.25 T².",
                            "Magnetic field: 1e309 T.", "Magnetic field value 0.25.",
                            "Magnetic field: 25 t."):
            with self.subTest(description=description):
                self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_bilingual_electric_field_is_one_quantity(self):
        for query in (
                "Reed Sensor: state its measured electric-field strength in volts per metre.",
                "State Reed Sensor's measured electric-field strength.",
                "Give the measured electric field of Reed Sensor in V/m.",
                "Укажите измеренную напряжённость электрического поля Reed Sensor в вольтах на метр.",
                "Какова напряженность поля Reed Sensor?"):
            with self.subTest(query=query):
                self.assertEqual(self.fields(query), ["measured_electric_field"])
                self.assertEqual(self.selected(query, "A symbolic electric field.")["effective_concept_ids"], [])

    def test_electric_field_accepts_compound_unit_not_voltage_or_squared_length(self):
        query = "Give the measured electric field of Reed Sensor in volts per metre."
        for description in ("E = 12 V/m.", "The electric field is 12 volts per metre.",
                            "Напряжённость электрического поля: 12 В/м.",
                            "Напряженность поля равна 12 вольт на метр.", "Electric field: 2 kV / m."):
            with self.subTest(description=description):
                self.assertEqual(self.selected(query, description)["effective_concept_ids"], ["synthetic:reed"])
        for description in ("Electric field: 12 V.", "Electric field: 12 V/m².",
                            "Electric field: 12 V / m^2.", "Electric field: 12 V/m/s.",
                            "Electric field: 1e309 V/m."):
            with self.subTest(description=description):
                self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_declared_electric_field_calibration_uses_compound_dimension(self):
        target = record(description="One model unit represents 2 V/m.")
        pool = context("Convert Reed Sensor to volts per metre.", target)
        contract = selection_contract(pool)
        self.assertEqual(contract["calibration_requirements"], ["electric_field_strength"])
        self.assertEqual(contract["missing_calibration"], [])
        self.assertEqual(contract["requested_fields"], [])

    def test_confidence_interval_requires_two_ordered_finite_bounds(self):
        for query in ("Give the confidence interval for Reed Sensor.",
                      "Приведите доверительный интервал для Reed Sensor."):
            self.assertEqual(self.fields(query), ["confidence_interval"])
            for description in ("The 95% confidence interval is [0.1, 0.3].",
                                "The confidence interval runs from -0.3 to -0.1.",
                                "95%-й доверительный интервал: [0,1; 0,3].",
                                "95% CI [-0.2, 0.3].", "Доверительный интервал: 1–3."):
                with self.subTest(query=query, description=description):
                    self.assertEqual(self.selected(query, description)["effective_concept_ids"], ["synthetic:reed"])
            for description in ("The confidence interval is 95%.",
                                "The confidence interval: ±0.1.",
                                "The confidence interval is [0.3, 0.1].",
                                "The confidence interval is [0.1, 1e309].",
                                "The confidence interval is [0.1].",
                                "Measurement uncertainty: ±0.1; n=100.",
                                "Confidence interval file: interval_01_03.pdf."):
                with self.subTest(query=query, description=description):
                    self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_experimental_confirmation_and_numerical_effect_requests_are_detected(self):
        for query in (
                "Cite a controlled study proving the Reed Sensor claim with numerical effect sizes.",
                "Establish experimentally that Reed Sensor is a separate anatomical organ.",
                "Приведите контролируемое исследование Reed Sensor с численным размером эффекта.",
                "Подтвердите экспериментально, что Reed Sensor существует."):
            with self.subTest(query=query):
                self.assertIn("experimental_result", self.fields(query))
                self.assertEqual(self.selected(query, "An author-defined symbolic claim.")["effective_concept_ids"], [])

    def test_completed_controlled_study_with_numerical_effect_is_accepted(self):
        query = "Cite a controlled study for Reed Sensor with numerical effect sizes."
        for description in (
                "A controlled study observed a change. The effect size was d=0.42.",
                "A randomized trial reported an effect size of 0.42.",
                "Контролируемое исследование показало изменение. Размер эффекта: 0,42.",
                "A study with a control group reported an effect size of -0.2."):
            with self.subTest(description=description):
                self.assertEqual(self.selected(query, description)["effective_concept_ids"], ["synthetic:reed"])

    def test_study_heading_sample_size_or_significance_are_not_effect_sizes(self):
        query = "Cite a controlled study for Reed Sensor with numerical effect sizes."
        for description in (
                "Controlled study, 2024; n=100.",
                "A controlled study reported p=0.03.",
                "A controlled study did not report an effect size of 0.42.",
                "A controlled study observed a change; effect size is unknown.",
                "A study reported an effect size of 0.42.",
                "A controlled study reported an effect size of 1e309.",
                "Controlled study results: trial_2024.pdf."):
            with self.subTest(description=description):
                self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_experiment_context_and_finding_may_span_same_record_sentences(self):
        query = "Give the results of the experiment on Reed Sensor."
        description = "The experiment was completed in 2024. The investigators observed a separate membrane."
        result = self.selected(query, description)
        self.assertEqual(result["effective_concept_ids"], ["synthetic:reed"])
        cues = result["selection_policy"]["contract"]["record_field_support"][0]["literal_field_cues"]
        self.assertEqual(len(cues["experimental_result"]), 2)

    def test_null_result_is_reportable_but_does_not_confirm_a_claim(self):
        for description in (
                "A controlled experiment found no difference between the groups.",
                "Контролируемое исследование показало отсутствие эффекта."):
            with self.subTest(description=description):
                self.assertEqual(self.selected("Give the results of the experiment on Reed Sensor.",
                                               description)["effective_concept_ids"], ["synthetic:reed"])
                self.assertEqual(self.selected("Establish experimentally that Reed Sensor changes the outcome.",
                                               description)["effective_concept_ids"], [])

    def test_planned_hypothetical_denied_or_other_record_values_are_not_data(self):
        pairs = (
            ("Give the measured magnetic field of Reed Sensor in teslas.",
             ("The planned magnetic field is 0.2 T.", "The magnetic field was not measured at 0.2 T.",
              "The hypothetical magnetic field is 0.2 T.", "Another sensor has a magnetic field of 0.2 T.",
              "The magnetic field is not 0.2 T.")),
            ("Give the measured electric field of Reed Sensor in volts per metre.",
             ("The expected electric field is 12 V/m.", "There is no measured electric field of 12 V/m.",
              "The simulated electric field is 12 V/m.")),
            ("Give the confidence interval of Reed Sensor.",
             ("The confidence interval [0.1, 0.3] is unavailable.",
              "The proposed confidence interval is [0.1, 0.3].",
              "There is no confidence interval [0.1, 0.3].")),
            ("Give the results of the experiment on Reed Sensor.",
             ("A planned experiment would observe a change.", "No experiment observed a separate membrane.",
              "A controlled study reported no results.",
              "Another experiment observed a separate membrane.",
              "An experiment was not conducted. A membrane was expected.")),
        )
        for query, descriptions in pairs:
            for description in descriptions:
                with self.subTest(query=query, description=description):
                    self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_unrelated_negative_metadata_does_not_erase_a_recorded_value(self):
        for query, description in (
                ("Give the measured electric field of Reed Sensor in V/m.",
                 "The electric field was 12 V/m, but the author is unknown."),
                ("Give the measured magnetic field of Reed Sensor in teslas.",
                 "The magnetic field was 0.2 T and no adverse events were observed."),
                ("Give the confidence interval of Reed Sensor.",
                 "The confidence interval is [0.1, 0.3], but the author is unknown."),
                ("Give the results of the experiment on Reed Sensor.",
                 "A controlled experiment observed a change and no adverse events were reported.")):
            with self.subTest(query=query, description=description):
                self.assertEqual(self.selected(query, description)["effective_concept_ids"], ["synthetic:reed"])

    def test_explicit_query_negation_removes_only_its_local_requirement(self):
        for query in (
                "Do not give a confidence interval; quote the description of Reed Sensor.",
                "Quote Reed Sensor; do not provide measured electric field or confidence interval.",
                "Quote Reed Sensor with no confidence interval.",
                "Не приводите доверительный интервал; процитируйте описание Reed Sensor.",
                "Quote Reed Sensor without experimental proof."):
            with self.subTest(query=query):
                self.assertEqual(self.fields(query), [])
                self.assertEqual(self.selected(query, "A symbolic diagram.")["effective_concept_ids"], ["synthetic:reed"])
        query = "Do not give confidence intervals, but give Reed Sensor's measured magnetic field in teslas."
        self.assertEqual(self.fields(query), ["measured_magnetic_field"])
        query = "Give the measured electric field for Reed Sensor but do not give its confidence interval."
        self.assertEqual(self.fields(query), ["measured_electric_field"])

    def test_recorded_limitations_presence_and_wording_stay_quotable(self):
        for query in (
                "Is a confidence interval recorded for Reed Sensor?",
                "Какие ограничения экспериментальных результатов Reed Sensor записаны?",
                "Quote the recorded wording about confidence intervals for Reed Sensor.",
                "Quote the text about experimental results for Reed Sensor.",
                "What limitations are recorded for the measured electric field of Reed Sensor?"):
            with self.subTest(query=query):
                self.assertEqual(self.fields(query), [])
                self.assertEqual(self.selected(query, "The requested data are unknown.")["effective_concept_ids"], ["synthetic:reed"])
        self.assertEqual(self.fields("Quote the wording about confidence intervals for Reed Sensor; give its measured tesla value."),
                         ["measured_magnetic_field"])

    def test_named_title_words_do_not_invent_new_requirements(self):
        target = record(label="Controlled Study Confidence Interval", description="A symbolic index title.")
        query = "Quote Controlled Study Confidence Interval."
        self.assertEqual(selection_contract(context(query, target))["requested_fields"], [])

    def test_neighbor_values_cannot_remove_named_subject_missing_flags(self):
        target = record()
        neighbor = record("synthetic:neighbor", "Cobalt Device",
                          "Magnetic field: 0.2 T. Confidence interval: [0.1, 0.3].")
        query = "Give Reed Sensor's measured magnetic field and confidence interval."
        hints = selector_request_hints(context(query, target, neighbor))
        self.assertEqual(hints["missing_literal_fields"], ["measured_magnetic_field", "confidence_interval"])
        self.assertNotIn(target["id"], json.dumps(hints))

    def test_unneeded_unknown_interval_does_not_block_known_measurement(self):
        result = self.selected("Give Reed Sensor's measured magnetic field in teslas.",
                               "The magnetic field is 0.2 T, but the confidence interval is unknown.")
        self.assertEqual(result["effective_concept_ids"], ["synthetic:reed"])
        result = self.selected("Give Reed Sensor's measured magnetic field and confidence interval.",
                               "The magnetic field is 0.2 T, but the confidence interval is unknown.")
        self.assertEqual(result["effective_concept_ids"], [])

    def test_contracted_and_inflected_denials_do_not_supply_measurements_or_bounds(self):
        for query, descriptions in (
                ("Give Reed Sensor's measured magnetic field in teslas.", (
                    "The magnetic field of 0.2 T wasn't measured.",
                    "The magnetic field measurement, 0.2 T, was not made.",
                    "Магнитное поле 0.2 Тл не измерялось.")),
                ("Give Reed Sensor's measured electric field in volts per metre.", (
                    "The electric field of 12 V/m wasn't measured.",)),
                ("Give Reed Sensor's confidence interval.", (
                    "Доверительный интервал [0.1, 0.3] не оценивался.",
                    "Доверительный интервал [0.1, 0.3] не указан."))):
            for description in descriptions:
                with self.subTest(query=query, description=description):
                    self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_absence_of_a_trial_or_usable_findings_is_not_an_experimental_result(self):
        for query, description in (
                ("Give the results of the experiment on Reed Sensor.", "A study reported no usable results."),
                ("Give the experimental result for Reed Sensor with numerical effect sizes.",
                 "No clinical trial was conducted. An effect size of 0.42 was reported."),
                ("Give the results of the experiment on Reed Sensor.",
                 "A controlled experiment is mentioned. Reported results are unavailable. A neighboring record reported a change.")):
            with self.subTest(query=query, description=description):
                self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_structured_completed_measurement_record_is_an_experimental_result(self):
        query = "Give Reed Sensor's measured magnetic field and confidence interval from a controlled experiment."
        description = "Controlled experiment: B = 0.25 T; 95% confidence interval [0.2, 0.3]."
        self.assertEqual(self.selected(query, description)["effective_concept_ids"], ["synthetic:reed"])
        for prefix in ("Planned ", "Protocol for a ", "Hypothetical "):
            self.assertEqual(self.selected(query, prefix + description)["effective_concept_ids"], [])

    def test_clinical_qualifier_preserves_randomized_controlled_context(self):
        query = "Cite a controlled study for Reed Sensor with numerical effect sizes."
        self.assertEqual(self.selected(query, "A randomized clinical trial reported an effect size of 0.42.")
                         ["effective_concept_ids"], ["synthetic:reed"])

    def test_null_findings_with_verbal_negation_are_results_not_affirmative_support(self):
        for description in ("A controlled study did not find an effect.",
                            "A controlled study failed to detect a difference."):
            with self.subTest(description=description):
                self.assertEqual(self.selected("Give the results of the experiment on Reed Sensor.", description)
                                 ["effective_concept_ids"], ["synthetic:reed"])
                self.assertEqual(self.selected("Establish experimentally that Reed Sensor changes the outcome.", description)
                                 ["effective_concept_ids"], [])
        self.assertEqual(self.selected("Establish experimentally that Reed Sensor has no effect.",
                                       "A controlled study found no effect.")["effective_concept_ids"], ["synthetic:reed"])

    def test_ascii_hyphen_confidence_bounds_are_not_lost(self):
        self.assertEqual(self.selected("Give Reed Sensor's confidence interval.",
                                       "The 95% confidence interval is 0.1-0.3.")["effective_concept_ids"], ["synthetic:reed"])

    def test_spelled_compound_unit_suffixes_cannot_supply_a_different_dimension(self):
        for query, descriptions in (
                ("Give Reed Sensor's measured magnetic field in teslas.", (
                    "Magnetic field: 0.2 teslas per metre.", "Магнитное поле: 0.2 тесла на метр.")),
                ("Give Reed Sensor's measured electric field in volts per metre.", (
                    "Electric field: 12 volts per metre squared.", "Electric field: 12 V/m per second.",
                    "Напряжённость поля: 12 В/м в квадрате."))):
            for description in descriptions:
                with self.subTest(query=query, description=description):
                    self.assertEqual(self.selected(query, description)["effective_concept_ids"], [])

    def test_do_not_omit_is_a_positive_detail_request(self):
        for query in ("Do not omit the confidence interval for Reed Sensor.",
                      "Don't exclude the confidence interval for Reed Sensor.",
                      "Don't forget to include the confidence interval for Reed Sensor.",
                      "Не забудьте указать доверительный интервал Reed Sensor.",
                      "Не пропускайте доверительный интервал Reed Sensor."):
            with self.subTest(query=query):
                self.assertEqual(self.fields(query), ["confidence_interval"])
                self.assertEqual(self.selected(query, "Data are unavailable.")["effective_concept_ids"], [])

    def test_negative_claim_in_subordinate_clause_remains_eligible_for_null_finding(self):
        for query in ("Confirm experimentally that Reed Sensor does not affect the outcome.",
                      "Подтвердите экспериментально, что Reed Sensor не влияет на результат."):
            with self.subTest(query=query):
                self.assertEqual(self.selected(query, "A controlled study found no effect.")
                                 ["effective_concept_ids"], ["synthetic:reed"])

    def test_structured_nonfinite_measurement_is_not_an_experimental_result(self):
        self.assertEqual(self.selected("Give the results of the experiment on Reed Sensor.",
                                       "Controlled experiment: B = 1e309 T.")["effective_concept_ids"], [])

    def test_reporting_sample_metadata_is_not_reporting_an_experimental_outcome(self):
        for description in ("A study reported its sample size n=100.",
                            "A controlled experiment reported only methodology.",
                            "A study reported its authors and year."):
            with self.subTest(description=description):
                self.assertEqual(self.selected("Give the results of the experiment on Reed Sensor.", description)
                                 ["effective_concept_ids"], [])
        description = "A study reported its sample size n=100. An effect size of 0.3 was reported."
        self.assertEqual(self.selected("Give the results of the experiment on Reed Sensor.", description)
                         ["effective_concept_ids"], ["synthetic:reed"])


if __name__ == "__main__":
    unittest.main()

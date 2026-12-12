"""Small analytic controls and falsification tests for the follow-up."""
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest

from . import selector_values as selector
from .ozone import analyze, campaign, midpoint


class NumericalTests(unittest.TestCase):
    def test_midpoint_restart(self):
        calls = []

        def advance(y, j, dt):
            calls.append((y, j, dt))
            return y+j*dt

        self.assertEqual(midpoint.chemistry_step(2, 1, lambda y: y, advance), 5)
        self.assertEqual(calls, [(2, 2, .5), (2, 3, 1)])

    def test_predictor_order_for_decay(self):
        errors = []
        for n in (10, 20, 40, 80):
            y = 1.
            for _ in range(n):
                y = midpoint.chemistry_step(y, 1/n, lambda x: -x, lambda x, j, h: x+h*j)
            errors.append(abs(y-analyze.math.exp(-1)))
        for a, b in zip(errors, errors[1:]):
            self.assertAlmostEqual(a/b, 4, delta=.2)

    def test_nonuniform_refinements(self):
        ns = [1, 2, 3, 4]
        values = [Decimal(1000)+Decimal(1)/(n*n) for n in ns]
        result = analyze.sequence(ns, values)
        self.assertTrue(result["passed"])
        for order in result["orders"]:
            self.assertAlmostEqual(order, 2, places=10)

    def test_floor_retained_for_column(self):
        levels = [1, 2, 4, 8]
        column = [Decimal("1e23")-Decimal("1e14")/(n*n) for n in levels]
        result = analyze.sequence(levels, column)
        self.assertFalse(result["passed"])
        self.assertEqual(result["orders"], [])
        self.assertIsNone(result["gci_relative"])

    def test_signed_cancellation(self):
        a = dict(edges=[0, 1, 2], initial=[4, 4], final=[3, 3], history=[[0, 8], [1, 6]])
        b = dict(a, final=[4, 2])
        result = analyze.profile_change(a, b)
        self.assertEqual(result["net_over_absolute"], 0)
        self.assertEqual(result["relative_evolution_L1"], 1)

    def test_corrupt_field_and_resealed_grid(self):
        p = campaign.plan()
        name = "z1_n1"
        physical = campaign.model.read_plan(campaign.BASE)
        entry = json.loads((campaign.OUTPUT / (name+".json")).read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"row.json"
            entry["fields"]["edges"][1] += .01
            for message in ("Profile or plan changed", "mesh differs"):
                path.write_text(json.dumps(entry))
                with self.assertRaisesRegex(ValueError, message):
                    analyze.read_run(path, p, name, physical, False)
                entry["sha256"] = campaign.model.canonical(entry["fields"])

    def test_disagreeing_history(self):
        with self.assertRaisesRegex(ValueError, "history mismatch"):
            analyze.columns(dict(edges=[0, 2], initial=[2], final=[1], history=[[0, 4], [1, 3]]))

    def test_manufactured_limit(self):
        steps = [1, 2, 4, 8]
        fit = analyze.fit_limit(steps, [10+3/n**2 for n in steps])
        self.assertAlmostEqual(fit["order"], 2, places=6)
        self.assertAlmostEqual(fit["limit_loss_m2"], 10, places=6)


class QuantityTests(unittest.TestCase):
    def select(self, query, *descriptions):
        context = dict(query=query, results=[dict(concept=dict(id=str(i), label="Beryl",
                       description=text), neighbors=[]) for i, text in enumerate(descriptions)])
        return selector.apply_policy(context, [str(i) for i in range(len(descriptions))])[0]

    def test_unit_conversion(self):
        self.assertEqual(self.select("Confirm that the radius of Beryl is 0.7 cm.",
                         "The radius of Beryl is 7 mm.", "The radius of Beryl is 7 cm."), ["0"])

    def test_frequency_prefix(self):
        self.assertEqual(self.select("Confirm that the frequency of Beryl is 1 MHz.",
                         "The frequency of Beryl is 1 mHz.", "The frequency of Beryl is 1000 kHz."), ["1"])

    def test_ambiguous_alternatives(self):
        self.assertEqual(self.select("Find the numerical radius of Beryl.",
                         "The radius of Beryl is 4 mm or 7 mm."), [])

    def test_unparsed_number(self):
        for value in ("7 inches", "-7 mm", "5 to 7 mm"):
            self.assertEqual(self.select(f"Confirm that the radius of Beryl is {value}.",
                                        "The radius of Beryl is 7 mm."), [])

    def test_known_probes(self):
        source = campaign.BASE.parent/"reviews/selector-v4-boundaries/inputs.json"
        for row in json.loads(source.read_bytes())["cases"]:
            with self.subTest(case=row["case_id"]):
                ids, _ = selector.apply_policy(row["context"], row["raw_selected_ids"])
                self.assertIn(ids, row["acceptable_selections"] or [[]])
                if row["case_id"].startswith("explicit-radius"):
                    self.assertEqual(ids, ["radius-7"])


if __name__ == "__main__":
    unittest.main()

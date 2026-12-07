# Angular equality negation review, 2026-12-07

An independent code review found that the initial v10 angular field check
accepted explicitly denied numeric values: `not exactly 240 rpm`,
`not equal to 240 rpm`, and `не составляет 240 оборотов в минуту`.
The move from the older generic denial filter to scientific clause handling
had left those grammatical forms unrecognized.

`selection_policy.py` and `test_selection_policy.py` here are exact copies
from **before** the correction. Their hashes are recorded in
`before-source-bindings.json` and match the source bindings in `before.json`.
They are retained failure evidence, not the current implementation.

The fixed synthetic selector in `runner.py` always chooses the visible rotor
ID. The policy must then reject denied values while retaining legitimate
literal cues. No model is called and no benchmark labels are changed.

| Check | Before | After |
| --- | ---: | ---: |
| Explicitly denied angular values rejected | 0/7 | 7/7 |
| Positive and independently stated cues retained | 12/12 | 12/12 |
| Total deterministic cases | 12/19 | 19/19 |

The correction binds the negation to a finite-looking number and a complete
angular-rate unit. It is applied only to the angular-speed field. Negation of
another physical quantity does not erase the rotation measurement. Separate
sentences with a positive rate remain usable. Zero and negative angular
velocity, additive `not only`, and explicit lower/upper bounds remain literal
cues. A bound is not converted into equality: the selector still must judge
whether the recorded statement answers the actual question.

The main selection-policy test module now includes three additional tests
with 20 subcases covering this regression and the retained behavior. Its
focused run passed **101/101 tests**, with no skips; see `unittest.log` and
the source-bound `result.json`. These tests are part of the full suite and
must not be added a second time to its count.

Reproduce the deterministic review against the current source, writing to a
new output path because the runner refuses to overwrite retained evidence:

```bash
python data/selector_v10_validation_2026-12-07/negative-equality-review/runner.py \
  --phase after --out build/angular-negative-equality-review.json
PYTHONPATH=concept_engine python -m unittest test_selection_policy -v
```

The `phase` argument labels the run; it does not switch implementations.
The original before result was captured before editing the live source.
Neither run is a new model evaluation or independent scientific validation.

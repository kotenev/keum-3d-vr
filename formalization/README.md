# KEUM: checked mathematical statements

This project contains **87 theorem declarations** checked with **Lean 4.28.0** and
Mathlib commit `8f9d9cff6bd728b17a24e163c9402775d9e6a365`.
The mapping covers all **14** mathematical statements in the research register:
**10 complete registered statements**, and **4 explicitly partial statements**.
The 87 declarations include intermediate lemmas and wrappers around existing
Mathlib results; they are not 87 new mathematical discoveries.

[`coverage.json`](coverage.json) binds the exact source bytes, dependency lock,
original statement records and theorem inventory. The claim-to-theorem mapping
is AI-assisted and is not an independent human mathematical review. In
particular, a proof of a model does not show that a picture, biological system
or physical field realizes its assumptions.

## Reproduce

Install Lean using the [official instructions](https://lean-lang.org/install/manual/).
The supplied `lean-toolchain` selects the exact release, and `lake-manifest.json`
locks all dependencies. From this directory:

```bash
lake exe cache get Mathlib.NumberTheory.Real.GoldenRatio Mathlib.Analysis.SpecialFunctions.Trigonometric.Inverse Mathlib.Analysis.SpecificLimits.Basic Mathlib.LinearAlgebra.FiniteDimensional.Lemmas Mathlib.Combinatorics.SimpleGraph.LapMatrix Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv Mathlib.Tactic
lake build
```

Then, from the repository root:

```bash
python -m unittest validation.test_formal_proofs -v
python -m validation.formal_proofs --output build/formal-proofs/report.json
```

`--lake /absolute/path/to/lake` selects an already installed release. The checker
verifies the observed Lean version and commit. It compiles the project, asks
Lean for the transitive axioms of **every** declared theorem, and rejects any
axiom other than `propext`, `Classical.choice` and `Quot.sound` from Lean's standard
foundations. It rejects project uses of `sorry`, `admit`, `axiom`, `unsafe`,
`native_decide`, `implemented_by` and `extern` before compilation. Native oracle
results do not bypass the proof checker.

For environments without Lean:

```bash
python -m validation.formal_proofs --source-only
```

This produces `source_bindings_validated` with `kernel_checked=false`. It is not
a successful theorem verification. Missing Lean or a failed build returns code
2 and a blocked report. The GitHub workflow executes the full kernel path.

## Scope

- `KEUM/Algebra.lean`: Fibonacci/Binet/limit, golden angle, scale ambiguity,
  ordered-word cardinality and the actual pinned NCBI codebooks, PIN1 equilibrium
  rescaling, 15-to-3 projection and the exact dynamic observation/rank criterion.
- `KEUM/Dynamics.lean`: Kuramoto reduction and equilibrium criterion, the
  phyllotaxis mode sign test, and the three-node hidden mode for **all** natural
  times with endpoint observability.
- `KEUM/Graphs.lean`: arbitrary finite real symmetric weights, total mass,
  Dirichlet identity, positive semidefiniteness, Euler convex form and the exact
  nonnegative-state preservation threshold.
- `KEUM/GraphExtensions.lean`: exact positive-support kernel, nullity `c` and rank
  `n-c`; conservation in every closed component and decay of squared distance
  to a kernel state for every differentiable diffusion solution. Euler
  nonnegativity and component masses at all natural times, the zero-edge case,
  a boundary trajectory with no limit, and the actual four-node-star counterexample
  separating norm stability from preservation of nonnegative states.
- `KEUM/DynamicsExtensions.lean`: derivative and branch slopes of the actual
  Kuramoto field, explicit zero-coupling flow and uniqueness among differentiable
  solutions, and common-phase invariance. A derivative sign is not identified
  with a complete nonlinear stability proof.
- `KEUM/FiniteRing.lean`: maximum cosine over all admitted nonzero ring frequencies,
  strict growth threshold for the specified equation (25) modal expression, its
  infinite-size limit, the neutral zero mode, and strict negativity of the
  equation-(25) expression at all nonzero six-cell frequencies in the registered example.

## Remaining formal obligations

1. Kuramoto: global ODE existence/uniqueness for nonzero coupling, full nonlinear
   local exponential stability, instability of the other branch, and boundary
   semistability. The new zero-coupling solution and derivative signs close
   their specific sub-obligations, not these nonlinear ODE results.
2. Finite-ring phyllotaxis: derive the complete discrete Fourier spectrum from
   the original periodic linearized operator. The maximum over all admitted
   frequencies, the threshold of the specified equation (25) expression, its
   limit, and the actual six-cell frequency inequalities are now checked.
   These do not independently identify every eigenvalue of the original operator.
3. Continuous graph diffusion: positivity of the matrix-exponential flow,
   identification with the solution of the initial-value problem, and long-time
   convergence to component means. Component masses, kernel dimension/rank and
   energy dissipation for differentiable solutions are now checked.
4. Euler: general convergence to component means under the strict step condition
   for arbitrary finite weighted graphs. The boundary nonconvergence, zero-edge
   case, all-time nonnegativity/conservation, and norm-stability comparison are
   now checked.

These are retained in the machine-readable mapping. No partial statement is
counted as fully formalized. The original source register and all empirical
statuses remain unchanged.

## Verification evidence

The reviewed extension run is
[`verification-2026-12-06-extension-reviewed.json`](verification-2026-12-06-extension-reviewed.json),
with its complete [87-declaration axiom audit](verification-2026-12-06-extension-reviewed.axioms.jsonl)
and [build output](verification-2026-12-06-extension-reviewed.build.log).
The final review clarified that the six-cell result checks the sign of the
specified modal expression, and does not alone establish the spectrum of the
original periodic operator.

The original 53-declaration run is preserved without modification:
[`verification-2026-12-06.json`](verification-2026-12-06.json),
[original axiom audit](verification-2026-12-06.axioms.jsonl), and
[original build output](verification-2026-12-06.build.log). Its source and coverage
snapshot is commit `552de37a0c26fb2d666c5a82ea12a2b01dc13461`.
A replay creates a new report; it does not retrospectively change either run.

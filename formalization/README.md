# KEUM: checked mathematical statements

This project contains **53 theorem declarations** checked with **Lean 4.28.0** and
Mathlib commit `8f9d9cff6bd728b17a24e163c9402775d9e6a365`.
The mapping covers all **14** mathematical statements in the research register:
**10 complete registered statements**, and **4 explicitly partial statements**.
The 53 declarations include intermediate lemmas and wrappers around existing
Mathlib results; they are not 53 new mathematical discoveries.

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
lake exe cache get Mathlib.NumberTheory.Real.GoldenRatio Mathlib.Analysis.SpecialFunctions.Trigonometric.Inverse Mathlib.Analysis.SpecificLimits.Basic Mathlib.LinearAlgebra.FiniteDimensional.Lemmas Mathlib.Tactic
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

## Remaining formal obligations

1. Kuramoto: full ODE existence, local exponential stability, unstable branch,
   semistability at equality, and the explicit zero-coupling flow.
2. Finite-ring phyllotaxis: derive the Fourier spectrum from the registered
   equation (25), prove the maximum cosine over the actual ring modes, and the
   infinite-size limit. The current six-cell calculation checks the proposed
   eigenvalue inputs without claiming this unproved identification.
3. Continuous graph diffusion: component-specific mass and kernel dimension,
   nonnegative matrix-exponential flow, and long-time convergence.
4. Euler: strict-step convergence, the boundary cycle, and the separate zero-edge
   and norm-stability examples.

These are retained in the machine-readable mapping. No partial statement is
counted as fully formalized. The original source register and all empirical
statuses remain unchanged.

The recorded local run is [`verification-2026-12-06.json`](verification-2026-12-06.json),
with the complete [axiom audit](verification-2026-12-06.axioms.jsonl) and
[build output](verification-2026-12-06.build.log). A replay creates a new report;
it does not retrospectively change this run.

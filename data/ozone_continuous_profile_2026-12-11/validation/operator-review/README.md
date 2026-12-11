# Independent operator review

This continuation retains the tested Fraction midpoint oracle, its deterministic
seed and 250 grid cases. It compares two-profile L1 and four-profile
difference-of-differences with the sealed Decimal implementation, and checks
the projection contraction and reverse-triangle inequalities.

The receipt also binds current and sealed audit sources, plans, 14 existing
operator tests, four small chart-table tests, and exact retained attempt timing.
No frozen code or policy was changed, and no atmospheric solver was invoked.
This is an in-session implementation review, not external scientific review.

Run from the repository root:

    PYTHONDONTWRITEBYTECODE=1 python \
      data/ozone_continuous_profile_2026-12-11/validation/operator-review/review_operators.py verify

The standalone oracle is also reproducible:

    PYTHONDONTWRITEBYTECODE=1 python \
      data/ozone_continuous_profile_2026-12-11/validation/operator-review/fraction_oracle.py

The fixed76 policy and implementation predate the retained fine-grid starts.
The continuous policy (09:56:58 UTC) and implementation (09:58:23 UTC) predate
the first retained fine receipt (10:03:11 UTC), but follow the recorded r16 and
r32 starts (09:52:35 UTC). Coarse results were already known. Local timestamps
and hashes do not establish external preregistration or absence of intermediate
inspection. The full timing comparison is in timing-review.json.

The new chart tool only reads completed scalar, fixed76 and continuous reports:

    python -m research_tools.plot_ozone_continuation render \
      --directory data/ozone_continuous_profile_2026-12-11
    python -m research_tools.plot_ozone_continuation verify \
      --directory data/ozone_continuous_profile_2026-12-11

It preserves scalar differences, fixed76 norms and union norms separately.
The third panel displays full per-grid time/ODE shifts relative to the nominal
column, including any component shared by both fine grids. The CSV additionally
retains the difference-of-differences controls. No extra acceptance threshold
is imposed on full shifts. Missing observed orders remain explicitly missing.
The receipt binds all three reports, plans, source seals, the plotting source,
PNG, SVG and CSV. Raw physical payload verification remains a separate gate.

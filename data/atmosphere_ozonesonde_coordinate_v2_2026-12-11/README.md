# Supplementary NOAA coordinate operator — 11 December 2026

This separate completed series retains the same four Boulder soundings and the
same archived atmospheric experiment. It does not replace or rewrite the parent
pilot, source observations, acquisition plan, model, original report or figures.

The operator maps reported geopotential bin edges to geometric model height
under an explicitly declared standard-atmosphere gravity convention and launch
anchor. Model means use the reported-height integration measure. Geometric
observed columns are labelled constant-bin reconstructions, accompanied by
conditional nonnegative-density/Jacobian bounds. Actual geodetic datum,
processing gravity and within-bin sample response remain unverified.

`plan.json` records method assumptions, source references and hashes of parent
inputs before this supplementary comparison. The observations and prior
mismatches were already known: this is not a blind preregistration.
`report.json` retains all bins for initial/final fields and three mapping
variants. `manifest.json` binds the calculation files and executed source copies.
`validation/` and `figures/` contain separate continuation receipts.

Four profiles and 1122 bins are used. Mapped profile L1 differences are
25.3720%, 27.9895%, 52.2292% and 81.6097%. No atmospheric solver or observation
download is invoked. `observational_validation` remains false.

Full method, equations, quantitative results, sources and limitations:
[coordinate operator documentation](../../mkdocs/models/atmosphere-ozone-coordinates-2026-12-11.md).

```bash
python -m unittest research_tools.test_atmosphere_ozonesonde_coordinates -v
python -m research_tools.atmosphere_ozonesonde_coordinates verify --directory data/atmosphere_ozonesonde_coordinate_v2_2026-12-11
python -m research_tools.plot_ozonesonde_coordinates verify --directory data/atmosphere_ozonesonde_coordinate_v2_2026-12-11
```

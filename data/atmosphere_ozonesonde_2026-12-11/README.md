# NOAA ozone observational pilot — 11 December 2026

The completed method and results are documented in
[`mkdocs/models/atmosphere-ozone-observations-2026-12-11.md`](../../mkdocs/models/atmosphere-ozone-observations-2026-12-11.md).

`plan.json` freezes the four calendar-selected source files and the existing model receipt before acquisition. `acquisition.json` records exact NOAA raw-file bytes and hashes. `report.json` contains the verified model projection, parsed observations, invalid-bin exclusions, initial/final bin comparisons and explicit limitations. `executed-analysis-sources/` preserves the implementation used for the completed report. `native-header-audit/` is a later metadata inspection of bounded prefixes, not a second selection. The prefixes show geopotential altitude, so the existing comparison is a reported-altitude proxy rather than a fully matched physical observation operator.

Four actual NOAA soundings yielded 1122 usable 100-m bins. Three July bins are missing and are excluded from both sides without filling. No model parameters were fitted, no new atmospheric solves were made, no total-column residual was added, and `observational_validation` remains false.

The first exploratory format-pass output is retained under `exploratory-initial-analysis/`. Its numeric results are unchanged, but it predates the explicit altitude-coordinate warning in the completed report. It must not be used as the current status. The acquisition plan and raw files were not replaced.

Credit: NOAA Global Monitoring Laboratory ozonesonde program. Dataset:
<https://gml.noaa.gov/data/dataset.php?item=bld-ozsondes>.
Provider headers and data-use notices remain intact.

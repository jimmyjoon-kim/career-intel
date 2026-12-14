# Model changelog (one row per version; scores are the owner's, per role)
| Version | Date | Change | Reason | Partnerships | BD | Ad Sales | GM | Growth | Enterprise |
|---|---|---|---|---|---|---|---|---|---|
| fit v2 (job fit; reader v2) | 2026-12-14 | job fit from each posting's own requirement list: one read with exact quotes, required / preferred, open vocabulary; R and P shrunk toward 0.5 with 2 pseudo-requirements; fit = 0.75 R + 0.25 P; partly read = no number; FIT_VERSION flag, default v1 | B01, B02, B11; short requirement lists scored high and weights came from posting frequency | job fit only: peer scores unchanged; before / after not yet run (scripts/fit_before_after.py) | | | | | |
| v3.8 | 2026-11-12 | one percentile rule; top tier by employer of hire; employer tier 24 -> 14; school / field information only; market 12 -> 8; reader fixes | council review | 54.9 | 64.7 | 58.5 | 61.7 | 62.7 | 65.1 |
| c7328a8 | 2026-11-13 | stated level-below-minimum and country-scope limits became hard screens (were soft flags) in scoring.py; entered after the fact (backlog B13) | council 2 fixes | not measured | not measured | not measured | not measured | not measured | not measured |
| v3.7 | 2026-11-03 | market fit per posting; market factor follows target market | owner request + research | 52.0 | 62.5 | 56.0 | 58.5 | 59.9 | 62.3 |
| v3.6 | 2026-11-03 | holder-prevalence gates became flags | research on selection cutoffs | 52.0 | 62.5 | 56.0 | 58.5 | 59.9 | 62.3 |
| v3.5 | 2026-11-02 | ad tech sides factor (not yet scored) | owner request | 49.7 | 51.6 | 48.2 | 58.5 | 48.5 | 50.3 |

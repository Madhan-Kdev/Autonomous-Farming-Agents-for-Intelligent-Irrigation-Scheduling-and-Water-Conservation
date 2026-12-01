# Release 4.1 Targeted Verification Summary

## Verification A — ET₀ Leakage Audit: **VERIFIED**
- v1_9features: `R²=0.9872`, overlap=`0`, exact_match=`True`
- v2_11features: `R²=0.9894`, overlap=`0`, exact_match=`True`

## Verification B — Water-Budget Enforcement: **DEFECT_DOCUMENTED**
| Budget (L) | CRITICAL Alloc (L) | HIGH Alloc (L) | MED Alloc (L) | Scheduled Total (L) | Violation (L) |
|---:|---:|---:|---:|---:|---:|
| 50,000 | 50,000 | 120,000 | 0 | 170,000 | 120,000 |
| 100,000 | 100,000 | 120,000 | 0 | 220,000 | 120,000 |
| 150,000 | 150,000 | 120,000 | 0 | 270,000 | 120,000 |
| 200,000 | 150,000 | 50,000 | 0 | 200,000 | 0 |
| 370,000 | 150,000 | 120,000 | 100,000 | 370,000 | 0 |

## Verification C — 35 mm Cap & Dual-Baseline Sensitivity: **VERIFIED**
- Non-saturated baseline (`sm=19.5%, Zr=0.25 m`): `uncapped_nir=26.248 mm`, `capped_nir=26.2 mm`
- Saturated baseline (`sm=17.5%, Zr=0.60 m`): `uncapped_nir=74.995 mm`, `capped_nir=35.0 mm`

## Verification D & E — Multi-Zone Isolation & Coordinator: **VERIFIED**
- Zone 1 perturbation invariant check: `z2_invariant=True`, `z3_invariant=True`, `aggregation_exact_match=True`
- Coordinator 3-outcome check: peak flow `60,000 → 30,000 L/h`, allocated `350,000 L`, unmet demand `190,000 L` (`64.81%` satisfied).

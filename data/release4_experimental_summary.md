# Release 4 Comprehensive Experimental Summary

> **Scientific Integrity Notice**: All evaluations use software-based FAO-56 physics, synthetic meteorological distributions, and digital-twin database simulations. No independent field measurements or physical crop-yield trials are claimed.

## 1. ET₀ ML Evaluation (80/20 Held-Out Split vs Synthetic FAO-56 PM)
- **v1 (9 features)**: R² = `0.9872`, RMSE = `0.2298 mm/day`, MAE = `0.1754 mm/day`, MBE = `0.0011 mm/day`
- **v2 (11 features)**: R² = `0.9894`, RMSE = `0.2095 mm/day`, MAE = `0.1608 mm/day`, MBE = `0.0012 mm/day`
- **Train/Test Index Overlap**: `0`

## 2. Irrigation Decision Matrix (12 Controlled Scenarios)

| Scenario | ET₀ | Kc | ETc | RAW | Ks | Stress | Eff Rain | Decision | NIR (mm) | Gross (mm) | Actual ETc | Unmet ETc | DP (mm) |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| DEC-01_Normal | 4.5 | 1.1 | 4.95 | 54.0 | 1.0 | 0.0 | 0.0 | NOT_REQUIRED | 0.0 | 0.0 | 4.95 | 0.0 | 0.0 |
| DEC-02_Dry | 6.5 | 1.15 | 7.475 | 54.0 | 0.5 | 0.5 | 0.0 | REQUIRED | 35.0 | 38.89 | 7.475 | 0.0 | 0.0 |
| DEC-03_Rainy | 3.0 | 1.1 | 3.3 | 54.0 | 1.0 | 0.0 | 10.4 | POSTPONED | 0.0 | 0.0 | 3.3 | 0.0 | 0.0 |
| DEC-04_Drought | 8.5 | 1.15 | 9.775 | 54.0 | 0.111 | 0.889 | 0.0 | REQUIRED | 35.0 | 38.89 | 9.775 | 0.0 | 0.0 |
| DEC-05_LowSM | 5.0 | 1.0 | 5.0 | 54.0 | 0.333 | 0.667 | 0.0 | REQUIRED | 35.0 | 38.89 | 5.0 | 0.0 | 0.0 |
| DEC-06_NearFC | 5.0 | 1.0 | 5.0 | 54.0 | 1.0 | 0.0 | 0.0 | POSTPONED | 0.0 | 0.0 | 5.0 | 0.0 | 1.2 |
| DEC-07_NearWP | 6.0 | 1.1 | 6.6 | 54.0 | 0.0 | 1.0 | 0.0 | REQUIRED | 35.0 | 38.89 | 6.6 | 0.0 | 0.0 |
| DEC-08_LowKc_Init | 4.5 | 0.45 | 2.025 | 27.0 | 0.667 | 0.333 | 0.0 | REQUIRED | 35.0 | 38.89 | 2.025 | 0.0 | 0.0 |
| DEC-09_HighKc_Mid | 5.5 | 1.25 | 6.875 | 81.0 | 0.667 | 0.333 | 0.0 | REQUIRED | 35.0 | 38.89 | 6.875 | 0.0 | 0.0 |
| DEC-10_LateStage | 5.0 | 0.65 | 3.25 | 79.2 | 0.864 | 0.136 | 0.0 | REQUIRED | 35.0 | 38.89 | 3.25 | 0.0 | 0.0 |
| DEC-11_Sprinkler | 6.5 | 1.15 | 7.475 | 54.0 | 0.5 | 0.5 | 0.0 | REQUIRED | 35.0 | 43.75 | 7.475 | 0.0 | 0.0 |
| DEC-12_Flood | 6.5 | 1.15 | 7.475 | 54.0 | 0.5 | 0.5 | 0.0 | REQUIRED | 35.0 | 53.85 | 7.475 | 0.0 | 0.0 |

## 3. Multi-Agent Coordination & Ablation Highlights
- **10-Node LangGraph Agents Executed**: `10` (`WeatherAgent, SoilAgent, CropAgent, ET0PredictionModule, HistoricalAgent, IrrigationDecisionAgent, ZoneIrrigationAgent, WaterOptimizationAgent, RiskAnomalyAgent, FarmerAdvisoryAgent`)
- **Unconstrained vs Budget-Rationed Farm Volume**: `2000000.0 L` → `100000.0 L` (budget cap `100,000 L`)
- **Coordinator vs Uncoordinated**: Peak concurrent flow reduced `60000.0 L/h` → `30000.0 L/h`; volume `540000.0 L` → `350000.0 L` (`conflicts_resolved=1`, `rationing_applied=True`).
- **HistoricalAgent Isolation**: `IrrigationDecisionAgent and ZoneIrrigationAgent read state.weather, state.soil, state.crop, and state.et0, but do not read state.historical. HistoricalAgent feeds RiskAnomalyAgent and FarmerAdvisoryAgent audit context; disabling it produces 0.0 mm change in irrigation volume.`

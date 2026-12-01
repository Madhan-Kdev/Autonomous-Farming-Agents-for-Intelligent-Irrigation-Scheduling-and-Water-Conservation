# Autonomous Farming Agents for Intelligent Irrigation Scheduling and Water Conservation

A **100% software-based** multi-agent AI, agricultural digital twin, and reinforcement-learning platform for precision irrigation scheduling, FAO-56 root-zone water-balance modeling, and multi-zone hydraulic coordination.

---

## 1. Quick Access Dashboard Links

When running locally (`python start.py`), the frontend and backend connect via **[http://localhost:3000](http://localhost:3000)** (frontend) and **[http://localhost:8080](http://localhost:8080)** (FastAPI backend):

| Interface | Direct URL | Description |
|---|---|---|
| **Full-Stack Application** | [http://localhost:3000](http://localhost:3000) | Main web application with Virtual Farm, digital twin, analytics, and navigation tabs |
| **Interactive Decision Console** | [http://localhost:3000/irrigation/decision](http://localhost:3000/irrigation/decision) | Tune soil, weather, crop stage, and water-budget inputs to execute the 10-node LangGraph workflow |
| **Virtual Farm & Digital Twin** | [http://localhost:3000](http://localhost:3000) | 2D SVG farm canvas, zone telemetry, manual irrigation simulation, and multi-day batch drydown |
| **Backend Swagger API Docs** | [http://127.0.0.1:8080/docs](http://127.0.0.1:8080/docs) | Interactive OpenAPI / Swagger UI for all `/api/v1` endpoints |
| **System Health Check** | [http://127.0.0.1:8080/api/v1/health](http://127.0.0.1:8080/api/v1/health) | Live FastAPI system and PostgreSQL database connectivity probe |

---

## 2. Project Overview

Conventional fixed-calendar irrigation schedules apply uniform depths regardless of soil-moisture depletion, crop phenology, or impending rainfall—leading either to deep-percolation waste during wet periods or acute crop water stress during dry spells.

This project replaces static schedules with an autonomous, software-only multi-agent decision and simulation system grounded in:
- **FAO-56 Penman–Monteith Physics**: 13-step reference evapotranspiration ($ET_0$) and crop evapotranspiration ($ET_c = ET_0 \times K_c$).
- **Mass-Conserving Root-Zone Water Balance**: Explicit tracking of $TAW$, $RAW$, root-zone depletion ($D_r$), crop water-stress coefficient ($K_s$), actual vs. unmet $ET_c$, and deep percolation ($DP$).
- **Reinforcement Learning (PPO-Clip)**: Gymnasium environment (`IrrigationGymEnv`) with a pure-NumPy Actor-Critic PPO policy evaluated both standalone (**Pure PPO**) and with FAO-56 safety priors (**Hybrid PPO**).
- **Multi-Zone Coordination**: Hydraulic staggering (`FarmScheduleCoordinator`) enforcing shared pump flow limits and priority-tier water allocation.

> **Architectural Guarantee**: All numerical quantities ($ET_0$, $ET_c$, irrigation depths in mm, volumes in liters, and stress indices) originate from deterministic physical equations, scikit-learn models, or PPO neural policies—never from ungrounded LLM generation.

---

## 3. Project Objectives

- **Intelligent Irrigation Scheduling**: Trigger irrigation based on soil-water depletion, crop demand, and weather safety constraints.
- **$ET_0$ and $ET_c$ Estimation**: Compute analytical FAO-56 Penman–Monteith $ET_0$ and evaluate a gradient-boosted ML surrogate.
- **Crop- and Soil-Aware Decisions**: Adapt recommendations to crop coefficients ($K_c$), growth stages, root depths ($Z_r$), field capacity ($\theta_{\text{FC}}$), and wilting point ($\theta_{\text{WP}}$).
- **Water Conservation**: Avoid unnecessary irrigation during rainfall or near field capacity while protecting crops from wilting-point stress.
- **Multi-Zone Scheduling**: Produce zone-specific recommendations across heterogeneous fields and stagger concurrent pump demands.
- **Weather-Aware Decision-Making**: Suppress irrigation under rain, frost, or high-wind hazards, with simulated weather fallback when external APIs are unavailable.
- **Reinforcement-Learning Policy Optimization**: Train and rigorously benchmark a discrete-action PPO-Clip policy against timer and threshold baselines.
- **Software Digital-Twin Evaluation**: Simulate multi-day soil-moisture dynamics, manual irrigation events, and reproducible experimental benchmarks.

---

## 4. Software-Only Scope

This project is **strictly software-only**. It does **not** require or integrate:
- Physical IoT moisture or weather sensors
- Arduino, ESP32, or Raspberry Pi microcontrollers
- Physical water pumps, valves, or hardware irrigation controllers

All weather inputs, soil profiles, crop parameters, and irrigation executions are represented through software data sources (NASA POWER / OpenWeatherMap clients with simulated fallback), PostgreSQL persistence, configured scenarios, and the software digital twin.

---

## 5. System Architecture

The production orchestration pipeline runs as a **10-node sequential LangGraph workflow** (`backend/app/workflow/agent_workflow.py`), followed by farm-level hydraulic coordination inside `ZoneIrrigationAgent`:

```mermaid
flowchart TD
    START([Start Workflow]) --> WeatherNode[1. WeatherAgent]
    WeatherNode --> SoilNode[2. SoilAgent]
    SoilNode --> CropNode[3. CropAgent]
    CropNode --> ET0Node[4. ET0PredictionModule]
    ET0Node --> HistNode[5. HistoricalAgent]
    HistNode --> DecisionNode[6. IrrigationDecisionAgent]
    DecisionNode --> ZoneNode[7. ZoneIrrigationAgent + FarmScheduleCoordinator]
    ZoneNode --> OptNode[8. WaterOptimizationAgent]
    OptNode --> RiskNode[9. RiskAnomalyAgent]
    RiskNode --> AdvisoryNode[10. FarmerAdvisoryAgent]
    AdvisoryNode --> END([Final AgentState & Advisory])
```

### Actual Agent Responsibilities
1. **`WeatherAgent`**: Fetches weather data (with simulated fallback when external APIs fail) and evaluates rain, wind, and temperature suitability.
2. **`SoilAgent`**: Reads zone soil profiles ($\theta$, $\theta_{\text{FC}}$, $\theta_{\text{WP}}$, $Z_r$) and computes $TAW$, $RAW$, $D_r$, $K_s$, and stress index ($1 - K_s$).
3. **`CropAgent`**: Resolves crop phenology (`initial`, `development`, `mid`, `late`), dynamic $K_c$, and dynamic root depth $Z_r$.
4. **`ET0PredictionModule`**: Runs `ET0MLModel` inference and compares predictions against analytical FAO-56 Penman–Monteith $ET_0$.
5. **`HistoricalAgent`**: Audits 30-day rainfall and 7-day irrigation history into `state.historical` for downstream risk and advisory context (does not directly alter `IrrigationDecisionAgent` or `ZoneIrrigationAgent` numerical volumes).
6. **`IrrigationDecisionAgent`**: Evaluates `evaluate_irrigation_decision()` for the primary target zone and persists an `IrrigationRecord`.
7. **`ZoneIrrigationAgent`**: Evaluates each active zone independently using zone-specific soil, crop, and efficiency parameters, then calls `FarmScheduleCoordinator.coordinate()` for sequential pump-capacity staggering and priority-based water-budget rationing.
8. **`WaterOptimizationAgent`**: Computes volumetric water savings and demand ratios relative to conventional baseline schedules.
9. **`RiskAnomalyAgent`**: Flags frost ($\le 2^\circ\text{C}$), heatwave ($\ge 38^\circ\text{C}$), rain conflict ($\ge 5\text{ mm}$), high wind ($\ge 8\text{ m/s}$), waterlogging, and drought hazards.
10. **`FarmerAdvisoryAgent`**: Synthesizes explainable natural-language advisories grounded strictly in computed state fields.

---

## 6. Technology Stack

Verified against `backend/requirements.txt` and `frontend/package.json`:

| Layer | Technologies |
|---|---|
| **Backend API & ORM** | Python 3.12, FastAPI 0.115.12, Uvicorn 0.34.2, Pydantic 2.11.3, SQLAlchemy 2.0.40, Alembic 1.15.2, PostgreSQL 17 (`psycopg` 3.2.6) |
| **Multi-Agent Orchestration** | LangGraph 0.4.5, LangChain 0.3.25 (`langchain-core`, `langchain-groq`) |
| **ML, RL & Scientific Computing** | NumPy 2.2.5, scikit-learn 1.6.1, SciPy, Pandas 2.2.3, Gymnasium >= 1.0.0, pure-NumPy PPO-Clip |
| **Frontend** | React 19.2.8, TypeScript ~6.0.2, Vite 8.3.0, Tailwind CSS v4, Recharts 3.10.1, Lucide React, Axios |
| **Testing** | pytest 8.3.5 / 9.x, pytest-asyncio, FastAPI `TestClient`, `tsc --noEmit` |

---

## 7. Scientific & Mathematical Foundation

- **Reference Evapotranspiration ($ET_0$)**: 13-step FAO-56 Penman–Monteith (Allen et al., 1998, Eq. 6), with unified `compute()` / `compute_derivation()` components and physical input validation.
- **Crop Evapotranspiration ($ET_c$)**: $ET_c = ET_0 \times K_c$ (mm/day).
- **Mass-Conserving Soil-Water Balance** (`step_soil_water_balance()` in `backend/app/service/soil_physics.py`):
  $$S_{\text{final}} = S_{\text{initial}} + P_{\text{eff}} + I_{\text{net}} - ET_{c,\text{actual}} - DP$$
  - **Requested $ET_c$ (`etc_mm`)**: Atmospheric crop demand $ET_0 \times K_c$.
  - **Actual $ET_c$ (`actual_etc_mm`)**: Water actually extracted above the $0.6 \times \theta_{\text{WP}}$ lower storage boundary.
  - **Unmet $ET_c$ (`unmet_etc_mm`)**: $\max(0,\, ET_c - ET_{c,\text{actual}})$.
  - **Effective Rainfall ($P_{\text{eff}}$)**: $0.0\text{ mm}$ for $P \le 5.0\text{ mm/day}$; $0.80 \times (P - 5.0)$ for $P > 5.0\text{ mm/day}$.
  - **Net vs. Gross Irrigation**: $I_{\text{net}} = \eta \times I_{\text{gross}}$, with application efficiencies $\eta = 0.90$ (`drip`), $0.80$ (`sprinkler`), $0.65$ (`flood` / `surface`), and $0.85$ default fallback.
  - **Operational NIR Cap**: `evaluate_irrigation_decision()` caps Net Irrigation Requirement (NIR) at `max_irrigation_mm = 35.0 mm` **before** dividing by $\eta$ to compute gross irrigation.
  - **Deep Percolation ($DP$)**: Excess inflow above $\theta_{\text{FC}}$.
  - **Crop Water Stress**: $K_s \in [0, 1]$ (`1.0` = no stress, `0.0` = wilting) and **Stress Index** $= 1 - K_s \in [0, 1]$ (`0.0` = no stress, `1.0` = wilting).
  - **Demand Ratio**: Dimensionless $\sum ET_c / \sum I_{\text{applied}}$ (`0.0` when $I_{\text{applied}} \le 0.001\text{ mm}$); not yield-based irrigation water productivity.

*Theoretical equations ensure internal physical consistency in software simulations and do not by themselves constitute proof of real-world field performance.*

---

## 8. Machine Learning & Reinforcement Learning

### $ET_0$ ML Surrogate (`ET0MLModel`)
- **Pipeline**: `StandardScaler` + `GradientBoostingRegressor` (`n_estimators=220, max_depth=5, learning_rate=0.06, subsample=0.9`), fitted strictly on the training split.
- **Schemas**: **V1** (`9` meteorological features) and **V2** (`11` features, adding `latitude_deg` and `altitude_m`) with explicit `n_features_in_` validation.
- **Evaluation Split**: Strict 80/20 split (`2,800` training samples, `700` held-out test samples, `seed=42`, `0` train/test overlap).

| Metric | V1 (9 features) | V2 (11 features) |
|---|---:|---:|
| $R^2$ | `0.9872` | `0.9894` |
| RMSE (mm/day) | `0.2298` | `0.2095` |
| MAE (mm/day) | `0.1754` | `0.1608` |
| MBE (mm/day) | `+0.0011` | `+0.0012` |

> **Reference Target Notice**: Reference targets were generated using analytical FAO-56 Penman–Monteith calculations. These metrics measure agreement with synthetic formula-generated targets, not independently measured weather-station or lysimeter observations.

### Deep Reinforcement Learning (PPO-Clip)
- **Architecture**: Separate 2-layer Tanh Actor (`9 -> 64 -> 32 -> 5`) and Critic (`9 -> 64 -> 32 -> 1`) MLPs trained for `1,200` episodes (`36,000` steps) in `IrrigationGymEnv` over discrete actions `[0, 5, 10, 15, 25] mm` (`gamma=0.99`, `gae_lambda=0.95`, `clip_eps=0.20`).
- **Pure PPO vs. Hybrid PPO** (`PPOPolicyInference` using identical `ml/ppo_irrigation_weights.npz` weights across `10` paired seeds per scenario):
  - **Pure PPO** (`use_expert_priors=False`, raw actor logits): Outperforms `Timer_Baseline` (`15 mm` every 3 days) and `Threshold_Baseline` (`SM < 18%`) in `Normal`, `Dry`, and `Drought` reward, and ties `Threshold_Baseline` at `0.0 mm` irrigation in `Rainy`.
  - **Hybrid PPO** (`use_expert_priors=True`, NN logits + 5 FAO-56 priors): Improves over `Pure_PPO` in `Normal` and `Dry` conditions, ties in `Rainy`, and slightly underperforms `Pure_PPO` in `Drought` (`20.489` vs `23.089` reward).
  - No real-world crop-yield improvement is claimed.

---

## 9. Multi-Agent Coordination & Virtual Farm

- **Zone-Specific Decisions**: Each zone retains isolated soil moisture, $\theta_{\text{FC}}$, $\theta_{\text{WP}}$, $Z_r$, crop $K_c$, and efficiency $\eta$ (verified via single-zone perturbation testing).
- **Concurrent-Flow Coordination**: `FarmScheduleCoordinator` staggers conflicting simultaneous zone starts into sequential windows so peak concurrent flow remains within `pump_capacity_l_h` (e.g., `60,000 L/h` reduced to `30,000 L/h` under a `50,000 L/h` pump limit).
- **Temporal Scheduling vs. Water Savings**: Staggering concurrent zones resolves hydraulic capacity conflicts without changing total water volume; lower total volume under a `water_budget_liters` cap reflects constrained rationing (leaving unmet demand) rather than free water savings.

---

## 10. Experimental Evaluation & Release History

| Release | Main Achievement |
|---|---|
| **Release 1** | Repository audit and baseline (`30b3230`) |
| **Release 2** | Scientific foundation corrections (`cb7201d`) |
| **Release 2.1** | Soil-water `actual_etc_mm` accounting, $ET_0$ `n_features_in_` check, and demand-ratio terminology (`c710b75`) |
| **Release 3** | PPO and reinforcement-learning validation: Pure vs. Hybrid PPO separation (`501c45d`) |
| **Release 3.1** | Non-estimable zero-variance paired statistics, bounded CI metadata, and reward docstring reconciliation (`ebc6863`) |
| **Release 4** | Comprehensive experimental evaluation: $ET_0$, 12 decision scenarios, OAT sensitivity, coordination, and ablations (`b1d38ec`) |
| **Release 4.1** | Targeted verification and architecture audit: $ET_0$ leakage audit, budget-rationing trace, 35 mm cap, and zone isolation (`7e0df70`) |

**Reported Local Verification Results** *(observed during Release 4.1 local runs; not a guarantee across arbitrary environments or future commits)*:
- Complete backend suite: **`322 passed`** (`0 failed`)
- Focused Release 4 tests: **`5 passed`**
- Focused Release 4.1 tests: **`5 passed`**
- Frontend TypeScript check (`npx tsc --noEmit`): **Passed (`0` errors)**

---

## 11. Known Limitations

1. **$ET_0$ ML Targets**: Reference targets are synthetic FAO-56 Penman–Monteith calculations, not independent weather-station or lysimeter measurements.
2. **Simulation Scope**: Irrigation, coordination, and reinforcement-learning evaluations are software simulations, not physical field trials.
3. **No Crop-Yield Model**: No measured crop-yield (`kg/ha`) improvement is modeled or established.
4. **35 mm Operational NIR Cap**: `evaluate_irrigation_decision()` caps Net Irrigation Requirement at `max_irrigation_mm = 35.0 mm`, masking high-depletion sensitivity unless uncapped NIR is tracked separately.
5. **Water-Budget Rationing Defect**: `FarmScheduleCoordinator._apply_water_rationing()` has a confirmed unresolved defect—when `CRITICAL` demand exhausts `remaining` to `0.0`, `HIGH`-priority zones skip rationing (no `elif high:` deferral branch), and `CRITICAL` zones enforce a `0.2` minimum scale floor.
6. **Mixed-Priority Budget Overshoot**: Because of limitation #5, total allocated water in mixed `CRITICAL` + `HIGH` scenarios can exceed the declared farm-wide `water_budget_liters` (e.g., `170,000 L` on a `50,000 L` budget and `220,000 L` on a `100,000 L` budget).
7. **Frontend Production Build**: While `npx tsc --noEmit` passes, `npm run build` (`tsc -b && vite build`) fails due to pre-existing unused-import (`TS6133`) and `water_budget_liters` (`TS2339`) TypeScript errors in untouched `frontend/src/features/virtual-farm/` files.
8. **`HistoricalAgent` Isolation**: `HistoricalAgent` provides audit/trend context to downstream risk and advisory agents; it does not directly change `IrrigationDecisionAgent` or `ZoneIrrigationAgent` numerical volumes.

---

## 12. Installation and Execution

### Prerequisites
- Python 3.12+
- Node.js 20+ and `npm`
- PostgreSQL 17 running on `localhost:5432` (database `autonomous_farming`)

### Setup & Environment Variables
1. Clone the repository and copy `.env.example` to `.env` (configure `DATABASE_URL` and optional `GROQ_API_KEY` / `WEATHER_API_KEY` — never commit `.env`):
   ```powershell
   copy .env.example .env
   ```
2. Backend setup:
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   alembic upgrade head
   python -m app.database.seed
   ```
3. Frontend setup:
   ```powershell
   cd ..\frontend
   npm install
   ```
4. Launch both servers from the repository root:
   ```powershell
   cd ..
   python start.py
   ```
   - Frontend: `http://localhost:3000`
   - Backend API & Swagger: `http://localhost:8080/docs`

---

## 13. Testing

```powershell
# Complete backend test suite (run from repository root or backend/)
backend\.venv\Scripts\python.exe -m pytest backend/tests -v

# Frontend TypeScript check (run from frontend/)
npx tsc --noEmit
```

> Note: `npx tsc --noEmit` passes cleanly, whereas `npm run build` (`tsc -b && vite build`) fails on pre-existing TypeScript errors in untouched `frontend/src/features/virtual-farm/` files.

---

## 14. REST API Reference (`/api/v1`)

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/health` | System and database connectivity health probe |
| `GET` | `/api/v1/farms` | List all farms, fields, and zones with live telemetry |
| `GET` | `/api/v1/farms/{farm_id}/schedule` | Consolidated multi-zone deconflicted irrigation schedule |
| `GET` | `/api/v1/crops` | List seeded FAO-56 crop profiles and $K_c$ curves |
| `POST` | `/api/v1/irrigation/decision` | Execute 10-node LangGraph irrigation decision workflow |
| `GET` | `/api/v1/et0/derivation` | 13-step FAO-56 Penman–Monteith equation derivation trace |
| `POST` | `/api/v1/rl/benchmark` | Side-by-side benchmark: PPO policy vs. rule-based engine |
| `GET` | `/api/v1/analytics/conservation-summary` | Water-use metrics, demand ratio (legacy field `iwue`), and baseline estimate |
| `POST` | `/api/v1/simulation/advance` | Advance virtual farm telemetry by 1 day |
| `POST` | `/api/v1/simulation/batch-advance` | Advance virtual farm simulation across multi-day batch scenario |
| `POST` | `/api/v1/simulation/irrigate-manual` | Apply manual irrigation with physical moisture refill and percolation |

---

## 15. Project Status and Future Work

- **Current Status**: Completed through **Release 4.1** (`release-4-experimental-evaluation`). **Release 5 has not started.**
- **Planned Future Work**:
  - Fix strict farm-wide water-budget enforcement in `FarmScheduleCoordinator._apply_water_rationing()`.
  - Harden priority-aware allocation when `CRITICAL` demand exceeds budget.
  - Perform further multi-agent reliability validation.
  - Resolve existing pre-existing frontend `tsc -b` build issues in `src/features/virtual-farm/`.
  - Conduct independent validation against measured meteorological data.

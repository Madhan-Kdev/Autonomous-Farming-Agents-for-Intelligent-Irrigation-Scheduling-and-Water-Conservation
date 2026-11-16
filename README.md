# Autonomous Farming Agents for Intelligent Irrigation Scheduling and Water Conservation

A comprehensive, 100% software-based **Interactive Virtual Farm, Agricultural Digital Twin, and Agentic AI Platform** for precision irrigation scheduling, dynamic root-zone water balance modeling, deep reinforcement learning, and water conservation.

---

## 🚀 Quick Access Dashboard Links

When running locally, both frontend and backend run seamlessly connected via **[http://localhost:3000](http://localhost:3000)** (or unified on **[http://localhost:8080](http://localhost:8080)**). Access all interactive features via these verified links:

| Interface | Direct URL | Description |
|---|---|---|
| **🌾 Full-Stack Application** | **[http://localhost:3000](http://localhost:3000)** | **Main Web Application**: Access all features, farm digital twin, analytics, and navigation tabs. |
| **🧪 Interactive Decision Console** | **[http://localhost:3000/irrigation/decision](http://localhost:3000/irrigation/decision)** | **Primary experimentation interface**: Tune soil parameters, weather variables, crop growth stages, and water availability, and execute the 10-agent LangGraph pipeline in real time. |
| **🌾 Virtual Farm & Digital Twin** | **[http://localhost:3000](http://localhost:3000)** *(Tab: Virtual Farm & Digital Twin)* | **Interactive 2D Farm Canvas**: Live zone telemetry, root-zone depletion bars, manual irrigation controls, and multi-day drydown batch scenario simulation. |
| **📊 Water Conservation Board** | **[http://localhost:3000](http://localhost:3000)** *(Virtual Farm &rarr; Conservation Board)* | **Water Conservation Board**: Real-time irrigation water use efficiency (IWUE), Liters conserved, decision distribution, and daily trend vs. conventional baseline. |
| **🤖 PPO Deep RL Benchmark** | **[http://localhost:3000](http://localhost:3000)** *(Virtual Farm &rarr; PPO Benchmark)* | **Actor-Critic vs. Rule Engine**: Side-by-side benchmarking of trained PPO policy against classical FAO-56 rules with action softmax distribution. |
| **📅 Farm Schedule & Timeline** | **[http://localhost:3000](http://localhost:3000)** *(Virtual Farm &rarr; Farm Schedule)* | **Hydraulic Deconfliction**: Staggered sequential zone irrigation windows enforcing main pump capacity and water budget rationing. |
| **📖 Backend Swagger API Docs** | **[http://127.0.0.1:8080/docs](http://127.0.0.1:8080/docs)** | Interactive OpenAPI / Swagger UI to test and execute all backend REST endpoints directly. |
| **💓 System Health Check** | **[http://127.0.0.1:8080/api/v1/health](http://127.0.0.1:8080/api/v1/health)** | Live FastAPI system and database connectivity health probe (also at `http://localhost:3000/api/v1/health`). |

> ⚡ **Single Command Launcher**: Run `python start.py` or double-click `start.bat` to launch both backend and frontend servers simultaneously!

---

## Project Overview

Agriculture accounts for approximately 70% of global freshwater withdrawals. Conventional fixed-calendar schedules often cause massive over-irrigation, deep percolation losses, and nutrient leaching. Conversely, delayed irrigation induces acute plant water stress, impairing yield.

This platform replaces static scheduling with an autonomous multi-agent software architecture grounded in:
1. **FAO-56 Penman-Monteith Physics Equations**: 13-step thermodynamic reference evapotranspiration ($ET_0$) and crop evapotranspiration ($ET_c = ET_0 \times K_c$).
2. **Dynamic Soil Water Balance Modeling**: Continuous accounting of Total Available Water ($TAW$), Readily Available Water ($RAW$), root-zone depletion ($D_r$), and water stress index ($K_s$).
3. **Deep Reinforcement Learning (DRL)**: Official Gymnasium environment (`IrrigationGymEnv`) with a calibrated PPO Actor-Critic policy network balancing crop stress reduction and water conservation.
4. **Interactive Agricultural Digital Twin**: 2D SVG farm zone topology canvas, manual irrigation controls with application efficiency ($\eta$), multi-day batch scenario simulation, and telemetry event history.
5. **Multi-Zone Hydraulic Coordination**: Schedule deconfliction preventing simultaneous zone irrigation from exceeding pump flow capacity ($Q_{\max} = 50{,}000\text{ L/h}$) with priority-based water rationing.
6. **Explainable AI (XAI)**: Synthesizes natural language advisories attributing every recommendation to exact agronomic and physical facts.

> **Architectural Guarantee**: All numerical values ($ET_0$, $ET_c$, application depths in mm, volumes in Liters, soil stress indices, crop coefficients $K_c$) originate strictly from validated mathematical equations and machine learning models — **never from LLM hallucinations**.

---

## Multi-Agent Architecture

The core decision system operates as a 10-node sequential agent workflow orchestrated using **LangGraph**:

```mermaid
flowchart TD
    START([Start Workflow]) --> WeatherNode[1. Weather Agent]
    WeatherNode --> SoilNode[2. Soil Moisture Agent]
    SoilNode --> CropNode[3. Crop Intelligence Agent]
    CropNode --> ET0Node[4. ET₀ Prediction Module]
    ET0Node --> HistNode[5. Historical Intelligence Agent]
    HistNode --> DecisionNode[6. Irrigation Decision Agent]
    DecisionNode --> ZoneNode[7. Zone Irrigation Agent]
    ZoneNode --> OptNode[8. Water Conservation Agent]
    OptNode --> RiskNode[9. Risk & Anomaly Agent]
    RiskNode --> AdvisoryNode[10. Farmer Advisory / XAI Agent]
    AdvisoryNode --> END([Final State & Advisory])
```

### Specialized Agents

1. **Weather Intelligence Agent (`WeatherAgent`)**:
   - Ingests agro-meteorology from NASA POWER and OpenWeatherMap APIs.
   - Evaluates rain forecasts, wind velocities, and ambient freezing/heatwave thresholds.
2. **Soil Moisture Agent (`SoilAgent`)**:
   - Models zone soil profiles ($\theta$, $\theta_{FC}$, $\theta_{WP}$).
   - Computes Total Available Water ($TAW$), Readily Available Water ($RAW$), and root-zone depletion ($D_r$).
3. **Crop Intelligence Agent (`CropAgent`)**:
   - Ingests crop phenology across FAO-56 growth stages (`initial`, `development`, `mid`, `late`).
   - Dynamically interpolates $K_c$ coefficients and root depth ($Z_r$) to compute crop water requirement ($ET_c$).
4. **$ET_0$ Prediction Module (`ET0PredictionModule`)**:
   - Computes 13-step FAO-56 Penman-Monteith reference evapotranspiration ($ET_0$).
   - Features a Scikit-Learn `GradientBoostingRegressor` ML model pipeline achieving $R^2 > 0.98$.
5. **Historical Intelligence Agent (`HistoricalAgent`)**:
   - Audits 30-day cumulative rainfall and 7-day irrigation usage.
   - Detects historical over/under-irrigation trends and volumetric consumption in Liters.
6. **Irrigation Decision Agent (`IrrigationDecisionAgent`)**:
   - Multi-criteria agricultural rules engine evaluating weather, depletion, and stress.
   - Produces priority-ranked directives (`REQUIRED`, `POSTPONED`, `NOT_REQUIRED`).
7. **Zone Irrigation Agent (`ZoneIrrigationAgent`)**:
   - Multi-zone precision scheduler handling heterogeneous soils, crops, and emitter hydraulic limits.
8. **Water Conservation & Optimization Agent (`WaterOptimizationAgent`)**:
   - Computes water savings in mm, percentage reduction, and Liters saved vs conventional baseline schedules.
   - Audits over-irrigation prevention (averted deep drainage) and under-irrigation safeguards.
9. **Risk & Anomaly Agent (`RiskAnomalyAgent`)**:
   - Evaluates hazards: frost ($\le 2^\circ\text{C}$), heatwaves ($\ge 38^\circ\text{C}$), rain conflict ($\ge 5\text{ mm}$), high wind ($\ge 8\text{ m/s}$), waterlogging, severe drought, and sensor anomalies.
10. **Farmer Advisory Agent (`FarmerAdvisoryAgent`)**:
    - Synthesizes transparent, explainable natural language advisories attributing every recommendation to exact sensor and agro-climatic facts.

---

## Interactive Digital Twin & Platform Features

### 1. Interactive 2D Farm Canvas & Zone Inspection
- Visual SVG canvas of farm fields and sub-zones with live volumetric soil moisture ($\theta$) status.
- Color-coded condition indicators: Optimal (Emerald), Mild Stress (Amber), Severe Drought (Red), Saturated (Cyan).
- Inspection panel showing root-zone moisture positioning relative to Permanent Wilting Point (WP) and Field Capacity (FC), stress index ($K_s$), and irrigation method with efficiency ratings.

### 2. Manual Irrigation & Physical Refill Engine
- Interactive modal with real-time bidirectional conversion:
  $$\text{Volume (L)} = \text{Depth (mm)} \times \text{Area (ha)} \times 10{,}000$$
- Application efficiency adjustment ($\eta = 0.90$ for drip, $0.80$ for sprinkler, $0.65$ for surface).
- Net root-zone moisture replenishment:
  $$\Delta\theta = \frac{I_{\text{net}}}{10 \times Z_r}$$
- Automatic deep percolation calculation when $\theta_{\text{theo}} > \theta_{FC}$:
  $$DP = (\theta_{\text{theo}} - \theta_{FC}) \times 10 \times Z_r$$
- Pumping duration computation from emitter flow rate ($Q$):
  $$T_{\text{min}} = \left(\frac{V_L}{Q}\right) \times 60$$

### 3. Multi-Day Scenario Studio & Batch Simulation
- Stepper controls to advance time by $1$ day, $3$ days, or custom durations up to $30$ days.
- Preset meteorological stress scenarios:
  - **Extreme Drydown**: $0\text{ mm}$ rainfall to simulate rapid depletion and drought onset.
  - **Monsoon Storm**: High precipitation ($35\text{ mm/day}$) to test waterlogging safeguards.
  - **Autonomous Refill**: Evaluates automated trigger thresholds.
- Batch simulation banner reporting cumulative rain, cumulative $ET_0$, final moisture levels, and accumulated stress-days per zone.

### 4. Zone Telemetry Dynamics & Historical Event Audit
- Interactive Recharts `ComposedChart` plotting time-series volumetric soil moisture ($\theta$) alongside applied irrigation depths.
- Visual reference thresholds for Field Capacity (FC) and Permanent Wilting Point (WP).
- Tabular event log displaying timestamp, decision outcome, volume applied, duration, atmospheric demand ($ET_0, ET_c$), and confidence scores.

### 5. FAO-56 Penman-Monteith 13-Step Thermodynamic Breakdown Modal
- Accessible via the **"Thermodynamic Breakdown (FAO-56)"** button in the digital twin.
- **Thermodynamic Balance Tab**: Displays grass reference $ET_0$, crop $ET_c$, daily water requirement in L/ha/day, and energy partitioning (Radiation component $R_n$ vs. Aerodynamic component $u_2(e_s - e_a)$).
- **13-Step Equation Trace Tab**: Step-by-step mathematical derivation with equations, intermediate values, and Allen et al. (1998) references.
- **Climate Simulator Tab**: Real-time microclimate sensitivity analysis sliders for $T_{\max}, T_{\min}$, wind speed, and solar radiation.

### 6. Water Conservation Summary Board
- Aggregates multi-day irrigation records over rolling windows ($7$ to $90$ days).
- Computes Irrigation Water Use Efficiency ($\text{IWUE} = \frac{ET_c}{\text{Applied}}$).
- Visual comparison against a configurable conventional fixed-interval baseline (default $6.0\text{ mm/day}$).
- Recharts daily trend chart plotting conventional baseline, crop demand $ET_c$, rainfall, and actual water applied.

### 7. Deep Reinforcement Learning (DRL) & PPO Benchmark Card
- Implements `IrrigationGymEnv` conforming to the official Gymnasium API.
- PPO Actor-Critic policy evaluator computing action probabilities over $[0, 5, 10, 15, 25]\text{ mm}$.
- Side-by-side benchmarking card comparing the neural policy against classical FAO-56 rules.
- Policy alignment classifications: `AGREE`, `DEFICIT_SAVINGS`, `RAIN_HARVEST`, and `DIVERGENT` with explainable commentary.

### 8. Consolidated Farm Schedule & Hydraulic Deconfliction
- Multi-zone schedule coordinator enforcing shared main pump flow capacity ($Q_{\max} = 50{,}000\text{ L/h}$).
- Staggers conflicting simultaneous zone starts into sequential, non-overlapping operational windows ($T_{\text{start}} \rightarrow T_{\text{end}}$).
- Priority-based water rationing when total farm demand exceeds shared water budget.

---

## REST API Reference

The FastAPI backend provides a comprehensive, documented REST API under `/api/v1`:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/health` | System and database connectivity health probe |
| `GET` | `/api/v1/health/database` | Detailed PostgreSQL connection diagnostics |
| `GET` | `/api/v1/farms` | List all farms, fields, and zones with live telemetry |
| `GET` | `/api/v1/farms/{farm_id}` | Retrieve details of a specific farm |
| `GET` | `/api/v1/farms/{farm_id}/schedule` | Consolidated multi-zone deconflicted irrigation schedule |
| `GET` | `/api/v1/crops` | List seeded FAO-56 crop profiles, growth stages, and $K_c$ curves |
| `GET` | `/api/v1/crops/{name}` | Retrieve crop profile and phenology by name |
| `POST` | `/api/v1/irrigation/decision` | Execute 10-agent LangGraph irrigation decision workflow |
| `GET` | `/api/v1/irrigation/history` | Query persistent decision execution audit records |
| `GET` | `/api/v1/et0/derivation` | 13-step FAO-56 Penman-Monteith equation derivation trace |
| `POST` | `/api/v1/et0/calculate` | Calculate FAO-56 $ET_0$ with custom weather parameters |
| `POST` | `/api/v1/rl/benchmark` | Side-by-side benchmark: PPO Policy vs. Rule-Based Engine |
| `GET` | `/api/v1/analytics/conservation-summary` | Water conservation performance, IWUE, and trend data |
| `POST` | `/api/v1/simulation/advance` | Advance virtual farm IoT telemetry by 1 day |
| `POST` | `/api/v1/simulation/batch-advance` | Advance virtual farm simulation across multi-day batch scenario |
| `POST` | `/api/v1/simulation/irrigate-manual` | Apply manual irrigation with physical moisture refill and percolation |
| `GET` | `/api/v1/agents/zones/{zone_id}/history` | Retrieve historical irrigation events for a zone |
| `GET` | `/api/v1/agents/zones/{zone_id}/soil-history` | Retrieve raw volumetric soil moisture telemetry records |
| `POST` | `/api/v1/agents/run` | Trigger multi-agent pipeline from raw dictionary context |

---

## Tech Stack

- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0, PostgreSQL 17, Alembic, Pydantic v2
- **Orchestration**: LangGraph, LangChain
- **Machine Learning & DRL**: Scikit-Learn (Gradient Boosting Regressor), Gymnasium 1.4, NumPy, Pandas
- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS v4, Lucide Icons, Recharts
- **Simulation**: Custom physical digital twin, FAO-56 Penman-Monteith thermodynamic engine

---

## Getting Started

### 1. Prerequisites
- Python 3.12+
- Node.js 20+ & npm / pnpm
- PostgreSQL 17 running on localhost:5432 (`autonomous_farming` database)

---

### ⚡ 2. Single-Command Startup (Frontend + Backend Connected)

To launch both the FastAPI backend and Vite frontend with a single command from the project root:

```powershell
# Option A: Cross-platform Python launcher (recommended)
python start.py

# Option B: Windows Batch launcher
start.bat

# Option C: PowerShell script
.\start.ps1

# Option D: npm root script
npm start
```

Both servers start concurrently:
- **Frontend**: `http://localhost:3000` (auto-proxies `/api` requests to backend port 8080)
- **Backend API & Swagger**: `http://localhost:8080/docs`
- Pressing `Ctrl+C` cleanly terminates both processes.

---

### 3. Manual Component-by-Component Setup (Alternative)

#### Backend Setup
```powershell
cd backend

# Activate virtual environment
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Run migrations and seed database
alembic upgrade head
python -m app.database.seed

# Run the complete test suite (259 tests)
pytest -v

# Start FastAPI backend server (port 8080)
uvicorn app.main:app --reload --port 8080
```

#### Frontend Setup
```powershell
cd frontend

# Install packages
npm install

# Type-check and production build
npx tsc --noEmit
npx vite build

# Start development dev server (port 3000)
npm run dev
```

Open **`http://localhost:3000`** in your browser to explore the **Virtual Farm & Digital Twin**, **Water Conservation Board**, **PPO Policy Benchmark**, and **Interactive Decision Console**.

---

## Testing & Quality Assurance

The codebase includes an extensive automated test suite covering all services, physics calculations, machine learning components, agent execution states, and REST API endpoints:

```powershell
# Run all backend tests
pytest tests/ -v

# Output: 259 passed in 13.5s (100% pass rate)
```

Test coverage includes:
- FAO-56 Penman-Monteith 13-step calculation verification
- Root-zone soil water balance, $TAW$, $RAW$, and depletion equations
- Gymnasium environment step dynamics, deep percolation, and reward accounting
- PPO policy inference, softmax probability generation, and alignment classification
- Multi-zone schedule coordination, pump flow limits, and water budget rationing
- Full 10-node LangGraph orchestration workflow error containment and telemetry persistence

"""
Automated Experimental Evaluation Pipeline (Phase 21).

Evaluates 3 irrigation scheduling strategies across 4 canonical agricultural
scenarios over 30-day simulated seasons in ``IrrigationGymEnv``:

Scenarios:
1. Normal Conditions    (moderate ET0, occasional light rain, 22% initial SM)
2. Dry Conditions       (high ET0, zero rain, 18% initial SM)
3. Rainy Conditions     (low ET0, frequent rainfall, 26% initial SM)
4. Drought Conditions   (extreme heatwave ET0, zero rain, 13.5% initial SM)

Strategies:
1. Timer-Based Baseline     (fixed 15 mm every 3 days, calendar-driven)
2. Threshold-Based Baseline (fixed 15 mm whenever SM < 18.0%)
3. Proposed PPO Agent       (trained PPOPolicyInference neural + FAO-56 priors)

Outputs structured metrics (Water Saving %, ETc-to-Applied-Water Demand Ratio
[legacy field iwue_score; dimensionless, not yield-based irrigation water
productivity], Stress Index, Frequency, Deep Percolation, Crop Water Satisfaction %,
Episode Reward) to CSV and JSON.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from app.service.ppo_policy import PPOPolicyInference
from app.service.rl_environment import DISCRETE_ACTIONS, IrrigationGymEnv
from app.service.water_optimization_engine import compute_irrigation_demand_ratio


@dataclass(frozen=True)
class ScenarioSpec:
    """Configuration for a 30-day evaluation scenario."""

    name: str
    soil_moisture_pct: float
    field_capacity_pct: float
    wilting_point_pct: float
    et0_mm: float
    etc_mm: float
    daily_rain_prob: float
    daily_rain_mean_mm: float
    temperature_c: float


EVALUATION_SCENARIOS: list[ScenarioSpec] = [
    ScenarioSpec(
        name="Normal",
        soil_moisture_pct=22.0,
        field_capacity_pct=30.0,
        wilting_point_pct=12.0,
        et0_mm=4.5,
        etc_mm=4.9,
        daily_rain_prob=0.20,
        daily_rain_mean_mm=6.0,
        temperature_c=26.0,
    ),
    ScenarioSpec(
        name="Dry",
        soil_moisture_pct=18.0,
        field_capacity_pct=30.0,
        wilting_point_pct=12.0,
        et0_mm=6.5,
        etc_mm=7.2,
        daily_rain_prob=0.0,
        daily_rain_mean_mm=0.0,
        temperature_c=33.0,
    ),
    ScenarioSpec(
        name="Rainy",
        soil_moisture_pct=26.0,
        field_capacity_pct=30.0,
        wilting_point_pct=12.0,
        et0_mm=3.0,
        etc_mm=3.3,
        daily_rain_prob=0.65,
        daily_rain_mean_mm=16.0,
        temperature_c=22.0,
    ),
    ScenarioSpec(
        name="Drought",
        soil_moisture_pct=13.5,
        field_capacity_pct=30.0,
        wilting_point_pct=12.0,
        et0_mm=8.5,
        etc_mm=9.5,
        daily_rain_prob=0.0,
        daily_rain_mean_mm=0.0,
        temperature_c=39.0,
    ),
]

STRATEGIES: list[str] = ["Timer_Baseline", "Threshold_Baseline", "Proposed_PPO"]


@dataclass
class EvaluationRow:
    """Aggregated evaluation metrics for one (Scenario, Strategy) pair."""

    scenario: str
    strategy: str
    episodes: int
    days_per_episode: int
    total_water_applied_mm: float
    water_saving_vs_timer_pct: float
    mean_stress_index: float
    stress_days: float
    irrigation_frequency: float
    deep_percolation_mm: float
    crop_water_satisfaction_pct: float
    # Dimensionless ETc-to-Applied-Water Demand Ratio (not yield-based irrigation water productivity)
    iwue_score: float
    total_reward: float


def _depth_to_action_idx(target_mm: float) -> int:
    """Map a continuous depth in mm to nearest discrete IrrigationGymEnv action index."""
    diffs = [abs(d - target_mm) for d in DISCRETE_ACTIONS]
    return int(np.argmin(diffs))


class ScenarioEvaluator:
    """
    Runs automated 4-scenario x 3-strategy experiments on ``IrrigationGymEnv``.
    """

    def __init__(self, days: int = 30, n_seeds: int = 5, base_seed: int = 100) -> None:
        self.days = days
        self.n_seeds = n_seeds
        self.base_seed = base_seed
        self.ppo_policy = PPOPolicyInference()

    def _run_single_episode(
        self,
        scenario: ScenarioSpec,
        strategy: str,
        seed: int,
    ) -> dict[str, float]:
        env = IrrigationGymEnv(continuous_actions=False, max_steps=self.days)
        rng = np.random.default_rng(seed)

        init_rain = (
            float(rng.uniform(4.0, scenario.daily_rain_mean_mm * 1.4))
            if rng.random() < scenario.daily_rain_prob
            else 0.0
        )
        obs, _ = env.reset(
            seed=seed,
            options={
                "soil_moisture_pct": scenario.soil_moisture_pct,
                "field_capacity_pct": scenario.field_capacity_pct,
                "wilting_point_pct": scenario.wilting_point_pct,
                "et0_mm": scenario.et0_mm,
                "etc_mm": scenario.etc_mm,
                "forecast_rain_mm": init_rain,
                "temperature_c": scenario.temperature_c,
                "growth_stage_idx": 2,
            },
        )

        total_water = 0.0
        total_etc = 0.0
        total_perc = 0.0
        total_reward = 0.0
        stresses: list[float] = []
        stress_days = 0
        irrig_events = 0

        for day_idx in range(self.days):
            sm, fc, wp, et0, etc, rain, temp, _, ks = obs

            # Enforce scenario weather pattern consistently across strategies for fair comparison
            if scenario.daily_rain_prob > 0.0:
                rain = (
                    float(rng.uniform(5.0, scenario.daily_rain_mean_mm * 1.5))
                    if rng.random() < scenario.daily_rain_prob
                    else 0.0
                )
            else:
                rain = 0.0
            env._current_state[3] = scenario.et0_mm + float(rng.normal(0.0, 0.25))
            env._current_state[4] = scenario.etc_mm + float(rng.normal(0.0, 0.25))
            env._current_state[5] = rain
            env._current_state[6] = scenario.temperature_c + float(rng.normal(0.0, 0.6))
            total_etc += float(env._current_state[4])

            if strategy == "Timer_Baseline":
                # Calendar-based: apply 15mm (or 25mm) every 3 days regardless of rain/soil
                action_idx = 3 if (day_idx % 3 == 0) else 0
            elif strategy == "Threshold_Baseline":
                # Fixed moisture threshold: irrigate 15mm whenever moisture drops below 18%
                action_idx = 3 if sm < 18.0 else 0
            elif strategy == "Proposed_PPO":
                res = self.ppo_policy.evaluate_state(
                    soil_moisture_pct=float(sm),
                    field_capacity_pct=float(fc),
                    wilting_point_pct=float(wp),
                    et0_mm=float(env._current_state[3]),
                    etc_mm=float(env._current_state[4]),
                    forecast_rain_mm=float(rain),
                    temperature_c=float(env._current_state[6]),
                    growth_stage="mid",
                    stress_index=float(ks),
                )
                action_idx = res.action_index
            else:
                raise ValueError(f"Unknown strategy: {strategy}")

            obs, reward, terminated, truncated, info = env.step(action_idx)
            applied = float(info["action_applied_mm"])
            total_water += applied
            total_perc += float(info["deep_percolation_mm"])
            total_reward += float(reward)
            step_ks = float(info["stress_index"])
            stresses.append(step_ks)
            if step_ks > 0.10:
                stress_days += 1
            if applied > 0.0:
                irrig_events += 1
            if terminated or truncated:
                break

        mean_ks = float(np.mean(stresses)) if stresses else 0.0
        satisfaction_pct = max(0.0, (1.0 - mean_ks) * 100.0)
        # Consistent hydrological ETc / water_applied ratio (0.0 when no water applied)
        iwue = compute_irrigation_demand_ratio(total_etc, total_water)

        return {
            "total_water_mm": total_water,
            "mean_stress": mean_ks,
            "stress_days": float(stress_days),
            "irrig_events": float(irrig_events),
            "deep_percolation_mm": total_perc,
            "satisfaction_pct": satisfaction_pct,
            "iwue": iwue,
            "total_reward": total_reward,
        }

    def run_all(
        self,
        save_csv_path: str | None = None,
        save_json_path: str | None = None,
    ) -> list[EvaluationRow]:
        """Run all 4 scenarios x 3 strategies and optionally export CSV/JSON."""
        raw_results: dict[tuple[str, str], dict[str, float]] = {}

        for scenario in EVALUATION_SCENARIOS:
            for strategy in STRATEGIES:
                ep_metrics = [
                    self._run_single_episode(scenario, strategy, seed=self.base_seed + s)
                    for s in range(self.n_seeds)
                ]
                raw_results[(scenario.name, strategy)] = {
                    k: float(np.mean([m[k] for m in ep_metrics]))
                    for k in ep_metrics[0]
                }

        rows: list[EvaluationRow] = []
        for scenario in EVALUATION_SCENARIOS:
            timer_water = raw_results[(scenario.name, "Timer_Baseline")]["total_water_mm"]
            for strategy in STRATEGIES:
                agg = raw_results[(scenario.name, strategy)]
                saving_pct = (
                    ((timer_water - agg["total_water_mm"]) / timer_water) * 100.0
                    if timer_water > 0
                    else 0.0
                )
                rows.append(
                    EvaluationRow(
                        scenario=scenario.name,
                        strategy=strategy,
                        episodes=self.n_seeds,
                        days_per_episode=self.days,
                        total_water_applied_mm=round(agg["total_water_mm"], 2),
                        water_saving_vs_timer_pct=round(saving_pct, 2),
                        mean_stress_index=round(agg["mean_stress"], 4),
                        stress_days=round(agg["stress_days"], 1),
                        irrigation_frequency=round(agg["irrig_events"], 1),
                        deep_percolation_mm=round(agg["deep_percolation_mm"], 2),
                        crop_water_satisfaction_pct=round(agg["satisfaction_pct"], 2),
                        iwue_score=round(agg["iwue"], 2),
                        total_reward=round(agg["total_reward"], 3),
                    )
                )

        if save_csv_path:
            os.makedirs(os.path.dirname(os.path.abspath(save_csv_path)), exist_ok=True)
            fieldnames = list(asdict(rows[0]).keys())
            with open(save_csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for r in rows:
                    writer.writerow(asdict(r))

        if save_json_path:
            os.makedirs(os.path.dirname(os.path.abspath(save_json_path)), exist_ok=True)
            with open(save_json_path, "w", encoding="utf-8") as f:
                json.dump([asdict(r) for r in rows], f, indent=2)

        return rows

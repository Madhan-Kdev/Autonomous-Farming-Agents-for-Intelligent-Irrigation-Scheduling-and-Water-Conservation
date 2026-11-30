"""
Standalone Baseline Irrigation Strategies (Phase 20).

Implements the two classical non-AI agricultural baselines specified in the
Master Project Specification for quantitative comparison against the Agentic /
PPO platform:

1. Baseline 1 — Timer-Based Irrigation (``TimerBaselineStrategy``):
   Fixed calendar schedule applying a constant depth every N days regardless
   of soil moisture, ETc demand, or forecast rainfall.
2. Baseline 2 — Threshold-Based Irrigation (``ThresholdBaselineStrategy``):
   Simple soil-moisture trigger applying a fixed depth whenever volumetric
   soil moisture drops below a static threshold percentage.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from app.ml.evaluator import EVALUATION_SCENARIOS, ScenarioSpec
from app.service.rl_environment import DISCRETE_ACTIONS, IrrigationGymEnv


@dataclass(frozen=True)
class BaselineDecision:
    """Single-step decision emitted by a baseline strategy."""

    strategy: str
    should_irrigate: bool
    recommended_mm: float
    action_index: int
    rationale: str


class TimerBaselineStrategy:
    """Baseline 1: Fixed-calendar timer irrigation."""

    def __init__(self, interval_days: int = 3, fixed_depth_mm: float = 15.0) -> None:
        if interval_days < 1:
            raise ValueError("interval_days must be >= 1")
        self.interval_days = interval_days
        self.fixed_depth_mm = fixed_depth_mm
        self._action_idx = int(np.argmin([abs(d - fixed_depth_mm) for d in DISCRETE_ACTIONS]))

    def decide(self, day_index: int) -> BaselineDecision:
        if day_index % self.interval_days == 0:
            depth = DISCRETE_ACTIONS[self._action_idx]
            return BaselineDecision(
                strategy="Timer_Baseline",
                should_irrigate=True,
                recommended_mm=depth,
                action_index=self._action_idx,
                rationale=f"Calendar trigger (day {day_index} mod {self.interval_days} == 0): apply {depth} mm.",
            )
        return BaselineDecision(
            strategy="Timer_Baseline",
            should_irrigate=False,
            recommended_mm=0.0,
            action_index=0,
            rationale=f"Off-schedule calendar day {day_index}: skip irrigation.",
        )


class ThresholdBaselineStrategy:
    """Baseline 2: Static volumetric soil-moisture threshold trigger."""

    def __init__(self, threshold_pct: float = 18.0, fixed_depth_mm: float = 15.0) -> None:
        self.threshold_pct = threshold_pct
        self.fixed_depth_mm = fixed_depth_mm
        self._action_idx = int(np.argmin([abs(d - fixed_depth_mm) for d in DISCRETE_ACTIONS]))

    def decide(self, soil_moisture_pct: float) -> BaselineDecision:
        if soil_moisture_pct < self.threshold_pct:
            depth = DISCRETE_ACTIONS[self._action_idx]
            return BaselineDecision(
                strategy="Threshold_Baseline",
                should_irrigate=True,
                recommended_mm=depth,
                action_index=self._action_idx,
                rationale=(
                    f"Moisture {soil_moisture_pct:.1f}% < threshold {self.threshold_pct:.1f}%: "
                    f"apply fixed {depth} mm."
                ),
            )
        return BaselineDecision(
            strategy="Threshold_Baseline",
            should_irrigate=False,
            recommended_mm=0.0,
            action_index=0,
            rationale=(
                f"Moisture {soil_moisture_pct:.1f}% >= threshold {self.threshold_pct:.1f}%: "
                "no irrigation."
            ),
        )


@dataclass
class BaselineScenarioSummary:
    """Aggregated baseline performance on a single scenario."""

    scenario: str
    strategy: str
    days: int
    total_water_mm: float
    irrigation_events: int
    mean_stress_index: float
    deep_percolation_mm: float
    total_reward: float


def run_baseline_comparison(
    days: int = 30,
    interval_days: int = 3,
    threshold_pct: float = 18.0,
    fixed_depth_mm: float = 15.0,
    seed: int = 42,
    save_csv_path: str | None = None,
    save_json_path: str | None = None,
) -> list[BaselineScenarioSummary]:
    """
    Execute both standalone baselines across all 4 canonical scenarios.
    """
    timer = TimerBaselineStrategy(interval_days=interval_days, fixed_depth_mm=fixed_depth_mm)
    threshold = ThresholdBaselineStrategy(threshold_pct=threshold_pct, fixed_depth_mm=fixed_depth_mm)

    summaries: list[BaselineScenarioSummary] = []

    for scenario in EVALUATION_SCENARIOS:
        for strategy_name in ("Timer_Baseline", "Threshold_Baseline"):
            env = IrrigationGymEnv(continuous_actions=False, max_steps=days)
            rng = np.random.default_rng(seed)
            obs, _ = env.reset(
                seed=seed,
                options={
                    "soil_moisture_pct": scenario.soil_moisture_pct,
                    "field_capacity_pct": scenario.field_capacity_pct,
                    "wilting_point_pct": scenario.wilting_point_pct,
                    "et0_mm": scenario.et0_mm,
                    "etc_mm": scenario.etc_mm,
                    "forecast_rain_mm": 0.0,
                    "temperature_c": scenario.temperature_c,
                    "growth_stage_idx": 2,
                },
            )

            total_water = 0.0
            total_perc = 0.0
            total_reward = 0.0
            events = 0
            stresses: list[float] = []

            for day_idx in range(days):
                rain = (
                    float(rng.uniform(5.0, scenario.daily_rain_mean_mm * 1.5))
                    if (scenario.daily_rain_prob > 0 and rng.random() < scenario.daily_rain_prob)
                    else 0.0
                )
                env._current_state[3] = scenario.et0_mm
                env._current_state[4] = scenario.etc_mm
                env._current_state[5] = rain
                env._current_state[6] = scenario.temperature_c

                if strategy_name == "Timer_Baseline":
                    decision = timer.decide(day_idx)
                else:
                    decision = threshold.decide(float(obs[0]))

                obs, reward, term, trunc, info = env.step(decision.action_index)
                applied = float(info["action_applied_mm"])
                total_water += applied
                total_perc += float(info["deep_percolation_mm"])
                total_reward += float(reward)
                stresses.append(float(info["stress_index"]))
                if applied > 0.0:
                    events += 1
                if term or trunc:
                    break

            summaries.append(
                BaselineScenarioSummary(
                    scenario=scenario.name,
                    strategy=strategy_name,
                    days=days,
                    total_water_mm=round(total_water, 2),
                    irrigation_events=events,
                    mean_stress_index=round(float(np.mean(stresses)), 4),
                    deep_percolation_mm=round(total_perc, 2),
                    total_reward=round(total_reward, 3),
                )
            )

    if save_csv_path and summaries:
        os.makedirs(os.path.dirname(os.path.abspath(save_csv_path)), exist_ok=True)
        with open(save_csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(asdict(summaries[0]).keys()))
            writer.writeheader()
            for s in summaries:
                writer.writerow(asdict(s))

    if save_json_path and summaries:
        os.makedirs(os.path.dirname(os.path.abspath(save_json_path)), exist_ok=True)
        with open(save_json_path, "w", encoding="utf-8") as f:
            json.dump([asdict(s) for s in summaries], f, indent=2)

    return summaries

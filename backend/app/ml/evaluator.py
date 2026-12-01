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
        self.ppo_policy = PPOPolicyInference(use_expert_priors=True)
        self.pure_ppo_policy = PPOPolicyInference(use_expert_priors=False)

    def _run_single_episode(
        self,
        scenario: ScenarioSpec,
        strategy: str,
        seed: int,
    ) -> dict[str, float]:
        env = IrrigationGymEnv(continuous_actions=False, max_steps=self.days)
        rng = np.random.default_rng(seed)
        action_rng = np.random.default_rng(seed + 9999)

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
        total_unmet_demand = 0.0
        total_perc = 0.0
        total_reward = 0.0
        stresses: list[float] = []
        sm_trajectory: list[float] = [float(obs[0])]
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
            day_et0 = scenario.et0_mm + float(rng.normal(0.0, 0.25))
            day_etc = scenario.etc_mm + float(rng.normal(0.0, 0.25))
            day_temp = scenario.temperature_c + float(rng.normal(0.0, 0.6))
            env._current_state[3] = day_et0
            env._current_state[4] = day_etc
            env._current_state[5] = rain
            env._current_state[6] = day_temp
            total_etc += float(day_etc)

            if strategy == "Timer_Baseline":
                # Calendar-based: apply 15mm every 3 days regardless of rain/soil
                action_idx = 3 if (day_idx % 3 == 0) else 0
            elif strategy == "Threshold_Baseline":
                # Fixed moisture threshold: irrigate 15mm whenever moisture drops below 18%
                action_idx = 3 if sm < 18.0 else 0
            elif strategy == "Proposed_PPO":
                res = self.ppo_policy.evaluate_state(
                    soil_moisture_pct=float(sm),
                    field_capacity_pct=float(fc),
                    wilting_point_pct=float(wp),
                    et0_mm=float(day_et0),
                    etc_mm=float(day_etc),
                    forecast_rain_mm=float(rain),
                    temperature_c=float(day_temp),
                    growth_stage="mid",
                    stress_index=float(ks),
                    use_expert_priors=True,
                )
                action_idx = res.action_index
            elif strategy == "Pure_PPO":
                res = self.pure_ppo_policy.evaluate_state(
                    soil_moisture_pct=float(sm),
                    field_capacity_pct=float(fc),
                    wilting_point_pct=float(wp),
                    et0_mm=float(day_et0),
                    etc_mm=float(day_etc),
                    forecast_rain_mm=float(rain),
                    temperature_c=float(day_temp),
                    growth_stage="mid",
                    stress_index=float(ks),
                    use_expert_priors=False,
                )
                action_idx = res.action_index
            elif strategy == "Random_Baseline":
                action_idx = int(action_rng.integers(0, len(DISCRETE_ACTIONS)))
            else:
                raise ValueError(f"Unknown strategy: {strategy}")

            # Track floor-limited unmet ETc demand transparently
            pre_sm = float(sm)
            obs, reward, terminated, truncated, info = env.step(action_idx)
            applied = float(info["action_applied_mm"])
            post_sm = float(obs[0])
            sm_trajectory.append(post_sm)

            from app.service.soil_physics import step_soil_water_balance
            wb_check = step_soil_water_balance(
                initial_moisture_pct=pre_sm,
                field_capacity_pct=float(fc),
                wilting_point_pct=float(wp),
                root_depth_m=env.root_depth_m,
                observed_rainfall_mm=float(rain),
                gross_irrigation_mm=applied,
                irrigation_method="drip",
                etc_mm=float(day_etc),
                min_moisture_floor_factor=0.6,
            )
            total_unmet_demand += wb_check.unmet_etc_mm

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
            "total_etc_mm": total_etc,
            "unmet_demand_mm": total_unmet_demand,
            "mean_stress": mean_ks,
            "stress_days": float(stress_days),
            "irrig_events": float(irrig_events),
            "deep_percolation_mm": total_perc,
            "satisfaction_pct": satisfaction_pct,
            "iwue": iwue,
            "total_reward": total_reward,
            "min_sm_pct": float(min(sm_trajectory)),
            "max_sm_pct": float(max(sm_trajectory)),
            "final_sm_pct": float(sm_trajectory[-1]),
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

    def run_release3_validation(
        self,
        strategies: list[str] | None = None,
        n_seeds: int | None = None,
        save_csv_path: str | None = None,
        save_json_path: str | None = None,
    ) -> dict[str, Any]:
        """
        Run paired-seed ablation and statistical validation separating Pure_PPO
        (raw actor logits) from Proposed_PPO (Hybrid PPO with expert priors),
        Timer_Baseline, Threshold_Baseline, and Random_Baseline.
        """
        from scipy import stats as scipy_stats

        strat_list = strategies or [
            "Pure_PPO",
            "Proposed_PPO",
            "Timer_Baseline",
            "Threshold_Baseline",
            "Random_Baseline",
        ]
        k_seeds = int(n_seeds if n_seeds is not None else self.n_seeds)
        seeds = [self.base_seed + s for s in range(k_seeds)]

        per_episode: dict[tuple[str, str], list[dict[str, float]]] = {}
        summary_rows: list[dict[str, Any]] = []

        metrics_to_summarize = [
            "total_water_mm",
            "mean_stress",
            "stress_days",
            "deep_percolation_mm",
            "irrig_events",
            "total_etc_mm",
            "unmet_demand_mm",
            "iwue",
            "total_reward",
            "min_sm_pct",
            "max_sm_pct",
            "final_sm_pct",
        ]
        # Physical domain bounds (lower, upper) for bounded-metric CI transparency
        metric_bounds: dict[str, tuple[float | None, float | None]] = {
            "total_water_mm": (0.0, None),
            "mean_stress": (0.0, 1.0),
            "stress_days": (0.0, float(self.days)),
            "deep_percolation_mm": (0.0, None),
            "irrig_events": (0.0, float(self.days)),
            "total_etc_mm": (0.0, None),
            "unmet_demand_mm": (0.0, None),
            "demand_ratio": (0.0, None),
            "total_reward": (None, None),
            "min_sm_pct": (0.0, 100.0),
            "max_sm_pct": (0.0, 100.0),
            "final_sm_pct": (0.0, 100.0),
        }

        def _mean_std_ci(vals: list[float]) -> tuple[float, float, float, float]:
            arr = np.asarray(vals, dtype=np.float64)
            mean_v = float(np.mean(arr))
            if len(arr) <= 1:
                return mean_v, 0.0, mean_v, mean_v
            std_v = float(np.std(arr, ddof=1))
            se = std_v / np.sqrt(len(arr))
            t_crit = float(scipy_stats.t.ppf(0.975, df=len(arr) - 1))
            half = t_crit * se
            return mean_v, std_v, mean_v - half, mean_v + half

        for scenario in EVALUATION_SCENARIOS:
            for strategy in strat_list:
                ep_list = [
                    self._run_single_episode(scenario, strategy, seed=sd)
                    for sd in seeds
                ]
                per_episode[(scenario.name, strategy)] = ep_list

                row: dict[str, Any] = {
                    "scenario": scenario.name,
                    "strategy": strategy,
                    "episodes": k_seeds,
                    "days_per_episode": self.days,
                    "seeds": seeds,
                }
                for m_key in metrics_to_summarize:
                    m_vals = [ep[m_key] for ep in ep_list]
                    m_mean, m_std, ci_lo, ci_hi = _mean_std_ci(m_vals)
                    out_key = "demand_ratio" if m_key == "iwue" else m_key
                    lo_bound, hi_bound = metric_bounds.get(out_key, (None, None))
                    crosses_bound = (
                        (lo_bound is not None and ci_lo < lo_bound)
                        or (hi_bound is not None and ci_hi > hi_bound)
                    )
                    bounded_lo = max(lo_bound, ci_lo) if lo_bound is not None else ci_lo
                    bounded_hi = min(hi_bound, ci_hi) if hi_bound is not None else ci_hi

                    row[f"{out_key}_mean"] = round(m_mean, 4)
                    row[f"{out_key}_std"] = round(m_std, 4)
                    row[f"{out_key}_ci95_low"] = round(ci_lo, 4)
                    row[f"{out_key}_ci95_high"] = round(ci_hi, 4)
                    row[f"{out_key}_ci95_bounded_low"] = round(bounded_lo, 4)
                    row[f"{out_key}_ci95_bounded_high"] = round(bounded_hi, 4)
                    row[f"{out_key}_ci95_crosses_bound"] = bool(crosses_bound)
                summary_rows.append(row)

        paired_pairs = [
            ("Pure_PPO", "Timer_Baseline"),
            ("Pure_PPO", "Threshold_Baseline"),
            ("Proposed_PPO", "Pure_PPO"),
            ("Proposed_PPO", "Timer_Baseline"),
            ("Proposed_PPO", "Threshold_Baseline"),
        ]
        paired_comparisons: list[dict[str, Any]] = []
        for scenario in EVALUATION_SCENARIOS:
            for strat_a, strat_b in paired_pairs:
                if strat_a not in strat_list or strat_b not in strat_list:
                    continue
                eps_a = per_episode[(scenario.name, strat_a)]
                eps_b = per_episode[(scenario.name, strat_b)]
                comp: dict[str, Any] = {
                    "scenario": scenario.name,
                    "strategy_a": strat_a,
                    "strategy_b": strat_b,
                    "n_pairs": k_seeds,
                }
                for metric in ("total_reward", "total_water_mm", "mean_stress"):
                    diffs = np.array([a[metric] - b[metric] for a, b in zip(eps_a, eps_b)], dtype=np.float64)
                    d_mean, d_std, d_lo, d_hi = _mean_std_ci(diffs.tolist())
                    zero_variance = bool(k_seeds <= 1 or d_std <= 1e-12)

                    if k_seeds <= 1:
                        t_val: float | None = None
                        p_num: float | None = None
                        t_status = "not_estimable_n_le_1"
                    elif d_std <= 1e-12:
                        # Paired t-test is not estimable when paired differences have zero variance
                        t_val = None
                        p_num = None
                        t_status = "not_estimable_zero_variance"
                    else:
                        t_stat, p_val = scipy_stats.ttest_rel(
                            [a[metric] for a in eps_a],
                            [b[metric] for b in eps_b],
                        )
                        t_val = float(t_stat)
                        p_num = float(p_val)
                        t_status = "estimable"

                    # Supplementary exact two-sided sign test (separate non-parametric test; ties excluded)
                    n_pos = int(np.sum(diffs > 1e-12))
                    n_neg = int(np.sum(diffs < -1e-12))
                    n_nonzero = n_pos + n_neg
                    if n_nonzero > 0:
                        sign_p = float(
                            scipy_stats.binomtest(n_pos, n_nonzero, p=0.5, alternative="two-sided").pvalue
                        )
                    else:
                        sign_p = 1.0

                    comp[f"{metric}_diff_mean"] = round(d_mean, 4)
                    comp[f"{metric}_diff_std"] = round(d_std, 4)
                    comp[f"{metric}_diff_ci95_low"] = round(d_lo, 4)
                    comp[f"{metric}_diff_ci95_high"] = round(d_hi, 4)
                    comp[f"{metric}_zero_variance"] = zero_variance
                    comp[f"{metric}_constant_effect"] = round(d_mean, 4) if zero_variance else None
                    comp[f"{metric}_t_test_status"] = t_status
                    comp[f"{metric}_t_stat"] = round(t_val, 4) if t_val is not None else None
                    comp[f"{metric}_p_value"] = round(p_num, 6) if p_num is not None else None
                    comp[f"{metric}_sign_test_n_pos"] = n_pos
                    comp[f"{metric}_sign_test_n_nonzero"] = n_nonzero
                    comp[f"{metric}_sign_test_p_value"] = round(sign_p, 6)
                paired_comparisons.append(comp)

        payload = {
            "episodes_per_cell": k_seeds,
            "days_per_episode": self.days,
            "seeds": seeds,
            "strategies": strat_list,
            "statistical_methodology": {
                "confidence_interval_method": (
                    "Unconstrained two-sided Student's t-interval (mean +/- t_{0.975, n-1} * SD/sqrt(n)); "
                    "bounded metrics additionally report ci95_bounded_low/high clamped to physical bounds "
                    "and ci95_crosses_bound when the unconstrained t-interval crosses a physical boundary."
                ),
                "paired_test_method": (
                    "Two-sided paired t-test (df = n - 1) when paired-difference SD > 1e-12; "
                    "explicitly marked not_estimable_zero_variance (t_stat=None, p_value=None) when SD == 0."
                ),
                "supplementary_nonparametric_test": (
                    "Exact two-sided binomial sign test on non-zero paired differences (H0: P(D>0)=0.5, ties excluded)."
                ),
            },
            "summary_rows": summary_rows,
            "paired_comparisons": paired_comparisons,
        }

        if save_csv_path and summary_rows:
            os.makedirs(os.path.dirname(os.path.abspath(save_csv_path)), exist_ok=True)
            csv_keys = [k for k in summary_rows[0].keys() if k != "seeds"]
            with open(save_csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=csv_keys)
                writer.writeheader()
                for r in summary_rows:
                    writer.writerow({k: r[k] for k in csv_keys})

        if save_json_path:
            os.makedirs(os.path.dirname(os.path.abspath(save_json_path)), exist_ok=True)
            with open(save_json_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)

        return payload

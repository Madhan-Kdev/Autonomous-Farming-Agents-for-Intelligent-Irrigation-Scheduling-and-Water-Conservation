"""
Release 3 Regression Tests: PPO & Reinforcement Learning Validation.

Covers Task H requirements:
- Pure PPO inference without expert priors vs Hybrid PPO with expert priors
- Separation and action consistency across MLPActorCritic, PPOPolicyInference, and IrrigationGymEnv
- PPO clipping and GAE advantage calculations
- Reward-component behavior on controlled agricultural states
- Reproducible paired-seed evaluation and baseline fairness
- Verification that evaluation never mutates trained model weights
"""

from __future__ import annotations

import os
import tempfile

import numpy as np
import pytest

from app.ml.evaluator import EVALUATION_SCENARIOS, ScenarioEvaluator
from app.ml.ppo_trainer import MLPActorCritic, PPOConfig, PPOTrainer, normalize_obs, softmax
from app.service.baselines import ThresholdBaselineStrategy, TimerBaselineStrategy
from app.service.ppo_policy import PPOPolicyInference
from app.service.rl_environment import DISCRETE_ACTIONS, IrrigationGymEnv


ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WEIGHTS_PATH = os.path.join(ROOT_DIR, "ml", "ppo_irrigation_weights.npz")


class TestPureVsHybridPPOSeparation:
    def test_pure_ppo_matches_raw_actor_network_without_priors(self):
        pure = PPOPolicyInference(weights_path=WEIGHTS_PATH, use_expert_priors=False)
        assert pure.model_source == "pure_ppo_mlp"
        raw_model = MLPActorCritic.load(WEIGHTS_PATH)

        sm, fc, wp, et0, etc, rain, temp = 16.0, 30.0, 12.0, 6.5, 7.2, 0.0, 33.0
        res = pure.evaluate_state(
            soil_moisture_pct=sm,
            field_capacity_pct=fc,
            wilting_point_pct=wp,
            et0_mm=et0,
            etc_mm=etc,
            forecast_rain_mm=rain,
            temperature_c=temp,
            growth_stage="mid",
            stress_index=0.556,
        )
        assert res.policy_mode == "pure_ppo"

        obs = np.array([sm, fc, wp, et0, etc, rain, temp, 2.0, 0.556], dtype=np.float32)
        logits, _ = raw_model.forward_actor(normalize_obs(obs))
        expected_probs = softmax(logits)[0]
        expected_idx = int(np.argmax(expected_probs))

        assert res.action_index == expected_idx
        assert res.action_mm == DISCRETE_ACTIONS[expected_idx]
        for idx, depth in enumerate(DISCRETE_ACTIONS):
            assert res.action_probabilities[f"{int(depth)}mm"] == pytest.approx(
                float(expected_probs[idx]), abs=1e-4
            )

    def test_pure_ppo_raises_if_weights_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_path = os.path.join(tmpdir, "nonexistent.npz")
            pure = PPOPolicyInference(weights_path=missing_path, use_expert_priors=False)
            with pytest.raises(RuntimeError, match="requires trained weights"):
                pure.evaluate_state(20.0, 30.0, 12.0, 5.0, 5.5, 0.0, 28.0)

    def test_hybrid_ppo_applies_expert_priors_distinct_from_pure_ppo(self):
        pure = PPOPolicyInference(weights_path=WEIGHTS_PATH, use_expert_priors=False)
        hybrid = PPOPolicyInference(weights_path=WEIGHTS_PATH, use_expert_priors=True)
        assert hybrid.model_source == "trained_ppo_mlp"

        # State near RAW threshold where expert priors strongly shift logits
        kwargs = dict(
            soil_moisture_pct=20.0,
            field_capacity_pct=30.0,
            wilting_point_pct=12.0,
            et0_mm=5.0,
            etc_mm=5.5,
            forecast_rain_mm=12.0,
            temperature_c=26.0,
            growth_stage="mid",
            stress_index=0.111,
        )
        r_pure = pure.evaluate_state(**kwargs)
        r_hybrid = hybrid.evaluate_state(**kwargs)
        assert r_pure.policy_mode == "pure_ppo"
        assert r_hybrid.policy_mode == "hybrid_ppo"
        assert r_pure.action_probabilities != r_hybrid.action_probabilities


class TestPPOAlgorithmAndRewardPhysics:
    def test_gae_terminal_and_discount_consistency(self):
        trainer = PPOTrainer(PPOConfig(gamma=0.99, gae_lambda=0.95))
        rewards = np.array([2.0, 1.0, -5.0], dtype=np.float64)
        values = np.array([1.0, 0.5, 0.2], dtype=np.float64)
        dones = np.array([False, True, True], dtype=bool)

        adv, ret = trainer._compute_gae(rewards, values, dones, next_value=0.0)
        # Step 2 (done=True): delta = -5.0 - 0.2 = -5.2
        assert adv[2] == pytest.approx(-5.2, abs=1e-6)
        # Step 1 (done=True): next_non_terminal=0.0 -> delta = 1.0 - 0.5 = 0.5
        assert adv[1] == pytest.approx(0.5, abs=1e-6)
        # Step 0 (done=False): delta = 2.0 + 0.99*0.5 - 1.0 = 1.495; + 0.99*0.95*0.5
        expected_adv0 = 1.495 + 0.99 * 0.95 * 0.5
        assert adv[0] == pytest.approx(expected_adv0, abs=1e-6)
        np.testing.assert_allclose(ret, adv + values, atol=1e-6)

    def test_ppo_clip_update_is_finite_and_updates_params(self):
        trainer = PPOTrainer(PPOConfig(total_episodes=20, rollout_episodes=5, ppo_epochs=2, batch_size=8, seed=7))
        obs = np.tile(np.array([20.0, 30.0, 12.0, 5.0, 5.5, 0.0, 28.0, 2.0, 0.1], dtype=np.float32), (16, 1))
        acts = np.array([0, 1, 2, 3] * 4, dtype=np.int64)
        old_lp = np.full(16, np.log(0.2), dtype=np.float64)
        adv = np.linspace(-1.0, 1.0, 16, dtype=np.float64)
        ret = np.linspace(0.0, 5.0, 16, dtype=np.float64)

        before = trainer.model.params["aw3"].copy()
        losses = trainer._ppo_update(obs, acts, old_lp, adv, ret)
        assert np.isfinite(losses["policy_loss"])
        assert np.isfinite(losses["value_loss"])
        assert np.isfinite(losses["entropy"])
        assert not np.allclose(before, trainer.model.params["aw3"])

    def test_reward_components_on_controlled_states(self):
        env = IrrigationGymEnv(continuous_actions=False, max_steps=30)

        # 1. No irrigation and no rainfall -> +2.0 health, 0 penalties
        env.reset(seed=1, options={"soil_moisture_pct": 26.0, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 4.0, "etc_mm": 4.0, "forecast_rain_mm": 0.0})
        _, r_opt, _, _, b_opt = env.step(0)
        assert r_opt == pytest.approx(2.0, abs=1e-3)
        assert b_opt["reward_breakdown"]["water_cost_penalty"] == 0.0
        assert b_opt["reward_breakdown"]["rain_waste_penalty"] == 0.0

        # 2. Irrigation below rainfall threshold (rain=4.9 < 5.0) -> no rain waste penalty
        env.reset(seed=1, options={"soil_moisture_pct": 24.0, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 4.0, "etc_mm": 4.0, "forecast_rain_mm": 4.9})
        _, _, _, _, b_below = env.step(3)  # 15mm
        assert b_below["reward_breakdown"]["rain_waste_penalty"] == 0.0
        assert b_below["reward_breakdown"]["water_cost_penalty"] == pytest.approx(-1.2, abs=1e-3)

        # 3. Irrigation at or above rainfall threshold (rain >= 5.0) -> -1.5 * action_mm
        env.reset(seed=1, options={"soil_moisture_pct": 24.0, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 4.0, "etc_mm": 4.0, "forecast_rain_mm": 5.0})
        _, _, _, _, b_at_thresh = env.step(3)  # 15mm -> -22.5
        assert b_at_thresh["reward_breakdown"]["rain_waste_penalty"] == pytest.approx(-22.5, abs=1e-3)

        env.reset(seed=1, options={"soil_moisture_pct": 24.0, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 4.0, "etc_mm": 4.0, "forecast_rain_mm": 10.0})
        _, _, _, _, b_prop = env.step(2)  # 10mm -> -15.0 (proves proportional to action_mm)
        assert b_prop["reward_breakdown"]["rain_waste_penalty"] == pytest.approx(-15.0, abs=1e-3)

        # 4. Zero irrigation during rainfall -> no rain waste penalty
        env.reset(seed=1, options={"soil_moisture_pct": 24.0, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 4.0, "etc_mm": 4.0, "forecast_rain_mm": 15.0})
        _, _, _, _, b_zero_rain = env.step(0)
        assert b_zero_rain["reward_breakdown"]["rain_waste_penalty"] == 0.0

        # 5. Deep percolation penalty when overflowing FC (-0.40 * DP)
        env.reset(seed=1, options={"soil_moisture_pct": 29.0, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 2.0, "etc_mm": 2.0, "forecast_rain_mm": 0.0})
        _, _, _, _, b_dp = env.step(4)  # 25mm -> net 22.5mm -> overflow
        assert b_dp["deep_percolation_mm"] > 0.0
        assert b_dp["reward_breakdown"]["percolation_penalty"] == pytest.approx(
            -0.40 * b_dp["deep_percolation_mm"], abs=0.02
        )

        # 6. Wilting-point stress & 7. Drought rescue irrigation
        env.reset(seed=1, options={"soil_moisture_pct": 12.5, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 6.0, "etc_mm": 6.0, "forecast_rain_mm": 0.0})
        _, r_skip, _, _, b_skip = env.step(0)
        assert b_skip["reward_breakdown"]["wilting_disaster_penalty"] == -5.0

        env.reset(seed=1, options={"soil_moisture_pct": 12.5, "field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "et0_mm": 6.0, "etc_mm": 6.0, "forecast_rain_mm": 0.0})
        _, r_rescue, _, _, b_rescue = env.step(4)  # 25mm rescue
        assert b_rescue["reward_breakdown"]["wilting_disaster_penalty"] == 0.0
        assert r_rescue > r_skip


class TestFairEvaluationAndReproducibility:
    def test_evaluation_is_reproducible_and_does_not_mutate_weights(self):
        ev = ScenarioEvaluator(days=10, n_seeds=3, base_seed=100)
        weights_before = {
            k: v.copy() for k, v in ev.pure_ppo_policy._trained_model.params.items()
        }

        res1 = ev.run_release3_validation(n_seeds=3)
        res2 = ev.run_release3_validation(n_seeds=3)

        assert res1 == res2
        assert len(res1["summary_rows"]) == len(EVALUATION_SCENARIOS) * 5
        for k, arr in ev.pure_ppo_policy._trained_model.params.items():
            np.testing.assert_array_equal(weights_before[k], arr)

    def test_baseline_definitions_match_evaluator(self):
        timer = TimerBaselineStrategy(interval_days=3, fixed_depth_mm=15.0)
        thresh = ThresholdBaselineStrategy(threshold_pct=18.0, fixed_depth_mm=15.0)
        assert timer.decide(0).action_index == 3
        assert timer.decide(0).recommended_mm == 15.0
        assert thresh.decide(17.9).action_index == 3
        assert thresh.decide(18.0).action_index == 0

    def test_rainy_zero_water_demand_ratio_is_zero(self):
        ev = ScenarioEvaluator(days=15, n_seeds=3, base_seed=100)
        res = ev.run_release3_validation(strategies=["Pure_PPO", "Proposed_PPO"], n_seeds=3)
        rainy_rows = [r for r in res["summary_rows"] if r["scenario"] == "Rainy"]
        for row in rainy_rows:
            if row["total_water_mm_mean"] == 0.0:
                assert row["demand_ratio_mean"] == 0.0

    def test_zero_variance_and_nonzero_variance_paired_stats_and_ci_bounds(self):
        ev = ScenarioEvaluator(days=30, n_seeds=10, base_seed=100)
        res = ev.run_release3_validation(
            strategies=["Pure_PPO", "Proposed_PPO", "Timer_Baseline"],
            n_seeds=10,
        )
        assert "statistical_methodology" in res

        comps = {(c["scenario"], c["strategy_a"], c["strategy_b"]): c for c in res["paired_comparisons"]}

        # 1. Zero-variance positive difference: Dry Pure_PPO vs Timer_Baseline water (+100.0 mm)
        c_pos = comps[("Dry", "Pure_PPO", "Timer_Baseline")]
        assert c_pos["total_water_mm_zero_variance"] is True
        assert c_pos["total_water_mm_constant_effect"] == pytest.approx(100.0, abs=1e-4)
        assert c_pos["total_water_mm_t_test_status"] == "not_estimable_zero_variance"
        assert c_pos["total_water_mm_t_stat"] is None
        assert c_pos["total_water_mm_p_value"] is None
        assert c_pos["total_water_mm_sign_test_n_pos"] == 10
        assert c_pos["total_water_mm_sign_test_p_value"] == pytest.approx(2.0 * (0.5 ** 10), abs=1e-5)

        # 2. Zero-variance negative difference: Rainy Pure_PPO vs Timer_Baseline water (-150.0 mm)
        c_neg = comps[("Rainy", "Pure_PPO", "Timer_Baseline")]
        assert c_neg["total_water_mm_zero_variance"] is True
        assert c_neg["total_water_mm_constant_effect"] == pytest.approx(-150.0, abs=1e-4)
        assert c_neg["total_water_mm_t_test_status"] == "not_estimable_zero_variance"
        assert c_neg["total_water_mm_p_value"] is None
        assert c_neg["total_water_mm_sign_test_n_pos"] == 0
        assert c_neg["total_water_mm_sign_test_n_nonzero"] == 10
        assert c_neg["total_water_mm_sign_test_p_value"] == pytest.approx(2.0 * (0.5 ** 10), abs=1e-5)

        # 3. Zero-variance zero difference: Rainy Proposed_PPO vs Pure_PPO reward (0.0)
        c_zero = comps[("Rainy", "Proposed_PPO", "Pure_PPO")]
        assert c_zero["total_reward_zero_variance"] is True
        assert c_zero["total_reward_constant_effect"] == 0.0
        assert c_zero["total_reward_t_test_status"] == "not_estimable_zero_variance"
        assert c_zero["total_reward_p_value"] is None
        assert c_zero["total_reward_sign_test_n_nonzero"] == 0
        assert c_zero["total_reward_sign_test_p_value"] == 1.0

        # 4. Non-zero-variance paired difference: Normal Pure_PPO vs Timer_Baseline reward
        c_var = comps[("Normal", "Pure_PPO", "Timer_Baseline")]
        assert c_var["total_reward_zero_variance"] is False
        assert c_var["total_reward_constant_effect"] is None
        assert c_var["total_reward_t_test_status"] == "estimable"
        assert c_var["total_reward_t_stat"] is not None
        assert c_var["total_reward_p_value"] is not None

        # 5. Bounded CI clamping when unconstrained t-CI crosses physical boundary
        rows = {(r["scenario"], r["strategy"]): r for r in res["summary_rows"]}
        norm_timer = rows[("Normal", "Timer_Baseline")]
        assert norm_timer["mean_stress_ci95_low"] < 0.0
        assert norm_timer["mean_stress_ci95_crosses_bound"] is True
        assert norm_timer["mean_stress_ci95_bounded_low"] == 0.0

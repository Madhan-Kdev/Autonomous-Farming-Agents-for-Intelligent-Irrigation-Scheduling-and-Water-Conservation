"""
Unit and integration tests for the PPO Actor-Critic training pipeline (Phase 12).
"""

from __future__ import annotations

import json
import os
import tempfile

import numpy as np
import pytest

from app.ml.ppo_trainer import MLPActorCritic, PPOConfig, PPOTrainer, normalize_obs
from app.service.ppo_policy import PPOPolicyInference


class TestMLPActorCritic:
    def test_forward_shapes(self):
        model = MLPActorCritic(obs_dim=9, act_dim=5, seed=7)
        x = np.zeros((4, 9), dtype=np.float64)
        logits, _ = model.forward_actor(x)
        values, _ = model.forward_critic(x)
        assert logits.shape == (4, 5)
        assert values.shape == (4,)

    def test_save_and_load_weights(self):
        model = MLPActorCritic(obs_dim=9, act_dim=5, seed=11)
        x = np.ones((1, 9), dtype=np.float64) * 0.5
        logits_before, _ = model.forward_actor(x)

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "weights.npz")
            model.save(path)
            assert os.path.isfile(path)
            loaded = MLPActorCritic.load(path)
            logits_after, _ = loaded.forward_actor(x)
            np.testing.assert_allclose(logits_before, logits_after, atol=1e-7)


class TestPPOTrainer:
    def test_compute_gae(self):
        trainer = PPOTrainer(PPOConfig(total_episodes=10, rollout_episodes=5))
        rewards = np.array([1.0, 1.0, 1.0], dtype=np.float64)
        values = np.array([0.5, 0.5, 0.5], dtype=np.float64)
        dones = np.array([False, False, True], dtype=bool)
        adv, ret = trainer._compute_gae(rewards, values, dones, next_value=0.0)
        assert adv.shape == (3,)
        assert ret.shape == (3,)
        assert adv[2] == pytest.approx(0.5, abs=1e-6)

    def test_short_training_updates_weights_and_saves_artifacts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            w_path = os.path.join(tmpdir, "ppo_weights.npz")
            m_path = os.path.join(tmpdir, "ppo_metrics.json")

            cfg = PPOConfig(
                total_episodes=40,
                max_steps_per_episode=15,
                rollout_episodes=10,
                ppo_epochs=2,
                batch_size=32,
                seed=42,
            )
            trainer = PPOTrainer(cfg)
            initial_aw3 = trainer.model.params["aw3"].copy()

            results = trainer.train(save_weights_path=w_path, save_metrics_path=m_path)

            assert not np.allclose(initial_aw3, trainer.model.params["aw3"])
            assert os.path.isfile(w_path)
            assert os.path.isfile(m_path)
            assert results["total_episodes"] == 40
            assert "evaluation" in results

            with open(m_path, "r", encoding="utf-8") as f:
                saved_metrics = json.load(f)
            assert saved_metrics["total_episodes"] == 40

            # Verify PPOPolicyInference loads trained weights
            policy = PPOPolicyInference(weights_path=w_path)
            assert policy.model_source == "trained_ppo_mlp"
            res = policy.evaluate_state(
                soil_moisture_pct=16.0,
                field_capacity_pct=30.0,
                wilting_point_pct=12.0,
                et0_mm=5.5,
                etc_mm=6.0,
                forecast_rain_mm=0.0,
                temperature_c=31.0,
            )
            assert res.action_mm >= 0.0
            assert sum(res.action_probabilities.values()) == pytest.approx(1.0, abs=0.01)

    def test_production_trained_weights_exist_and_beat_random(self):
        root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        metrics_path = os.path.join(root_dir, "ml", "ppo_training_metrics.json")
        weights_path = os.path.join(root_dir, "ml", "ppo_irrigation_weights.npz")

        assert os.path.isfile(weights_path)
        assert os.path.isfile(metrics_path)
        with open(metrics_path, "r", encoding="utf-8") as f:
            metrics = json.load(f)
        assert metrics["evaluation"]["reward_gain_over_random"] > 0.0

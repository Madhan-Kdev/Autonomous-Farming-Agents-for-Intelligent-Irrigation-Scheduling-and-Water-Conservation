"""
Proximal Policy Optimization (PPO) Trainer for Agricultural Irrigation Scheduling.

Implements a complete Actor-Critic PPO training loop in pure NumPy + Gymnasium
against ``IrrigationGymEnv`` without requiring heavy GPU frameworks:
- Observation normalization (running / domain-scaled 9D state vector)
- 2-layer MLP Actor (9 -> 64 -> 32 -> 5 discrete irrigation depths)
- 2-layer MLP Critic (9 -> 64 -> 32 -> 1 state value estimate)
- Generalized Advantage Estimation (GAE-Lambda)
- Clipped Surrogate PPO Objective + Value MSE Loss + Entropy Bonus
- Analytic backpropagation + Adam optimizer
- Checkpoint persistence (.npz weights + .json training metrics)
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.service.rl_environment import DISCRETE_ACTIONS, IrrigationGymEnv

logger = logging.getLogger(__name__)

# Domain normalization scales for the 9D observation vector:
# [sm, fc, wp, et0, etc, rain, temp, stage_idx, ks]
OBS_SCALE = np.array([40.0, 40.0, 20.0, 15.0, 20.0, 50.0, 50.0, 3.0, 1.0], dtype=np.float32)
OBS_SHIFT = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)


def normalize_obs(obs: np.ndarray) -> np.ndarray:
    """Scale raw 9D agricultural state into approximately [-1, 2] range."""
    return (obs - OBS_SHIFT) / OBS_SCALE


def softmax(logits: np.ndarray) -> np.ndarray:
    """Numerically stable softmax over last axis."""
    shifted = logits - np.max(logits, axis=-1, keepdims=True)
    exp_v = np.exp(shifted)
    return exp_v / np.sum(exp_v, axis=-1, keepdims=True)


class AdamOptimizer:
    """Lightweight Adam optimizer for dictionary of NumPy parameter arrays."""

    def __init__(self, params: dict[str, np.ndarray], lr: float = 3e-4, beta1: float = 0.9, beta2: float = 0.999, eps: float = 1e-8) -> None:
        self.lr = lr
        self.beta1 = beta1
        self.beta2 = beta2
        self.eps = eps
        self.t = 0
        self.m = {k: np.zeros_like(v) for k, v in params.items()}
        self.v = {k: np.zeros_like(v) for k, v in params.items()}

    def step(self, params: dict[str, np.ndarray], grads: dict[str, np.ndarray], max_grad_norm: float = 0.5) -> None:
        """Apply clipped Adam gradient update in-place."""
        # Global gradient norm clipping
        total_norm_sq = sum(float(np.sum(g * g)) for g in grads.values())
        total_norm = np.sqrt(total_norm_sq)
        clip_coef = max_grad_norm / (total_norm + 1e-6)
        scale = min(1.0, clip_coef)

        self.t += 1
        for k, param in params.items():
            if k not in grads:
                continue
            g = grads[k] * scale
            self.m[k] = self.beta1 * self.m[k] + (1.0 - self.beta1) * g
            self.v[k] = self.beta2 * self.v[k] + (1.0 - self.beta2) * (g * g)
            m_hat = self.m[k] / (1.0 - self.beta1 ** self.t)
            v_hat = self.v[k] / (1.0 - self.beta2 ** self.t)
            param -= self.lr * m_hat / (np.sqrt(v_hat) + self.eps)


class MLPActorCritic:
    """
    2-Layer Tanh MLP Actor-Critic network (9 -> 64 -> 32 -> 5 / 1).
    """

    def __init__(self, obs_dim: int = 9, act_dim: int = 5, hidden1: int = 64, hidden2: int = 32, seed: int = 42) -> None:
        rng = np.random.default_rng(seed)

        def init_layer(fan_in: int, fan_out: int, gain: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
            std = gain * np.sqrt(2.0 / (fan_in + fan_out))
            w = rng.normal(0.0, std, size=(fan_in, fan_out)).astype(np.float64)
            b = np.zeros(fan_out, dtype=np.float64)
            return w, b

        # Shared-free separate actor and critic heads for clean stability
        aw1, ab1 = init_layer(obs_dim, hidden1, gain=np.sqrt(2.0))
        aw2, ab2 = init_layer(hidden1, hidden2, gain=np.sqrt(2.0))
        aw3, ab3 = init_layer(hidden2, act_dim, gain=0.01)

        cw1, cb1 = init_layer(obs_dim, hidden1, gain=np.sqrt(2.0))
        cw2, cb2 = init_layer(hidden1, hidden2, gain=np.sqrt(2.0))
        cw3, cb3 = init_layer(hidden2, 1, gain=1.0)

        self.params: dict[str, np.ndarray] = {
            "aw1": aw1, "ab1": ab1, "aw2": aw2, "ab2": ab2, "aw3": aw3, "ab3": ab3,
            "cw1": cw1, "cb1": cb1, "cw2": cw2, "cb2": cb2, "cw3": cw3, "cb3": cb3,
        }

    def forward_actor(self, x: np.ndarray) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """Forward pass through actor MLP; returns logits and cache for backprop."""
        x = np.atleast_2d(x).astype(np.float64)
        z1 = x @ self.params["aw1"] + self.params["ab1"]
        h1 = np.tanh(z1)
        z2 = h1 @ self.params["aw2"] + self.params["ab2"]
        h2 = np.tanh(z2)
        logits = h2 @ self.params["aw3"] + self.params["ab3"]
        cache = {"x": x, "h1": h1, "h2": h2, "logits": logits}
        return logits, cache

    def forward_critic(self, x: np.ndarray) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """Forward pass through critic MLP; returns state values and cache."""
        x = np.atleast_2d(x).astype(np.float64)
        z1 = x @ self.params["cw1"] + self.params["cb1"]
        h1 = np.tanh(z1)
        z2 = h1 @ self.params["cw2"] + self.params["cb2"]
        h2 = np.tanh(z2)
        values = (h2 @ self.params["cw3"] + self.params["cb3"]).squeeze(-1)
        cache = {"x": x, "h1": h1, "h2": h2}
        return values, cache

    def get_action_and_value(self, obs: np.ndarray, rng: np.random.Generator) -> tuple[int, float, float, np.ndarray]:
        """Sample discrete action from policy and estimate state value."""
        x = normalize_obs(obs)
        logits, _ = self.forward_actor(x)
        probs = softmax(logits)[0]
        action = int(rng.choice(len(probs), p=probs))
        log_prob = float(np.log(probs[action] + 1e-8))
        value, _ = self.forward_critic(x)
        return action, log_prob, float(value[0]), probs

    def save(self, filepath: str) -> None:
        """Save all network weights to compressed .npz archive."""
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        np.savez(filepath, **self.params)

    @classmethod
    def load(cls, filepath: str) -> "MLPActorCritic":
        """Load network weights from .npz archive."""
        model = cls()
        data = np.load(filepath)
        for k in model.params:
            if k in data:
                model.params[k] = data[k].astype(np.float64)
        return model


@dataclass
class PPOConfig:
    """Hyperparameters for PPO training."""

    total_episodes: int = 1200
    max_steps_per_episode: int = 30
    rollout_episodes: int = 15
    gamma: float = 0.99
    gae_lambda: float = 0.95
    clip_eps: float = 0.20
    vf_coef: float = 0.50
    ent_coef: float = 0.02
    learning_rate: float = 1.5e-3
    ppo_epochs: int = 5
    batch_size: int = 64
    seed: int = 42


class PPOTrainer:
    """
    Trains ``MLPActorCritic`` on ``IrrigationGymEnv`` using PPO-Clip.
    """

    def __init__(self, config: PPOConfig | None = None) -> None:
        self.config = config or PPOConfig()
        self.rng = np.random.default_rng(self.config.seed)
        self.env = IrrigationGymEnv(
            continuous_actions=False,
            max_steps=self.config.max_steps_per_episode,
        )
        self.model = MLPActorCritic(
            obs_dim=9,
            act_dim=len(DISCRETE_ACTIONS),
            seed=self.config.seed,
        )
        self.optimizer = AdamOptimizer(self.model.params, lr=self.config.learning_rate)

    def _compute_gae(
        self,
        rewards: np.ndarray,
        values: np.ndarray,
        dones: np.ndarray,
        next_value: float,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Compute Generalized Advantage Estimation (GAE-Lambda)."""
        n = len(rewards)
        advantages = np.zeros(n, dtype=np.float64)
        last_gae = 0.0
        for t in reversed(range(n)):
            if t == n - 1:
                next_non_terminal = 1.0 - float(dones[t])
                next_val = next_value
            else:
                next_non_terminal = 1.0 - float(dones[t])
                next_val = values[t + 1]
            delta = rewards[t] + self.config.gamma * next_val * next_non_terminal - values[t]
            last_gae = delta + self.config.gamma * self.config.gae_lambda * next_non_terminal * last_gae
            advantages[t] = last_gae
        returns = advantages + values
        return advantages, returns

    def _ppo_update(
        self,
        obs_batch: np.ndarray,
        act_batch: np.ndarray,
        old_log_probs: np.ndarray,
        advantages: np.ndarray,
        returns: np.ndarray,
    ) -> dict[str, float]:
        """Perform mini-batch PPO-Clip gradient updates and return loss metrics."""
        n = len(obs_batch)
        adv_norm = (advantages - np.mean(advantages)) / (np.std(advantages) + 1e-8)

        policy_losses: list[float] = []
        value_losses: list[float] = []
        entropies: list[float] = []

        for _ in range(self.config.ppo_epochs):
            indices = self.rng.permutation(n)
            for start in range(0, n, self.config.batch_size):
                idx = indices[start : start + self.config.batch_size]
                if len(idx) < 2:
                    continue

                b_obs = normalize_obs(obs_batch[idx])
                b_act = act_batch[idx]
                b_old_lp = old_log_probs[idx]
                b_adv = adv_norm[idx]
                b_ret = returns[idx]
                m = float(len(idx))

                # --- Actor forward + loss + backprop ---
                logits, acache = self.model.forward_actor(b_obs)
                probs = softmax(logits)
                chosen_probs = probs[np.arange(len(idx)), b_act]
                log_probs = np.log(chosen_probs + 1e-8)
                ratio = np.exp(log_probs - b_old_lp)

                surr1 = ratio * b_adv
                clipped_ratio = np.clip(ratio, 1.0 - self.config.clip_eps, 1.0 + self.config.clip_eps)
                surr2 = clipped_ratio * b_adv
                policy_loss = -float(np.mean(np.minimum(surr1, surr2)))

                entropy = -np.sum(probs * np.log(probs + 1e-8), axis=-1)
                mean_entropy = float(np.mean(entropy))

                # Analytic gradient of (-min(surr1, surr2) - ent_coef * H) wrt logits
                use_unclipped = (surr1 <= surr2) | (
                    (b_adv >= 0) & (ratio <= 1.0 + self.config.clip_eps)
                ) | ((b_adv < 0) & (ratio >= 1.0 - self.config.clip_eps))

                # d(-ratio * A)/d(log_p) = -ratio * A when active, 0 when clipped
                d_lp = np.where(use_unclipped, -ratio * b_adv, 0.0) / m
                # Gradient through log_prob: d(lp)/d(logits) = one_hot - probs
                one_hot = np.zeros_like(probs)
                one_hot[np.arange(len(idx)), b_act] = 1.0
                d_logits_policy = d_lp[:, None] * (one_hot - probs)

                # Gradient of -ent_coef * H wrt logits:
                # d(-H)/d(logits_j) = p_j * (log(p_j) + H)
                log_p_all = np.log(probs + 1e-8)
                d_logits_ent = (self.config.ent_coef / m) * probs * (log_p_all + entropy[:, None])

                d_logits = d_logits_policy + d_logits_ent

                # Actor backprop
                grads: dict[str, np.ndarray] = {}
                grads["aw3"] = acache["h2"].T @ d_logits
                grads["ab3"] = np.sum(d_logits, axis=0)
                dh2 = (d_logits @ self.model.params["aw3"].T) * (1.0 - acache["h2"] ** 2)
                grads["aw2"] = acache["h1"].T @ dh2
                grads["ab2"] = np.sum(dh2, axis=0)
                dh1 = (dh2 @ self.model.params["aw2"].T) * (1.0 - acache["h1"] ** 2)
                grads["aw1"] = acache["x"].T @ dh1
                grads["ab1"] = np.sum(dh1, axis=0)

                # --- Critic forward + MSE loss + backprop ---
                values, ccache = self.model.forward_critic(b_obs)
                v_diff = values - b_ret
                value_loss = 0.5 * float(np.mean(v_diff ** 2))
                d_val = (self.config.vf_coef / m) * v_diff[:, None]

                grads["cw3"] = ccache["h2"].T @ d_val
                grads["cb3"] = np.sum(d_val, axis=0)
                cdh2 = (d_val @ self.model.params["cw3"].T) * (1.0 - ccache["h2"] ** 2)
                grads["cw2"] = ccache["h1"].T @ cdh2
                grads["cb2"] = np.sum(cdh2, axis=0)
                cdh1 = (cdh2 @ self.model.params["cw2"].T) * (1.0 - ccache["h1"] ** 2)
                grads["cw1"] = ccache["x"].T @ cdh1
                grads["cb1"] = np.sum(cdh1, axis=0)

                self.optimizer.step(self.model.params, grads)

                policy_losses.append(policy_loss)
                value_losses.append(value_loss)
                entropies.append(mean_entropy)

        return {
            "policy_loss": round(float(np.mean(policy_losses)) if policy_losses else 0.0, 4),
            "value_loss": round(float(np.mean(value_losses)) if value_losses else 0.0, 4),
            "entropy": round(float(np.mean(entropies)) if entropies else 0.0, 4),
        }

    def train(
        self,
        save_weights_path: str | None = None,
        save_metrics_path: str | None = None,
    ) -> dict[str, Any]:
        """Run full PPO training across configured episodes."""
        episode_rewards: list[float] = []
        episode_water_mm: list[float] = []
        episode_stress_avg: list[float] = []
        update_logs: list[dict[str, Any]] = []

        num_updates = max(1, self.config.total_episodes // self.config.rollout_episodes)
        best_eval_reward = float("-inf")
        best_params = {k: v.copy() for k, v in self.model.params.items()}
        initial_lr = self.config.learning_rate
        initial_ent = self.config.ent_coef

        for update_idx in range(num_updates):
            # Linear LR and entropy annealing for tighter late-stage convergence
            progress = update_idx / max(1, num_updates)
            self.optimizer.lr = max(2e-4, initial_lr * (1.0 - 0.85 * progress))
            self.config.ent_coef = max(0.003, initial_ent * (1.0 - 0.85 * progress))

            buf_obs: list[np.ndarray] = []
            buf_act: list[int] = []
            buf_lp: list[float] = []
            buf_rew: list[float] = []
            buf_val: list[float] = []
            buf_done: list[bool] = []

            for ep in range(self.config.rollout_episodes):
                ep_seed = self.config.seed + update_idx * 100 + ep
                obs, _ = self.env.reset(seed=ep_seed)
                ep_rew = 0.0
                ep_water = 0.0
                ep_stresses: list[float] = []

                for _ in range(self.config.max_steps_per_episode):
                    act, lp, val, _ = self.model.get_action_and_value(obs, self.rng)
                    next_obs, reward, terminated, truncated, info = self.env.step(act)
                    done = terminated or truncated

                    buf_obs.append(obs)
                    buf_act.append(act)
                    buf_lp.append(lp)
                    buf_rew.append(float(reward))
                    buf_val.append(val)
                    buf_done.append(done)

                    ep_rew += float(reward)
                    ep_water += float(info.get("action_applied_mm", 0.0))
                    ep_stresses.append(float(info.get("stress_index", 0.0)))
                    obs = next_obs
                    if done:
                        break

                episode_rewards.append(round(ep_rew, 3))
                episode_water_mm.append(round(ep_water, 2))
                episode_stress_avg.append(round(float(np.mean(ep_stresses)), 4))

            # Bootstrap value = 0 since last episode terminated
            adv, ret = self._compute_gae(
                np.array(buf_rew, dtype=np.float64),
                np.array(buf_val, dtype=np.float64),
                np.array(buf_done, dtype=bool),
                next_value=0.0,
            )
            losses = self._ppo_update(
                np.array(buf_obs, dtype=np.float32),
                np.array(buf_act, dtype=np.int64),
                np.array(buf_lp, dtype=np.float64),
                adv,
                ret,
            )

            recent_r = float(np.mean(episode_rewards[-self.config.rollout_episodes :]))
            update_logs.append({
                "update": update_idx + 1,
                "episodes_completed": len(episode_rewards),
                "mean_episode_reward": round(recent_r, 3),
                **losses,
            })

            if recent_r > best_eval_reward and update_idx >= max(1, num_updates // 3):
                best_eval_reward = recent_r
                best_params = {k: v.copy() for k, v in self.model.params.items()}

        # Restore peak-performing checkpoint if training ran long enough
        if best_eval_reward > float("-inf"):
            self.model.params = {k: v.copy() for k, v in best_params.items()}

        # Restore original config values
        self.optimizer.lr = initial_lr
        self.config.ent_coef = initial_ent

        # Evaluate trained policy vs random baseline
        eval_summary = self.evaluate_vs_random(n_episodes=30)

        results = {
            "algorithm": "PPO-Clip (Actor-Critic MLP 9->64->32->5)",
            "total_episodes": len(episode_rewards),
            "total_steps": len(episode_rewards) * self.config.max_steps_per_episode,
            "initial_mean_reward": round(float(np.mean(episode_rewards[:10])), 3),
            "final_mean_reward": round(float(np.mean(episode_rewards[-10:])), 3),
            "reward_improvement": round(
                float(np.mean(episode_rewards[-10:]) - np.mean(episode_rewards[:10])), 3
            ),
            "evaluation": eval_summary,
            "update_logs": update_logs,
        }

        if save_weights_path:
            self.model.save(save_weights_path)
            logger.info("Saved trained PPO weights to %s", save_weights_path)

        if save_metrics_path:
            os.makedirs(os.path.dirname(os.path.abspath(save_metrics_path)), exist_ok=True)
            with open(save_metrics_path, "w", encoding="utf-8") as f:
                json.dump(results, f, indent=2)
            logger.info("Saved PPO training metrics to %s", save_metrics_path)

        return results

    def evaluate_vs_random(self, n_episodes: int = 30) -> dict[str, Any]:
        """Benchmark trained PPO policy against a uniform random policy."""
        def run_policy(use_ppo: bool) -> dict[str, float]:
            rewards, waters, stresses, percs = [], [], [], []
            rng_eval = np.random.default_rng(999)
            for ep in range(n_episodes):
                obs, _ = self.env.reset(seed=5000 + ep)
                ep_r, ep_w, ep_p = 0.0, 0.0, 0.0
                ep_s = []
                for _ in range(self.config.max_steps_per_episode):
                    if use_ppo:
                        logits, _ = self.model.forward_actor(normalize_obs(obs))
                        act = int(np.argmax(logits[0]))
                    else:
                        act = int(rng_eval.integers(0, len(DISCRETE_ACTIONS)))
                    obs, r, term, trunc, info = self.env.step(act)
                    ep_r += float(r)
                    ep_w += float(info["action_applied_mm"])
                    ep_p += float(info["deep_percolation_mm"])
                    ep_s.append(float(info["stress_index"]))
                    if term or trunc:
                        break
                rewards.append(ep_r)
                waters.append(ep_w)
                percs.append(ep_p)
                stresses.append(float(np.mean(ep_s)))
            return {
                "mean_reward": round(float(np.mean(rewards)), 3),
                "mean_water_mm": round(float(np.mean(waters)), 2),
                "mean_stress_index": round(float(np.mean(stresses)), 4),
                "mean_deep_percolation_mm": round(float(np.mean(percs)), 2),
            }

        ppo_metrics = run_policy(use_ppo=True)
        random_metrics = run_policy(use_ppo=False)
        return {
            "episodes_evaluated": n_episodes,
            "ppo_trained": ppo_metrics,
            "random_baseline": random_metrics,
            "reward_gain_over_random": round(
                ppo_metrics["mean_reward"] - random_metrics["mean_reward"], 3
            ),
        }

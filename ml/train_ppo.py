"""
Standalone CLI Script to Train the PPO Agricultural Irrigation Agent.

Usage (from project root):
    .\\backend\\.venv\\Scripts\\python.exe ml/train_ppo.py
"""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.ml.ppo_trainer import PPOConfig, PPOTrainer


def main() -> None:
    weights_path = os.path.join(ROOT_DIR, "ml", "ppo_irrigation_weights.npz")
    metrics_path = os.path.join(ROOT_DIR, "ml", "ppo_training_metrics.json")

    config = PPOConfig(
        total_episodes=1200,
        max_steps_per_episode=30,
        rollout_episodes=15,
        learning_rate=1.5e-3,
        ppo_epochs=5,
        batch_size=64,
        seed=42,
    )
    print("=" * 70)
    print("Training PPO Actor-Critic Agent on IrrigationGymEnv...")
    print(f"Episodes: {config.total_episodes} | Steps/ep: {config.max_steps_per_episode}")
    print("=" * 70)

    trainer = PPOTrainer(config=config)
    results = trainer.train(
        save_weights_path=weights_path,
        save_metrics_path=metrics_path,
    )

    ev = results["evaluation"]
    print(f"Initial Mean Reward (first 10 eps): {results['initial_mean_reward']}")
    print(f"Final Mean Reward   (last 10 eps) : {results['final_mean_reward']}")
    print(f"Reward Improvement                : {results['reward_improvement']:+.3f}")
    print("-" * 70)
    print("Evaluation (30 unseen episodes):")
    print(f"  PPO Trained    : Reward={ev['ppo_trained']['mean_reward']} | "
          f"Water={ev['ppo_trained']['mean_water_mm']}mm | "
          f"Stress={ev['ppo_trained']['mean_stress_index']} | "
          f"Percolation={ev['ppo_trained']['mean_deep_percolation_mm']}mm")
    print(f"  Random Baseline: Reward={ev['random_baseline']['mean_reward']} | "
          f"Water={ev['random_baseline']['mean_water_mm']}mm | "
          f"Stress={ev['random_baseline']['mean_stress_index']} | "
          f"Percolation={ev['random_baseline']['mean_deep_percolation_mm']}mm")
    print(f"  Gain vs Random : {ev['reward_gain_over_random']:+.3f}")
    print("=" * 70)
    print(f"Weights saved : {weights_path}")
    print(f"Metrics saved : {metrics_path}")


if __name__ == "__main__":
    main()

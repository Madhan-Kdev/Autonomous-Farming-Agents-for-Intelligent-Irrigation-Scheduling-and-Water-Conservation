"""
Automated 4-Scenario x 3-Strategy Evaluation Runner (Phase 21).

Usage (from project root):
    .\\backend\\.venv\\Scripts\\python.exe ml/run_evaluation.py
"""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.ml.evaluator import ScenarioEvaluator


def main() -> None:
    csv_path = os.path.join(ROOT_DIR, "data", "evaluation_results.csv")
    json_path = os.path.join(ROOT_DIR, "data", "evaluation_results.json")

    evaluator = ScenarioEvaluator(days=30, n_seeds=5, base_seed=100)
    rows = evaluator.run_all(save_csv_path=csv_path, save_json_path=json_path)

    print("=" * 100)
    print("Automated 4-Scenario x 3-Strategy Evaluation Results (30 days/episode, 5 seeds averaged)")
    print("=" * 100)
    header = (
        f"{'Scenario':<10} {'Strategy':<20} {'Water(mm)':>10} {'Save(%)':>9} "
        f"{'Stress':>8} {'StrDays':>8} {'Freq':>6} {'Perc(mm)':>9} {'Reward':>10}"
    )
    print(header)
    print("-" * 100)
    for r in rows:
        print(
            f"{r.scenario:<10} {r.strategy:<20} {r.total_water_applied_mm:>10.1f} "
            f"{r.water_saving_vs_timer_pct:>8.1f}% {r.mean_stress_index:>8.3f} "
            f"{r.stress_days:>8.1f} {r.irrigation_frequency:>6.1f} "
            f"{r.deep_percolation_mm:>9.1f} {r.total_reward:>10.2f}"
        )
    print("=" * 100)
    print(f"CSV exported : {csv_path}")
    print(f"JSON exported: {json_path}")


if __name__ == "__main__":
    main()

"""
Standalone Baseline Runner CLI (Phase 20).

Usage (from project root):
    .\\backend\\.venv\\Scripts\\python.exe ml/run_baselines.py
"""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.service.baselines import run_baseline_comparison


def main() -> None:
    csv_path = os.path.join(ROOT_DIR, "data", "baseline_results.csv")
    json_path = os.path.join(ROOT_DIR, "data", "baseline_results.json")

    rows = run_baseline_comparison(
        days=30,
        interval_days=3,
        threshold_pct=18.0,
        fixed_depth_mm=15.0,
        seed=42,
        save_csv_path=csv_path,
        save_json_path=json_path,
    )

    print("=" * 85)
    print("Standalone Baseline Systems Runner (Timer vs Threshold across 4 Scenarios)")
    print("=" * 85)
    print(f"{'Scenario':<10} {'Strategy':<20} {'Water(mm)':>10} {'Events':>8} {'Stress':>8} {'Perc(mm)':>10} {'Reward':>10}")
    print("-" * 85)
    for r in rows:
        print(
            f"{r.scenario:<10} {r.strategy:<20} {r.total_water_mm:>10.1f} "
            f"{r.irrigation_events:>8d} {r.mean_stress_index:>8.4f} "
            f"{r.deep_percolation_mm:>10.1f} {r.total_reward:>10.2f}"
        )
    print("=" * 85)
    print(f"CSV saved : {csv_path}")
    print(f"JSON saved: {json_path}")


if __name__ == "__main__":
    main()

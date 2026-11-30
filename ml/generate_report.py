"""
CLI Runner for Phase 25 Static Evaluation Report Generation.

Usage (from project root):
    .\\backend\\.venv\\Scripts\\python.exe ml/generate_report.py
"""

from __future__ import annotations

import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.ml.report_generator import generate_evaluation_report


def main() -> None:
    res = generate_evaluation_report(
        ppo_metrics_path=os.path.join(ROOT_DIR, "ml", "ppo_training_metrics.json"),
        eval_results_path=os.path.join(ROOT_DIR, "data", "evaluation_results.json"),
        output_csv_path=os.path.join(ROOT_DIR, "data", "final_evaluation_summary.csv"),
        output_md_path=os.path.join(ROOT_DIR, "docs", "EVALUATION_REPORT.md"),
    )
    print("=" * 70)
    print("Final Static Evaluation Report Generated Successfully!")
    print(f"  CSV Summary : {res['output_csv_path']}")
    print(f"  MD Report   : {res['output_md_path']}")
    print(f"  ET0 R2      : {res['et0_metrics']['r2']}")
    print("-" * 70)
    for row in res["summary_rows"]:
        print(
            f"  {row['strategy']:<20} | Mean Reward={row['mean_episode_reward']:>7.3f} | "
            f"Stress={row['mean_stress_index']:.4f} | Water={row['mean_water_applied_mm']}mm"
        )
    print("=" * 70)


if __name__ == "__main__":
    main()

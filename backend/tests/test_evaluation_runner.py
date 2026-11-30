"""
Tests for Phase 21 Automated 4-Scenario x 3-Strategy Evaluation Runner.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile

from app.ml.evaluator import EVALUATION_SCENARIOS, STRATEGIES, ScenarioEvaluator


def test_evaluator_runs_all_12_combinations():
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_path = os.path.join(tmpdir, "eval.csv")
        json_path = os.path.join(tmpdir, "eval.json")

        evaluator = ScenarioEvaluator(days=10, n_seeds=2, base_seed=42)
        rows = evaluator.run_all(save_csv_path=csv_path, save_json_path=json_path)

        assert len(rows) == len(EVALUATION_SCENARIOS) * len(STRATEGIES)
        assert os.path.isfile(csv_path)
        assert os.path.isfile(json_path)

        with open(csv_path, "r", encoding="utf-8") as f:
            csv_rows = list(csv.DictReader(f))
        assert len(csv_rows) == 12

        with open(json_path, "r", encoding="utf-8") as f:
            json_rows = json.load(f)
        assert len(json_rows) == 12


def test_ppo_beats_timer_on_rainy_water_savings_and_dry_stress():
    evaluator = ScenarioEvaluator(days=15, n_seeds=2, base_seed=100)
    rows = evaluator.run_all()
    lookup = {(r.scenario, r.strategy): r for r in rows}

    # Rainy: PPO saves substantial water compared to blind Timer
    assert lookup[("Rainy", "Proposed_PPO")].water_saving_vs_timer_pct > 50.0
    # Dry: PPO keeps crop stress strictly lower than Timer
    assert lookup[("Dry", "Proposed_PPO")].mean_stress_index < lookup[("Dry", "Timer_Baseline")].mean_stress_index

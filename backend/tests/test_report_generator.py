"""
Tests for Phase 25 Static Evaluation Report Generator.
"""

from __future__ import annotations

import csv
import os
import tempfile

from app.ml.report_generator import generate_evaluation_report


def test_generate_evaluation_report_creates_csv_and_markdown():
    root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    ppo_metrics = os.path.join(root_dir, "ml", "ppo_training_metrics.json")
    eval_results = os.path.join(root_dir, "data", "evaluation_results.json")

    with tempfile.TemporaryDirectory() as tmpdir:
        csv_out = os.path.join(tmpdir, "summary.csv")
        md_out = os.path.join(tmpdir, "REPORT.md")

        res = generate_evaluation_report(
            ppo_metrics_path=ppo_metrics,
            eval_results_path=eval_results,
            output_csv_path=csv_out,
            output_md_path=md_out,
        )

        assert os.path.isfile(csv_out)
        assert os.path.isfile(md_out)
        assert len(res["summary_rows"]) == 3

        with open(csv_out, "r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 3

        with open(md_out, "r", encoding="utf-8") as f:
            md_text = f.read()
        assert "Final Experimental Evaluation Report" in md_text
        assert "Proposed_PPO" in md_text
        assert "Timer_Baseline" in md_text

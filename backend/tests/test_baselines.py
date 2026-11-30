"""
Unit and Integration Tests for Phase 20 Standalone Baseline Strategies.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from app.service.baselines import (
    ThresholdBaselineStrategy,
    TimerBaselineStrategy,
    run_baseline_comparison,
)


class TestTimerBaseline:
    def test_triggers_on_interval_days(self):
        timer = TimerBaselineStrategy(interval_days=3, fixed_depth_mm=15.0)
        d0 = timer.decide(0)
        d1 = timer.decide(1)
        d3 = timer.decide(3)
        assert d0.should_irrigate is True
        assert d0.recommended_mm == 15.0
        assert d1.should_irrigate is False
        assert d1.recommended_mm == 0.0
        assert d3.should_irrigate is True

    def test_invalid_interval_raises(self):
        with pytest.raises(ValueError):
            TimerBaselineStrategy(interval_days=0)


class TestThresholdBaseline:
    def test_triggers_below_threshold(self):
        thresh = ThresholdBaselineStrategy(threshold_pct=18.0, fixed_depth_mm=15.0)
        low = thresh.decide(15.5)
        high = thresh.decide(22.0)
        assert low.should_irrigate is True
        assert low.recommended_mm == 15.0
        assert high.should_irrigate is False
        assert high.recommended_mm == 0.0


def test_run_baseline_comparison_exports_files():
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_p = os.path.join(tmpdir, "baselines.csv")
        json_p = os.path.join(tmpdir, "baselines.json")
        rows = run_baseline_comparison(days=10, save_csv_path=csv_p, save_json_path=json_p)
        assert len(rows) == 8  # 4 scenarios x 2 baselines
        assert os.path.isfile(csv_p)
        assert os.path.isfile(json_p)

"""
Release 4 Regression Tests: Comprehensive Experimental Evaluation & Scientific Consistency.

Verifies:
- ET0 held-out 80/20 evaluation (zero train/test leakage, missing-value confidence penalty, invalid input guard)
- Irrigation decision pipeline across 12 controlled scenarios & mass-balance invariants
- Multi-agent 10-node LangGraph execution, zone state separation, and hydraulic deconfliction
- OAT sensitivity sweeps & safe component ablations
- Release 4 artifact generation without mutating accepted PPO or Release 3 artifacts
"""

from __future__ import annotations

import os
import tempfile

import pytest

from app.core.config import _reset_settings
from app.database.engine import SessionLocal
from app.ml.release4_evaluator import (
    evaluate_et0_prediction,
    evaluate_irrigation_decisions,
    evaluate_multi_agent_and_ablations,
    evaluate_sensitivity_oat,
    run_release4_evaluation,
)
from app.service.soil_physics import get_irrigation_efficiency, step_soil_water_balance


os.environ["DATABASE_URL"] = (
    "postgresql+psycopg://postgres:FarmAgent2024!@localhost:5432/autonomous_farming"
)
os.environ["DEBUG"] = "false"


@pytest.fixture(scope="module")
def db():
    _reset_settings()
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


class TestRelease4ET0Evaluation:
    def test_et0_heldout_zero_leakage_and_missing_value_behavior(self):
        res = evaluate_et0_prediction(n_samples=1500, test_fraction=0.2, seed=42)
        assert res["train_test_overlap_count"] == 0
        assert res["invalid_input_raises_et0_error"] is True
        assert res["missing_value_check"]["confidence_penalized"] is True

        v1 = res["schemas"]["v1_9features"]
        v2 = res["schemas"]["v2_11features"]
        assert v1["n_train"] == 1200 and v1["n_test"] == 300
        assert v2["n_train"] == 1200 and v2["n_test"] == 300
        assert v1["r2"] > 0.97
        assert v2["r2"] > 0.97


class TestRelease4IrrigationDecisionsAndSensitivity:
    def test_twelve_controlled_scenarios_and_mass_balance_invariants(self):
        res = evaluate_irrigation_decisions()
        rows = {r["scenario_id"]: r for r in res["scenarios"]}
        assert len(rows) == 12

        assert rows["DEC-03_Rainy"]["decision"] == "POSTPONED"
        assert rows["DEC-03_Rainy"]["gross_irrigation_mm"] == 0.0
        assert rows["DEC-06_NearFC"]["decision"] == "POSTPONED"
        assert rows["DEC-07_NearWP"]["decision"] == "REQUIRED"
        assert rows["DEC-07_NearWP"]["stress_index"] == 1.0

        # Same NIR under drip/sprinkler/flood produces strictly ordered gross depths
        assert (
            rows["DEC-12_Flood"]["gross_irrigation_mm"]
            > rows["DEC-11_Sprinkler"]["gross_irrigation_mm"]
            > rows["DEC-02_Dry"]["gross_irrigation_mm"]
        )

        for r in res["scenarios"]:
            assert 0.0 <= r["actual_etc_mm"] <= r["etc_mm"] + 1e-6
            assert r["unmet_etc_mm"] >= 0.0
            assert r["deep_percolation_mm"] >= 0.0

    def test_sensitivity_sweeps_and_efficiency_single_application(self):
        res = evaluate_sensitivity_oat()
        sweeps = res["sweeps"]
        assert len(sweeps) == 10

        # Rainfall suppression threshold
        rain_map = {r["value"]: r["decision"] for r in sweeps["rain_mm"]}
        assert rain_map[0.0] == "REQUIRED"
        assert rain_map[15.0] == "POSTPONED"

        # Verify irrigation efficiency applied exactly once in water balance
        wb = step_soil_water_balance(
            initial_moisture_pct=17.5,
            field_capacity_pct=30.0,
            wilting_point_pct=12.0,
            root_depth_m=0.6,
            gross_irrigation_mm=43.75,
            irrigation_method="sprinkler",
            etc_mm=6.05,
        )
        assert wb.irrigation_efficiency == get_irrigation_efficiency("sprinkler")
        assert wb.net_irrigation_mm == pytest.approx(43.75 * 0.80, abs=1e-6)


class TestRelease4MultiAgentAndAblations:
    def test_multi_agent_coordination_and_component_ablations(self, db):
        res = evaluate_multi_agent_and_ablations(db)
        ma = res["multi_agent_workflow"]
        assert ma["agent_count"] == 10
        assert ma["errors_count"] == 0
        assert ma["rationing_reduced_volume"] is True
        assert len(ma["zone_plans"]) >= 2

        coord = res["ablations"]["coordinator_vs_uncoordinated"]
        assert coord["coordinated_max_concurrent_flow_l_h"] < coord["uncoordinated_concurrent_flow_l_h"]
        assert coord["conflicts_resolved"] >= 1

        for item in res["ablations"]["et0_ml_vs_fao56_pm"]:
            assert item["abs_diff_mm"] < 1.0

    def test_release4_artifact_export_to_temp_dir(self, db):
        with tempfile.TemporaryDirectory() as tmpdir:
            payload = run_release4_evaluation(db, output_dir=tmpdir)
            assert os.path.isfile(os.path.join(tmpdir, "release4_experimental_evaluation.json"))
            assert os.path.isfile(os.path.join(tmpdir, "release4_experimental_evaluation.csv"))
            assert os.path.isfile(os.path.join(tmpdir, "release4_experimental_summary.md"))
            assert "et0_evaluation" in payload
            assert "multi_agent_and_ablations" in payload

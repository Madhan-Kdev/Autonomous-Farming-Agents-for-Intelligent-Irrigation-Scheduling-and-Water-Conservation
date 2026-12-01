"""
Release 4.1 Targeted Verification & Audit Tests.

Read-only tests over existing production modules verifying:
- Verification A: ET0 80/20 zero-leakage & exact metric reproduction
- Verification B: Water-budget enforcement trace (50k..370k L) & documented defect
- Verification C: 35 mm NIR cap order & dual-baseline sensitivity
- Verification D: Multi-zone isolation under Zone 1 perturbation & exact aggregation
- Verification E: Coordinator vs uncoordinated 3-outcome comparison
"""

from __future__ import annotations

import os
import tempfile

import pytest

from app.core.config import _reset_settings
from app.database.engine import SessionLocal
from app.ml.release4_1_evaluator import (
    run_release4_1_verification,
    verify_cap_and_dual_baseline_sensitivity,
    verify_et0_leakage,
    verify_multizone_isolation_and_coordinator,
    verify_water_budget_enforcement,
)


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


class TestRelease41Verification:
    def test_verification_a_et0_zero_leakage(self):
        res = verify_et0_leakage(n_samples=1500, test_fraction=0.2, seed=42)
        assert res["status"] == "VERIFIED"
        for key in ("v1_9features", "v2_11features"):
            s = res["schemas"][key]
            assert s["index_overlap"] == 0
            assert s["row_overlap"] == 0
            assert s["scaler_fitted_n_samples"] == s["n_train"]
            assert s["exact_match_with_et0_model"] is True

    def test_verification_b_water_budget_trace_documents_defect(self, db):
        res = verify_water_budget_enforcement(db)
        by_budget = {r["input_budget_liters"]: r for r in res["coordinator_trace"]}
        # Mixed CRITICAL (150k) + HIGH (120k) + MEDIUM (100k): HIGH stays unrationed when remaining==0
        assert by_budget[50000.0]["budget_violation_liters"] == pytest.approx(120000.0, abs=1.0)
        assert by_budget[100000.0]["budget_violation_liters"] == pytest.approx(120000.0, abs=1.0)
        assert by_budget[150000.0]["budget_violation_liters"] == pytest.approx(120000.0, abs=1.0)
        assert by_budget[200000.0]["violates_budget"] is False
        assert by_budget[370000.0]["violates_budget"] is False
        assert res["langgraph_trace"]["violates_budget"] is False

    def test_verification_c_cap_and_dual_baseline_sensitivity(self):
        res = verify_cap_and_dual_baseline_sensitivity()
        non_sat = res["baselines"]["non_saturated_baseline"]["base_point"]
        sat = res["baselines"]["saturated_baseline"]["base_point"]
        assert non_sat["uncapped_nir_mm"] < 35.0
        assert non_sat["capped_nir_mm"] < 35.0
        assert sat["uncapped_nir_mm"] > 35.0
        assert sat["capped_nir_mm"] == 35.0

    def test_verification_d_and_e_isolation_and_coordinator(self):
        res = verify_multizone_isolation_and_coordinator()
        d = res["verification_d_isolation"]
        assert d["z1_baseline_mm"] != d["z1_perturbed_mm"]
        assert d["z2_invariant"] is True
        assert d["z3_invariant"] is True
        assert d["aggregation_exact_match"] is True
        assert d["unique_zone_ids"] is True

        e = res["verification_e_coordinator_comparison"]
        assert e["temporal_coordination_and_flow"]["coordinated_max_concurrent_flow_l_h"] == 30000.0
        assert e["total_water_allocation"]["coordinated_allocated_liters"] == 350000.0
        assert e["demand_satisfaction"]["unmet_demand_liters"] == 190000.0

    def test_release4_1_artifacts_export_to_temp_dir(self, db):
        with tempfile.TemporaryDirectory() as tmpdir:
            payload = run_release4_1_verification(db, output_dir=tmpdir)
            assert os.path.isfile(os.path.join(tmpdir, "release4_1_verification.json"))
            assert os.path.isfile(os.path.join(tmpdir, "release4_1_verification.csv"))
            assert os.path.isfile(os.path.join(tmpdir, "release4_1_verification_summary.md"))
            assert "verification_a_et0_leakage" in payload

"""
Release 2 Regression Tests: Scientific Foundation & Physics Validation.

Covers:
- Task A: FAO-56 Penman-Monteith ET0 consistency, negative Rn handling, pressure=0 vs None, invalid inputs
- Task B: Ks and Stress Index (1 - Ks) boundary alignment across soil_physics and rl_environment
- Task C: Soil-water mass balance conservation, irrigation efficiency, deep percolation, simulator FAO-56 ET0
- Task D: Effective rainfall consistency (zero, small, moderate, storage-exceeding)
- Task E: Hydrological ETc-to-Irrigation ratio (IWUE) and zero-water handling
- Task F: ET0 ML feature schema versioning and compatibility checks
"""

from __future__ import annotations

import math
import os
from datetime import date

import pytest

os.environ["DATABASE_URL"] = (
    "postgresql+psycopg://postgres:FarmAgent2024!@localhost:5432/autonomous_farming"
)
os.environ["DEBUG"] = "false"

from app.core.exceptions import ET0CalculationError
from app.ml.et0_model import (
    FEATURE_SCHEMA_VERSION_V1,
    FEATURE_SCHEMA_VERSION_V2,
    ET0MLModel,
)
from app.ml.evaluator import EVALUATION_SCENARIOS, ScenarioEvaluator
from app.service.et0_calculator import ET0Inputs, FAO56PenmanMonteith
from app.service.rl_environment import IrrigationGymEnv
from app.service.soil_physics import (
    compute_effective_rainfall_mm,
    compute_soil_water_status,
    get_irrigation_efficiency,
    step_soil_water_balance,
)
from app.service.water_optimization_engine import compute_irrigation_demand_ratio


# ================================================================== #
# Task A: FAO-56 ET0 Validation & Consistency
# ================================================================== #


class TestFAO56ET0Consistency:
    def test_compute_and_compute_derivation_match_including_negative_rn(self):
        calc = FAO56PenmanMonteith()
        # High-latitude winter conditions where Rn can be negative
        inp = ET0Inputs(
            temp_max_c=4.0,
            temp_min_c=-2.0,
            humidity_max_pct=85.0,
            humidity_min_pct=65.0,
            wind_speed_m_s=2.0,
            solar_radiation_mj_m2=1.5,
            latitude_rad=math.radians(50.0),
            altitude_m=100.0,
            day_of_year=355,
        )
        et0_scalar = calc.compute(inp)
        deriv = calc.compute_derivation(inp)
        assert deriv["et0_mm"] == pytest.approx(et0_scalar, abs=1e-3)
        assert et0_scalar >= 0.0

    def test_explicit_zero_pressure_raises_distinct_from_none(self):
        calc = FAO56PenmanMonteith()
        base = dict(
            temp_max_c=30.0,
            temp_min_c=18.0,
            humidity_max_pct=80.0,
            humidity_min_pct=40.0,
            wind_speed_m_s=2.0,
            solar_radiation_mj_m2=20.0,
            latitude_rad=math.radians(20.0),
            altitude_m=200.0,
            day_of_year=180,
        )
        # None estimates pressure from altitude
        assert calc.compute(ET0Inputs(**base, pressure_kpa=None)) > 0.0
        # Explicit 0.0 kPa is physically invalid and must raise
        with pytest.raises(ET0CalculationError):
            calc.compute(ET0Inputs(**base, pressure_kpa=0.0))

    @pytest.mark.parametrize(
        "overrides",
        [
            {"temp_max_c": 15.0, "temp_min_c": 20.0},
            {"wind_speed_m_s": -1.0},
            {"solar_radiation_mj_m2": -0.5},
            {"day_of_year": 0},
            {"day_of_year": 367},
            {"humidity_max_pct": 105.0},
        ],
    )
    def test_physically_invalid_inputs_raise(self, overrides):
        calc = FAO56PenmanMonteith()
        params = dict(
            temp_max_c=30.0,
            temp_min_c=18.0,
            humidity_max_pct=80.0,
            humidity_min_pct=40.0,
            wind_speed_m_s=2.0,
            solar_radiation_mj_m2=20.0,
            latitude_rad=math.radians(20.0),
            altitude_m=200.0,
            day_of_year=180,
        )
        params.update(overrides)
        with pytest.raises(ET0CalculationError):
            calc.compute(ET0Inputs(**params))

    def test_fao56_reference_example_order_and_bounds(self):
        # Allen et al. (1998) FAO-56 Ch. 4 style warm tropical day
        calc = FAO56PenmanMonteith()
        inp = ET0Inputs(
            temp_max_c=34.8,
            temp_min_c=25.6,
            humidity_max_pct=78.0,
            humidity_min_pct=44.0,
            wind_speed_m_s=2.0,
            solar_radiation_mj_m2=22.6,
            latitude_rad=math.radians(15.0),
            altitude_m=20.0,
            day_of_year=135,
        )
        et0 = calc.compute(inp)
        assert 5.0 <= et0 <= 7.0


# ================================================================== #
# Task B: Soil-Water Stress Terminology & Boundaries
# ================================================================== #


class TestSoilStressTerminologyBoundaries:
    def test_field_capacity_raw_midpoint_and_wilting_boundaries(self):
        fc, wp, zr, p = 30.0, 12.0, 0.5, 0.5
        # TAW = 10*(30-12)*0.5 = 90 mm; RAW = 45 mm -> RAW moisture = 21.0%

        # 1. Field Capacity: Ks = 1.0, Stress Index = 0.0
        s_fc = compute_soil_water_status(30.0, fc, wp, root_depth_m=zr, depletion_fraction_p=p)
        assert s_fc.ks == 1.0
        assert s_fc.soil_stress_index == 0.0

        # 2. RAW Threshold (21.0%): Ks = 1.0, Stress Index = 0.0
        s_raw = compute_soil_water_status(21.0, fc, wp, root_depth_m=zr, depletion_fraction_p=p)
        assert s_raw.ks == 1.0
        assert s_raw.soil_stress_index == 0.0

        # 3. Midpoint between RAW (21%) and WP (12%) = 16.5%: Ks = 0.5, Stress Index = 0.5
        s_mid = compute_soil_water_status(16.5, fc, wp, root_depth_m=zr, depletion_fraction_p=p)
        assert s_mid.ks == pytest.approx(0.5, abs=1e-3)
        assert s_mid.soil_stress_index == pytest.approx(0.5, abs=1e-3)

        # 4. Permanent Wilting Point (12.0%): Ks = 0.0, Stress Index = 1.0
        s_wp = compute_soil_water_status(12.0, fc, wp, root_depth_m=zr, depletion_fraction_p=p)
        assert s_wp.ks == 0.0
        assert s_wp.soil_stress_index == 1.0

        # 5. RL environment stress_index == soil_stress_index (1 - Ks)
        env = IrrigationGymEnv()
        assert env._compute_stress_index(30.0, fc, wp) == pytest.approx(0.0, abs=1e-6)
        assert env._compute_stress_index(21.0, fc, wp) == pytest.approx(0.0, abs=1e-6)
        assert env._compute_stress_index(16.5, fc, wp) == pytest.approx(0.5, abs=1e-6)
        assert env._compute_stress_index(12.0, fc, wp) == pytest.approx(1.0, abs=1e-6)


# ================================================================== #
# Task C & D: Digital Twin Water Balance & Effective Rainfall
# ================================================================== #


class TestWaterBalanceAndEffectiveRainfall:
    @pytest.mark.parametrize(
        ("rain_mm", "expected_eff"),
        [
            (0.0, 0.0),
            (4.5, 0.0),
            (5.0, 0.0),
            (15.0, 8.0),
            (30.0, 20.0),
        ],
    )
    def test_effective_rainfall_regimes(self, rain_mm, expected_eff):
        assert compute_effective_rainfall_mm(rain_mm) == pytest.approx(expected_eff, abs=1e-4)

    def test_water_mass_balance_conservation_and_deep_percolation(self):
        wb = step_soil_water_balance(
            initial_moisture_pct=26.0,
            field_capacity_pct=30.0,
            wilting_point_pct=12.0,
            root_depth_m=0.5,
            observed_rainfall_mm=35.0,  # eff_rain = 24.0 mm
            gross_irrigation_mm=20.0,   # drip net = 18.0 mm
            irrigation_method="drip",
            etc_mm=5.0,
        )
        # Conservation: S_final == S_init + P_eff + I_net - ETc - DP
        lhs = wb.final_storage_mm
        rhs = (
            wb.initial_storage_mm
            + wb.effective_rainfall_mm
            + wb.net_irrigation_mm
            - wb.etc_mm
            - wb.deep_percolation_mm
        )
        assert lhs == pytest.approx(rhs, abs=1e-6)
        assert wb.deep_percolation_mm > 0.0
        assert wb.final_moisture_pct <= 30.0

    def test_irrigation_efficiency_ordering(self):
        assert get_irrigation_efficiency("drip") == 0.90
        assert get_irrigation_efficiency("sprinkler") == 0.80
        assert get_irrigation_efficiency("flood") == 0.65
        assert get_irrigation_efficiency("drip") > get_irrigation_efficiency("sprinkler") > get_irrigation_efficiency("flood")

    def test_simulator_advance_day_uses_fao56_pm(self):
        from app.core.config import _reset_settings
        _reset_settings()
        from app.database.engine import SessionLocal
        from app.models.weather import WeatherRecord
        from app.models.zone import SoilProfile
        from app.repositories.repositories import FarmRepository
        from app.service.simulator import VirtualFarmSimulator

        db = SessionLocal()
        try:
            farm = FarmRepository(db).get_by_name("Autonomous Demo Farm")
            sim = VirtualFarmSimulator(db, seed=42)
            res = sim.advance_day(farm_id=farm.id, target_date=date(2026, 12, 20), force_rain_mm=25.0)
            assert res.et0_method == "FAO56_PM"
            assert res.simulated_et0_mm > 0.0
            assert isinstance(res.zone_deep_percolation_mm, dict)
        finally:
            db.query(SoilProfile).filter(SoilProfile.notes.like("%2026-12-20%")).delete(synchronize_session=False)
            db.query(WeatherRecord).filter(WeatherRecord.observation_date == date(2026, 12, 20)).delete(synchronize_session=False)
            db.commit()
            db.close()


# ================================================================== #
# Task E: Water-Use Efficiency Metrics & Zero-Water Handling
# ================================================================== #


class TestWaterUseEfficiencyMetrics:
    def test_zero_irrigation_returns_zero_without_spike(self):
        assert compute_irrigation_demand_ratio(total_etc_mm=100.0, total_water_applied_mm=0.0) == 0.0
        assert compute_irrigation_demand_ratio(total_etc_mm=100.0, total_water_applied_mm=0.0005) == 0.0

    def test_nonzero_irrigation_ratio(self):
        assert compute_irrigation_demand_ratio(total_etc_mm=150.0, total_water_applied_mm=100.0) == 1.5

    def test_evaluator_rainy_and_drought_iwue_consistency(self):
        evaluator = ScenarioEvaluator(days=10, n_seeds=2, base_seed=100)
        rows = evaluator.run_all()
        rainy_ppo = next(r for r in rows if r.scenario == "Rainy" and r.strategy == "Proposed_PPO")
        if rainy_ppo.total_water_applied_mm == 0.0:
            assert rainy_ppo.iwue_score == 0.0
        drought_ppo = next(r for r in rows if r.scenario == "Drought" and r.strategy == "Proposed_PPO")
        assert drought_ppo.iwue_score > 0.0


# ================================================================== #
# Task F: ET0 ML Feature Schema Compatibility
# ================================================================== #


class TestET0FeatureSchemaCompatibility:
    def test_v1_and_v2_schemas_train_and_validate(self):
        m_v1 = ET0MLModel(use_geo_features=False)
        assert m_v1.feature_schema_version == FEATURE_SCHEMA_VERSION_V1
        assert len(m_v1.feature_names) == 9
        r_v1 = m_v1.train_and_evaluate(n_samples=600, test_fraction=0.2, random_seed=42)
        assert r_v1["r2"] > 0.95

        m_v2 = ET0MLModel(use_geo_features=True)
        assert m_v2.feature_schema_version == FEATURE_SCHEMA_VERSION_V2
        assert len(m_v2.feature_names) == 11
        r_v2 = m_v2.train_and_evaluate(n_samples=600, test_fraction=0.2, random_seed=42)
        assert r_v2["r2"] > 0.95

        pred, conf = m_v2.predict(
            {
                "temperature_max_c": 32.0,
                "temperature_min_c": 20.0,
                "humidity_mean_pct": 50.0,
                "wind_speed_m_s": 2.5,
                "solar_radiation_mj_m2": 21.0,
            },
            day_of_year=180,
            latitude_deg=18.5,
            altitude_m=200.0,
        )
        assert pred > 0.0
        assert 0.0 < conf <= 1.0


# ================================================================== #
# Release 2.1 Targeted Scientific Corrections
# ================================================================== #


class TestRelease21TargetedCorrections:
    @pytest.mark.parametrize(
        ("regime", "kwargs"),
        [
            (
                "normal",
                dict(
                    initial_moisture_pct=22.0,
                    field_capacity_pct=30.0,
                    wilting_point_pct=12.0,
                    root_depth_m=0.5,
                    observed_rainfall_mm=0.0,
                    gross_irrigation_mm=15.0,
                    irrigation_method="drip",
                    etc_mm=5.0,
                ),
            ),
            (
                "dry_floor",
                dict(
                    initial_moisture_pct=7.5,
                    field_capacity_pct=30.0,
                    wilting_point_pct=12.0,
                    root_depth_m=0.5,
                    observed_rainfall_mm=0.0,
                    gross_irrigation_mm=0.0,
                    irrigation_method="drip",
                    etc_mm=10.0,
                ),
            ),
            (
                "saturated_init",
                dict(
                    initial_moisture_pct=32.0,
                    field_capacity_pct=30.0,
                    wilting_point_pct=12.0,
                    root_depth_m=0.5,
                    observed_rainfall_mm=0.0,
                    gross_irrigation_mm=0.0,
                    irrigation_method="drip",
                    etc_mm=4.0,
                ),
            ),
            (
                "heavy_rainfall",
                dict(
                    initial_moisture_pct=26.0,
                    field_capacity_pct=30.0,
                    wilting_point_pct=12.0,
                    root_depth_m=0.5,
                    observed_rainfall_mm=60.0,
                    gross_irrigation_mm=0.0,
                    irrigation_method="drip",
                    etc_mm=5.0,
                ),
            ),
            (
                "high_irrigation",
                dict(
                    initial_moisture_pct=26.0,
                    field_capacity_pct=30.0,
                    wilting_point_pct=12.0,
                    root_depth_m=0.5,
                    observed_rainfall_mm=0.0,
                    gross_irrigation_mm=80.0,
                    irrigation_method="flood",
                    etc_mm=5.0,
                ),
            ),
        ],
    )
    def test_mass_balance_reconciles_across_all_five_regimes(self, regime, kwargs):
        wb = step_soil_water_balance(**kwargs)
        reconciled = (
            wb.initial_storage_mm
            + wb.effective_rainfall_mm
            + wb.net_irrigation_mm
            - wb.actual_etc_mm
            - wb.deep_percolation_mm
        )
        assert wb.final_storage_mm == pytest.approx(reconciled, abs=1e-6)
        assert wb.final_storage_mm >= 0.0
        assert 0.0 <= wb.actual_etc_mm <= wb.etc_mm + 1e-9
        assert wb.unmet_etc_mm >= 0.0
        assert wb.actual_etc_mm + wb.unmet_etc_mm == pytest.approx(wb.etc_mm, abs=1e-6)
        if regime == "dry_floor":
            assert wb.final_moisture_pct == pytest.approx(12.0 * 0.6, abs=1e-6)
            assert wb.actual_etc_mm == pytest.approx(1.5, abs=1e-6)
            assert wb.unmet_etc_mm == pytest.approx(8.5, abs=1e-6)

    def test_et0_pipeline_feature_count_mismatch_raises(self):
        m_v1 = ET0MLModel(use_geo_features=False)
        m_v1.train_and_evaluate(n_samples=200, test_fraction=0.2, random_seed=42)

        m_v2 = ET0MLModel(use_geo_features=True)
        m_v2.pipeline = m_v1.pipeline
        m_v2._is_trained = True

        with pytest.raises(ValueError, match="n_features_in_=9"):
            m_v2.predict(
                {
                    "temperature_max_c": 30.0,
                    "temperature_min_c": 18.0,
                    "humidity_mean_pct": 55.0,
                    "wind_speed_m_s": 2.0,
                    "solar_radiation_mj_m2": 20.0,
                },
                day_of_year=180,
                latitude_deg=18.5,
                altitude_m=200.0,
            )

    def test_demand_ratio_terminology_and_negative_inputs(self):
        from app.api.v1.endpoints.analytics import ConservationSummary

        desc = ConservationSummary.model_fields["iwue"].description or ""
        assert "ETc-to-Applied-Water Demand Ratio" in desc
        assert "not yield-based irrigation water productivity" in desc
        assert compute_irrigation_demand_ratio(-5.0, 10.0) == 0.0
        assert compute_irrigation_demand_ratio(50.0, -10.0) == 0.0

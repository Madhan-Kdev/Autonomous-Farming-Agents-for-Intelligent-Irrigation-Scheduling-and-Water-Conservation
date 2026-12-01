"""
Soil Physics & FAO-56 Soil Moisture Equations.

Implements standard soil water balance calculations according to FAO-56:
- Total Available Water (TAW, mm)
- Readily Available Water (RAW, mm)
- Available Water Percentage (AW%)
- Soil Water Depletion (Dr, mm)
- Soil Water Stress Coefficient (Ks) and Stress Index (1 - Ks)

Reference:
    Allen, R.G., Pereira, L.S., Raes, D., Smith, M. (1998).
    Crop evapotranspiration — Guidelines for computing crop water
    requirements. FAO Irrigation and Drainage Paper 56, Chapter 8.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


# Standard soil texture hydraulic properties (FAO-56 Table 19 reference values)
SOIL_TEXTURE_DEFAULTS = {
    "Sand": {"fc": 10.0, "wp": 4.0},
    "Loamy Sand": {"fc": 15.0, "wp": 6.0},
    "Sandy Loam": {"fc": 22.0, "wp": 10.0},
    "Loam": {"fc": 27.0, "wp": 12.0},
    "Silt Loam": {"fc": 33.0, "wp": 13.0},
    "Silt": {"fc": 31.0, "wp": 9.0},
    "Sandy Clay Loam": {"fc": 28.0, "wp": 15.0},
    "Clay Loam": {"fc": 32.0, "wp": 18.0},
    "Silty Clay Loam": {"fc": 37.0, "wp": 21.0},
    "Sandy Clay": {"fc": 29.0, "wp": 19.0},
    "Silty Clay": {"fc": 41.0, "wp": 25.0},
    "Clay": {"fc": 40.0, "wp": 27.0},
}


@dataclass
class SoilWaterStatus:
    """Calculated soil moisture balance status."""

    volumetric_moisture_pct: float
    field_capacity_pct: float
    wilting_point_pct: float
    root_depth_m: float
    depletion_fraction_p: float
    taw_mm: float
    raw_mm: float
    depletion_mm: float
    available_water_pct: float
    ks: float
    soil_stress_index: float
    is_over_wet: bool
    is_over_dry: bool
    condition_label: str


def compute_soil_water_status(
    moisture_pct: float,
    field_capacity_pct: float,
    wilting_point_pct: float,
    root_depth_m: float = 0.3,
    depletion_fraction_p: float = 0.5,
) -> SoilWaterStatus:
    """
    Compute soil water balance parameters and FAO-56 stress index.

    Parameters
    ----------
    moisture_pct : float
        Current volumetric soil moisture (theta, %).
    field_capacity_pct : float
        Field capacity volumetric moisture (theta_FC, %).
    wilting_point_pct : float
        Permanent wilting point volumetric moisture (theta_WP, %).
    root_depth_m : float
        Effective root depth (Zr) in meters.
    depletion_fraction_p : float
        Fraction of TAW that can be depleted before moisture stress occurs (FAO-56 Table 22).

    Returns
    -------
    SoilWaterStatus
        Structured results including TAW, RAW, depletion, stress index, and status flags.
    """
    fc = max(0.1, field_capacity_pct)
    wp = max(0.0, min(wilting_point_pct, fc - 0.1))
    theta = max(0.0, moisture_pct)
    zr = max(0.05, root_depth_m)
    p = max(0.1, min(0.8, depletion_fraction_p))

    # 1. Total Available Water (TAW, mm) in root zone: TAW = 1000 * (theta_FC - theta_WP) * Zr
    # Since fc and wp are percentages (0-100), 1000 * (fc - wp)/100 * Zr = 10 * (fc - wp) * Zr
    taw_mm = max(0.0, 10.0 * (fc - wp) * zr)

    # 2. Readily Available Water (RAW, mm): RAW = p * TAW
    raw_mm = p * taw_mm

    # 3. Available Water Percentage (AW%): (theta - wp) / (fc - wp) * 100
    denom = fc - wp
    aw_pct = ((theta - wp) / denom * 100.0) if denom > 0 else 0.0

    # 4. Root zone depletion (Dr, mm): Dr = 1000 * (theta_FC - theta) * Zr
    depletion_mm = max(0.0, 10.0 * (fc - theta) * zr)

    # 5. Over-wet / Over-dry conditions
    # Over-wet: moisture exceeds field capacity by more than 1.0%
    is_over_wet = theta > (fc + 1.0)
    # Over-dry: moisture is at or below permanent wilting point
    is_over_dry = theta <= wp

    # 6. FAO-56 Water stress coefficient Ks (Eq. 84) and Soil Stress Index:
    # If Dr <= RAW (no stress): Ks = 1.0, Stress Index = 0.0
    # If Dr > RAW: Ks = (TAW - Dr) / ((1 - p) * TAW)
    # If Dr >= TAW (theta <= wp): Ks = 0.0, Stress Index = 1.0
    if taw_mm <= 0.0:
        ks = 1.0
        stress_index = 0.0
    elif depletion_mm <= raw_mm:
        ks = 1.0
        stress_index = 0.0
    elif depletion_mm >= taw_mm:
        ks = 0.0
        stress_index = 1.0
    else:
        ks = (taw_mm - depletion_mm) / ((1.0 - p) * taw_mm)
        ks = max(0.0, min(1.0, ks))
        stress_index = 1.0 - ks

    # 7. Condition Label
    if is_over_wet:
        condition_label = "SATURATED / OVER-WET"
    elif is_over_dry:
        condition_label = "SEVERE WILTING / DESICCATED"
    elif stress_index > 0.5:
        condition_label = "HIGH MOISTURE STRESS"
    elif stress_index > 0.0:
        condition_label = "MODERATE MOISTURE STRESS"
    elif theta >= fc - 2.0:
        condition_label = "OPTIMAL / NEAR FIELD CAPACITY"
    else:
        condition_label = "ADEQUATE MOISTURE"

    return SoilWaterStatus(
        volumetric_moisture_pct=round(theta, 2),
        field_capacity_pct=round(fc, 2),
        wilting_point_pct=round(wp, 2),
        root_depth_m=round(zr, 3),
        depletion_fraction_p=round(p, 2),
        taw_mm=round(taw_mm, 2),
        raw_mm=round(raw_mm, 2),
        depletion_mm=round(depletion_mm, 2),
        available_water_pct=round(aw_pct, 2),
        ks=round(ks, 3),
        soil_stress_index=round(stress_index, 3),
        is_over_wet=is_over_wet,
        is_over_dry=is_over_dry,
        condition_label=condition_label,
    )


# Standard irrigation application efficiencies (FAO-56 / ASABE)
IRRIGATION_EFFICIENCIES: dict[str, float] = {
    "drip": 0.90,
    "sprinkler": 0.80,
    "flood": 0.65,
    "surface": 0.65,
}


def get_irrigation_efficiency(method: str | None) -> float:
    """Return application efficiency eta in (0, 1] for an irrigation method."""
    if not method:
        return 0.85
    return IRRIGATION_EFFICIENCIES.get(method.lower(), 0.85)


def compute_effective_rainfall_mm(rainfall_mm: float) -> float:
    """
    Compute effective rainfall entering the root zone (mm/day).

    Convention (documented FAO-56-aligned thresholded infiltration):
    - Rain <= 5.0 mm/day is lost to canopy interception and surface evaporation (0.0 mm effective).
    - Rain > 5.0 mm/day contributes 80% of the excess above 5.0 mm to root-zone storage.
    """
    if rainfall_mm <= 5.0:
        return 0.0
    return round((rainfall_mm - 5.0) * 0.80, 4)


@dataclass
class SoilWaterBalanceStep:
    """Physically consistent single-step root-zone water mass balance."""

    initial_moisture_pct: float
    final_moisture_pct: float
    initial_storage_mm: float
    final_storage_mm: float
    observed_rainfall_mm: float
    effective_rainfall_mm: float
    gross_irrigation_mm: float
    irrigation_efficiency: float
    net_irrigation_mm: float
    etc_mm: float
    deep_percolation_mm: float
    root_depth_m: float
    actual_etc_mm: float = 0.0
    unmet_etc_mm: float = 0.0


def step_soil_water_balance(
    initial_moisture_pct: float,
    field_capacity_pct: float,
    wilting_point_pct: float,
    root_depth_m: float,
    observed_rainfall_mm: float = 0.0,
    gross_irrigation_mm: float = 0.0,
    irrigation_method: str | None = "drip",
    etc_mm: float = 0.0,
    min_moisture_floor_factor: float = 0.6,
) -> SoilWaterBalanceStep:
    """
    Advance root-zone soil moisture by one step with strict mass conservation:
        S_final = S_initial + P_eff + I_net - actual_ETc - DP
    where any storage above Field Capacity drains as Deep Percolation (DP),
    and extraction is bounded below by `min_moisture_floor_factor * theta_WP`.
    """
    fc = max(0.1, float(field_capacity_pct))
    wp = max(0.0, min(float(wilting_point_pct), fc - 0.1))
    zr = max(0.05, float(root_depth_m))
    theta_init = max(0.0, float(initial_moisture_pct))
    init_storage_mm = 10.0 * theta_init * zr

    eff_rain = compute_effective_rainfall_mm(max(0.0, float(observed_rainfall_mm)))
    eta = get_irrigation_efficiency(irrigation_method)
    gross_irrig = max(0.0, float(gross_irrigation_mm))
    net_irrig = gross_irrig * eta
    etc = max(0.0, float(etc_mm))

    # Inflow & drainage before/with ETc
    theta_after_inflow = theta_init + (eff_rain + net_irrig) / (10.0 * zr)
    if theta_after_inflow > fc:
        deep_percolation_mm = (theta_after_inflow - fc) * 10.0 * zr
        theta_drained = fc
    else:
        deep_percolation_mm = 0.0
        theta_drained = theta_after_inflow

    storage_before_etc_mm = 10.0 * theta_drained * zr
    theta_final = max(wp * min_moisture_floor_factor, theta_drained - etc / (10.0 * zr))
    final_storage_mm = 10.0 * theta_final * zr
    actual_etc_mm = min(etc, max(0.0, storage_before_etc_mm - final_storage_mm))
    unmet_etc_mm = max(0.0, etc - actual_etc_mm)

    return SoilWaterBalanceStep(
        initial_moisture_pct=theta_init,
        final_moisture_pct=theta_final,
        initial_storage_mm=init_storage_mm,
        final_storage_mm=final_storage_mm,
        observed_rainfall_mm=max(0.0, float(observed_rainfall_mm)),
        effective_rainfall_mm=eff_rain,
        gross_irrigation_mm=gross_irrig,
        irrigation_efficiency=eta,
        net_irrigation_mm=net_irrig,
        etc_mm=etc,
        deep_percolation_mm=deep_percolation_mm,
        root_depth_m=zr,
        actual_etc_mm=actual_etc_mm,
        unmet_etc_mm=unmet_etc_mm,
    )


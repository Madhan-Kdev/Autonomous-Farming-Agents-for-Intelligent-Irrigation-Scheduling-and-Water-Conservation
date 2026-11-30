"""
Farms, Fields, and Zones API Endpoints.
"""

from __future__ import annotations

import logging
from typing import Sequence

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.repositories.repositories import (
    FarmRepository,
    FieldRepository,
    SoilProfileRepository,
    ZoneRepository,
)
from app.schemas.agent_state import AgentState, RequestContext, ZoneIrrigationPlan
from app.schemas.common import APIResponse
from app.service.schedule_coordinator import FarmScheduleCoordinator, FarmScheduleSummary
from app.service.soil_physics import compute_soil_water_status
from app.agents.irrigation.zone_irrigation_agent import ZoneIrrigationAgent

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/farms", tags=["Farms & Fields"])


# ------------------------------------------------------------------ #
# Schemas
# ------------------------------------------------------------------ #

class ZoneOut(BaseModel):
    id: int
    field_id: int
    zone_number: int
    name: str
    area_ha: float
    crop_name: str | None
    irrigation_method: str | None
    is_active: bool
    min_irrigation_mm: float | None
    max_irrigation_mm: float | None
    soil_type: str | None = None
    latest_soil_moisture_pct: float | None = None
    field_capacity_pct: float | None = None
    wilting_point_pct: float | None = None
    stress_index: float | None = None

    class Config:
        from_attributes = True


class ZoneUpdateRequest(BaseModel):
    """Payload for editing a virtual farm zone's crop, soil type, or method."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    crop_name: str | None = Field(default=None, min_length=1, max_length=100)
    irrigation_method: str | None = Field(
        default=None,
        pattern="^(drip|sprinkler|flood|furrow|surface)$",
    )
    soil_type: str | None = Field(default=None, min_length=1, max_length=100)


# FAO-56 Table 19 reference soil texture hydraulic constants
SOIL_TYPE_PRESETS: dict[str, dict[str, float]] = {
    "Sandy": {"field_capacity_pct": 20.0, "wilting_point_pct": 8.0, "sand_pct": 85.0, "silt_pct": 10.0, "clay_pct": 5.0},
    "Sandy Loam": {"field_capacity_pct": 30.0, "wilting_point_pct": 12.0, "sand_pct": 65.0, "silt_pct": 20.0, "clay_pct": 15.0},
    "Loam": {"field_capacity_pct": 32.0, "wilting_point_pct": 14.0, "sand_pct": 42.0, "silt_pct": 40.0, "clay_pct": 18.0},
    "Clay Loam": {"field_capacity_pct": 36.0, "wilting_point_pct": 18.0, "sand_pct": 28.0, "silt_pct": 38.0, "clay_pct": 34.0},
    "Clay": {"field_capacity_pct": 40.0, "wilting_point_pct": 22.0, "sand_pct": 18.0, "silt_pct": 30.0, "clay_pct": 52.0},
}


class FieldOut(BaseModel):
    id: int
    farm_id: int
    name: str
    area_ha: float
    soil_type: str | None
    zones: list[ZoneOut] = Field(default_factory=list)

    class Config:
        from_attributes = True


class FarmScheduleOut(BaseModel):
    farm_id: int
    farm_name: str
    total_farm_volume_liters: float
    total_farm_volume_mm_avg: float
    total_pumping_duration_minutes: float
    max_concurrent_flow_l_h: float
    pump_capacity_l_h: float
    conflicts_resolved: int
    rationing_applied: bool
    zones_requiring_irrigation: int
    scheduled_zones: list[ZoneIrrigationPlan]


class FarmOut(BaseModel):
    id: int
    name: str
    owner_name: str | None
    latitude: float
    longitude: float
    altitude_m: float | None
    total_area_ha: float | None
    fields: list[FieldOut] = Field(default_factory=list)

    class Config:
        from_attributes = True


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #

def _infer_soil_type(fc: float | None, fallback: str | None) -> str | None:
    if fc is not None:
        best_name = min(
            SOIL_TYPE_PRESETS.keys(),
            key=lambda name: abs(SOIL_TYPE_PRESETS[name]["field_capacity_pct"] - fc),
        )
        if abs(SOIL_TYPE_PRESETS[best_name]["field_capacity_pct"] - fc) <= 2.0:
            return best_name
    return fallback


def _build_zone_out(z, latest_soil, field_soil_type: str | None = None) -> ZoneOut:
    moisture = latest_soil.volumetric_moisture_pct if latest_soil else None
    fc = latest_soil.field_capacity_pct if latest_soil else None
    wp = latest_soil.wilting_point_pct if latest_soil else None
    stress = None
    if moisture is not None and fc is not None and wp is not None:
        root_m = (latest_soil.depth_cm / 100.0) if (latest_soil and latest_soil.depth_cm) else 0.40
        status = compute_soil_water_status(
            moisture_pct=moisture,
            field_capacity_pct=fc,
            wilting_point_pct=wp,
            root_depth_m=root_m,
        )
        stress = round(status.soil_stress_index, 4)

    return ZoneOut(
        id=z.id,
        field_id=z.field_id,
        zone_number=z.zone_number,
        name=z.name,
        area_ha=z.area_ha,
        crop_name=z.crop_name,
        irrigation_method=z.irrigation_method,
        is_active=z.is_active,
        min_irrigation_mm=z.min_irrigation_mm,
        max_irrigation_mm=z.max_irrigation_mm,
        soil_type=_infer_soil_type(fc, field_soil_type),
        latest_soil_moisture_pct=moisture,
        field_capacity_pct=fc,
        wilting_point_pct=wp,
        stress_index=stress,
    )


# ------------------------------------------------------------------ #
# Endpoints
# ------------------------------------------------------------------ #

@router.get("", response_model=APIResponse[list[FarmOut]])
def list_farms(db: Session = Depends(get_db)):
    """Retrieve all active farms with their fields and zones."""
    farms = FarmRepository(db).get_all_active()
    farm_list = []
    field_repo = FieldRepository(db)
    zone_repo = ZoneRepository(db)
    soil_repo = SoilProfileRepository(db)

    for farm in farms:
        f_fields = field_repo.get_by_farm(farm.id)
        field_list = []
        for field in f_fields:
            f_zones = zone_repo.get_by_field(field.id)
            z_outs = [
                _build_zone_out(z, soil_repo.get_latest_for_zone(z.id), field.soil_type)
                for z in f_zones
            ]
            field_list.append(
                FieldOut(
                    id=field.id,
                    farm_id=field.farm_id,
                    name=field.name,
                    area_ha=field.area_ha,
                    soil_type=field.soil_type,
                    zones=z_outs,
                )
            )
        farm_list.append(
            FarmOut(
                id=farm.id,
                name=farm.name,
                owner_name=farm.owner_name,
                latitude=farm.latitude,
                longitude=farm.longitude,
                altitude_m=farm.altitude_m,
                total_area_ha=farm.total_area_ha,
                fields=field_list,
            )
        )
    return APIResponse(success=True, data=farm_list, message="Farms retrieved successfully.")


@router.get("/soil-presets", response_model=APIResponse[dict[str, dict[str, float]]])
def list_soil_presets():
    """Return FAO-56 validated soil texture presets for zone configuration."""
    return APIResponse(
        success=True,
        data=SOIL_TYPE_PRESETS,
        message="Soil texture presets retrieved successfully.",
    )


@router.patch("/zones/{zone_id}", response_model=APIResponse[ZoneOut])
def update_zone(
    zone_id: int,
    req: ZoneUpdateRequest,
    db: Session = Depends(get_db),
):
    """
    Update a virtual farm zone's crop, irrigation method, name, or soil texture.
    Changing soil_type creates an updated SoilProfile snapshot with FAO-56 FC/WP.
    """
    zone_repo = ZoneRepository(db)
    soil_repo = SoilProfileRepository(db)
    field_repo = FieldRepository(db)

    zone = zone_repo.get_by_id(zone_id)
    if not zone:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Zone {zone_id} not found.",
        )

    if req.name is not None:
        zone.name = req.name
    if req.crop_name is not None:
        zone.crop_name = req.crop_name
    if req.irrigation_method is not None:
        zone.irrigation_method = req.irrigation_method

    latest_soil = soil_repo.get_latest_for_zone(zone.id)
    parent_field = field_repo.get_by_id(zone.field_id)

    if req.soil_type is not None:
        preset = SOIL_TYPE_PRESETS.get(req.soil_type)
        if not preset:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown soil_type '{req.soil_type}'. Valid: {list(SOIL_TYPE_PRESETS.keys())}",
            )
        prev_sm = latest_soil.volumetric_moisture_pct if latest_soil else 20.0
        clamped_sm = round(
            max(preset["wilting_point_pct"] * 0.9, min(prev_sm, preset["field_capacity_pct"])),
            2,
        )
        latest_soil = soil_repo.create(
            zone_id=zone.id,
            data_source="simulated",
            volumetric_moisture_pct=clamped_sm,
            field_capacity_pct=preset["field_capacity_pct"],
            wilting_point_pct=preset["wilting_point_pct"],
            sand_pct=preset["sand_pct"],
            silt_pct=preset["silt_pct"],
            clay_pct=preset["clay_pct"],
            depth_cm=latest_soil.depth_cm if latest_soil else 30.0,
            temperature_c=latest_soil.temperature_c if latest_soil else 26.0,
            notes=f"Simulated {req.soil_type} (updated from UI).",
        )

    db.commit()
    db.refresh(zone)

    return APIResponse(
        success=True,
        data=_build_zone_out(zone, latest_soil, parent_field.soil_type if parent_field else None),
        message=f"Zone '{zone.name}' updated successfully.",
    )


@router.get("/{farm_id}", response_model=APIResponse[FarmOut])
def get_farm(farm_id: int, db: Session = Depends(get_db)):
    """Retrieve details of a single farm."""
    farm = FarmRepository(db).get_by_id(farm_id)
    if not farm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Farm {farm_id} not found.")

    field_repo = FieldRepository(db)
    zone_repo = ZoneRepository(db)
    soil_repo = SoilProfileRepository(db)
    f_fields = field_repo.get_by_farm(farm.id)
    field_list = []
    for f in f_fields:
        f_zones = zone_repo.get_by_field(f.id)
        z_outs = [
            _build_zone_out(z, soil_repo.get_latest_for_zone(z.id), f.soil_type)
            for z in f_zones
        ]
        field_list.append(
            FieldOut(
                id=f.id,
                farm_id=f.farm_id,
                name=f.name,
                area_ha=f.area_ha,
                soil_type=f.soil_type,
                zones=z_outs,
            )
        )

    return APIResponse(
        success=True,
        data=FarmOut(
            id=farm.id,
            name=farm.name,
            owner_name=farm.owner_name,
            latitude=farm.latitude,
            longitude=farm.longitude,
            altitude_m=farm.altitude_m,
            total_area_ha=farm.total_area_ha,
            fields=field_list,
        ),
        message="Farm retrieved successfully.",
    )


@router.get("/{farm_id}/schedule", response_model=APIResponse[FarmScheduleOut])
def get_farm_schedule(
    farm_id: int,
    water_budget_liters: float | None = None,
    pump_capacity_l_h: float = 50000.0,
    db: Session = Depends(get_db),
):
    """
    Generate the consolidated multi-zone irrigation schedule for the farm.
    Deconflicts overlapping time windows and enforces hydraulic pump capacity.
    """
    farm = FarmRepository(db).get_by_id(farm_id)
    if not farm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Farm {farm_id} not found.")

    state = AgentState()
    state.request = RequestContext(
        farm_id=farm_id,
        override_available_water_liters=water_budget_liters,
    )

    agent = ZoneIrrigationAgent(db=db)
    result_state = agent.execute(state)

    coordinator = FarmScheduleCoordinator(
        pump_capacity_l_h=pump_capacity_l_h,
        water_budget_liters=water_budget_liters,
    )
    summary = coordinator.coordinate(result_state.zone_plans)

    schedule_data = FarmScheduleOut(
        farm_id=farm.id,
        farm_name=farm.name,
        total_farm_volume_liters=summary.total_farm_volume_liters,
        total_farm_volume_mm_avg=summary.total_farm_volume_mm_avg,
        total_pumping_duration_minutes=summary.total_pumping_duration_minutes,
        max_concurrent_flow_l_h=summary.max_concurrent_flow_l_h,
        pump_capacity_l_h=summary.pump_capacity_l_h,
        conflicts_resolved=summary.conflicts_resolved,
        rationing_applied=summary.rationing_applied,
        zones_requiring_irrigation=summary.zones_requiring_irrigation,
        scheduled_zones=summary.scheduled_zones,
    )

    return APIResponse(
        success=True,
        data=schedule_data,
        message="Consolidated multi-zone farm schedule generated successfully.",
    )

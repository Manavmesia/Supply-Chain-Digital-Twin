"""
Logistics & Transportation (TMS) REST API

Endpoints for tracking cargo movements, freight modes, waypoint telemetry,
and autonomous disruption rerouting across the digital twin logistics network.

GET  /api/v1/shipments            — list shipments with live filters
GET  /api/v1/shipments/stats      — logistics KPI metrics (on-time rate, active modes)
GET  /api/v1/shipments/{id}       — shipment tracking detail + telemetry
POST /api/v1/shipments            — create/dispatch shipment
POST /api/v1/shipments/{id}/status  — update waypoint status / report delay
POST /api/v1/shipments/{id}/reroute — reroute freight mode (e.g., ocean -> air)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base_agent import safe_uuid
from app.api.v1.auth import require_authenticated_role
from app.core import persistence
from app.core.database import get_db_session
from app.events.dispatcher import dispatch_event
from app.models.shipment import Shipment

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/shipments", tags=["shipments"])


class CreateShipmentRequest(BaseModel):
    order_id: str | None = Field(default=None, max_length=100)
    warehouse_id: str | None = Field(default=None, max_length=100)
    carrier: str = Field(default="Global Intermodal Logistics", min_length=1, max_length=200)
    freight_mode: Literal["road", "air", "ocean", "rail"] = "road"
    origin: str = Field(default="Newark Distribution Center", min_length=1, max_length=200)
    destination: str = Field(default="Frankfurt Logistics Centre", min_length=1, max_length=200)
    eta: str | None = Field(default=None, max_length=100)

    @field_validator("carrier", "origin", "destination")
    @classmethod
    def strip_non_empty_text(cls, val: str) -> str:
        cleaned = val.strip()
        if not cleaned:
            raise ValueError("Field must not be empty or whitespace")
        return cleaned


class UpdateShipmentStatusRequest(BaseModel):
    status: Literal["pending", "assigned", "dispatched", "in_transit", "delivered", "delayed", "failed"]
    current_location: str | None = Field(default=None, max_length=200)
    delay_reason: str | None = Field(default=None, max_length=500)


class RerouteShipmentRequest(BaseModel):
    new_freight_mode: Literal["road", "air", "ocean", "rail"] = "air"
    new_carrier: str | None = Field(default="Express Air Cargo Global", max_length=200)
    reason: str = Field(default="Autonomous disruption bypass & expedited delivery", min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, val: str) -> str:
        cleaned = val.strip()
        if not cleaned:
            raise ValueError("Reroute reason must not be empty or whitespace")
        return cleaned


@router.get("", summary="List all shipments with filters")
async def list_shipments(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    shipment_status: str | None = Query(None, alias="status"),
    freight_mode: str | None = Query(None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Retrieve all shipments across the enterprise network."""
    try:
        query = select(Shipment)
        count_query = select(func.count(Shipment.shipment_id))
        if shipment_status:
            query = query.where(Shipment.status == shipment_status)
            count_query = count_query.where(Shipment.status == shipment_status)
        if freight_mode:
            query = query.where(Shipment.freight_mode == freight_mode)
            count_query = count_query.where(Shipment.freight_mode == freight_mode)

        query = query.order_by(Shipment.created_at.desc()).limit(skip + limit)
        res = await session.execute(query)
        shipments = res.scalars().all()
        cnt = (await session.execute(count_query)).scalar() or 0

        # A workflow also records its own PostgreSQL copy of an order's shipment. Hide it
        # when the order already has one, which is the record the actions below update.
        tracked, _ = persistence.list_shipments(skip=0, limit=500)
        tracked_ids = {str(safe_uuid(t["shipment_id"])) for t in tracked}
        tracked_orders = {str(safe_uuid(t["order_id"])) for t in tracked if t.get("order_id")}

        items = []
        for s in shipments:
            if str(s.shipment_id) not in tracked_ids and str(s.order_id) in tracked_orders:
                cnt -= 1
                continue
            route_str = s.route or ""
            origin = "Distribution Logistics Hub"
            destination = "Regional Customer Terminal"
            if " -> " in route_str:
                parts = route_str.split(" -> ")
                origin, destination = parts[0], parts[1]
            elif " → " in route_str:
                parts = route_str.split(" → ")
                origin, destination = parts[0], parts[1]
            elif route_str:
                destination = route_str

            items.append({
                "shipment_id": str(s.shipment_id),
                "order_id": str(s.order_id) if s.order_id else None,
                "warehouse_id": str(s.warehouse_id) if s.warehouse_id else None,
                "carrier": s.carrier or "Global Intermodal Logistics",
                "carrier_tracking_id": s.carrier_tracking_id,
                "route": s.route,
                "freight_mode": s.freight_mode or "road",
                "origin": origin,
                "destination": destination,
                "eta": s.eta.isoformat() if s.eta else None,
                "actual_delivery": s.actual_delivery.isoformat() if s.actual_delivery else None,
                "status": s.status,
                "delay_reason": s.delay_reason,
                "current_location": "En Route - Regional Transit Hub" if s.status == "in_transit" else "Origin Hub",
                "created_at": s.created_at.isoformat() if s.created_at else None,
            })

        # Harmonize with SQLite persistence so newly created records are unified
        try:
            persisted_items, _ = persistence.list_shipments(
                skip=0,
                limit=200,
                status_filter=shipment_status,
                freight_mode=freight_mode,
            )
            # PostgreSQL stores "shp-..." IDs as derived UUIDs: match on that form
            persisted_map = {str(safe_uuid(pi["shipment_id"])): pi for pi in persisted_items}
            persisted_map.update({pi["shipment_id"]: pi for pi in persisted_items})
            for i in items:
                if i["shipment_id"] in persisted_map:
                    public_id = persisted_map[i["shipment_id"]]["shipment_id"]
                    persisted_map[public_id] = persisted_map[i["shipment_id"]]
                    i["shipment_id"] = public_id
                    i["status"] = persisted_map[i["shipment_id"]].get("status", i["status"])
                    if "current_location" in persisted_map[i["shipment_id"]]:
                        i["current_location"] = persisted_map[i["shipment_id"]]["current_location"]
            seen_ids = {i["shipment_id"] for i in items}
            for pi in persisted_items:
                if pi["shipment_id"] not in seen_ids:
                    items.append(pi)
                    seen_ids.add(pi["shipment_id"])
            cnt = max(cnt, len(items))
        except Exception:
            pass

        return {"items": items[skip : skip + limit], "total": cnt, "skip": skip, "limit": limit}
    except Exception as exc:
        logger.warning("DB query failed in list_shipments, falling back to SQLite persistence", error=str(exc))
        items, total = persistence.list_shipments(
            skip=skip,
            limit=limit,
            status_filter=shipment_status,
            freight_mode=freight_mode,
        )
        return {"items": items, "total": total, "skip": skip, "limit": limit}


@router.get("/stats", summary="Logistics KPI metrics")
async def get_shipment_stats() -> dict[str, Any]:
    """Calculate aggregate logistics metrics (on-time rate, active shipments, freight modes)."""
    items, total = persistence.list_shipments(skip=0, limit=500)
    in_transit = sum(1 for s in items if s.get("status") == "in_transit")
    delayed = sum(1 for s in items if s.get("status") == "delayed")
    delivered = sum(1 for s in items if s.get("status") == "delivered")
    modes = {}
    for s in items:
        m = s.get("freight_mode") or "road"
        modes[m] = modes.get(m, 0) + 1

    on_time_pct = round(((total - delayed) / max(total, 1)) * 100, 1)

    return {
        "total_shipments": total,
        "in_transit": in_transit,
        "delayed": delayed,
        "delivered": delivered,
        "on_time_rate_pct": on_time_pct,
        "by_freight_mode": modes,
    }


async def _load_shipment(shipment_id: str, session: AsyncSession) -> dict[str, Any] | None:
    """Find a shipment, adopting one that so far exists only in PostgreSQL."""
    shipment = persistence.get_shipment(shipment_id)
    if shipment:
        return shipment
    try:
        row = await session.get(Shipment, uuid.UUID(shipment_id))
    except Exception:  # not a UUID, or PostgreSQL is offline
        return None
    if row is None:
        return None
    persistence.save_shipment({
        "shipment_id": shipment_id,
        "order_id": row.order_id,
        "warehouse_id": row.warehouse_id,
        "carrier": row.carrier or "Global Intermodal Logistics",
        "carrier_tracking_id": row.carrier_tracking_id,
        "route": row.route or "Direct Route",
        "freight_mode": row.freight_mode or "road",
        "eta": row.eta.isoformat() if row.eta else None,
        "status": row.status,
        "delay_reason": row.delay_reason,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    })
    return persistence.get_shipment(shipment_id)


@router.get("/{shipment_id}", summary="Get detailed shipment telemetry")
async def get_shipment(shipment_id: str, session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    """Retrieve detailed shipment info including waypoint telemetry."""
    shipment = await _load_shipment(shipment_id, session)
    if not shipment:
        raise HTTPException(status_code=404, detail=f"Shipment '{shipment_id}' not found")
    return shipment


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create/dispatch a shipment")
async def create_shipment(
    payload: CreateShipmentRequest,
    session: AsyncSession = Depends(get_db_session),
    current_user: dict[str, Any] = Depends(require_authenticated_role(["admin", "operator", "analyst"])),
) -> dict[str, Any]:
    """Dispatch a new shipment across the supply chain network."""
    now_iso = datetime.now(timezone.utc).isoformat()
    tracking_code = f"TRK-{payload.freight_mode[:3].upper()}-{uuid.uuid4().hex[:6].upper()}"
    shipment_dict = {
        "shipment_id": f"shp-{uuid.uuid4().hex[:12]}",
        "order_id": payload.order_id,
        "warehouse_id": payload.warehouse_id,
        "carrier": payload.carrier,
        "carrier_tracking_id": tracking_code,
        "route": f"{payload.origin} -> {payload.destination}",
        "freight_mode": payload.freight_mode,
        "origin": payload.origin,
        "destination": payload.destination,
        "eta": payload.eta or now_iso,
        "status": "in_transit",
        "current_location": f"Departed {payload.origin}",
        "created_at": now_iso,
    }
    shp_id = persistence.save_shipment(shipment_dict)

    # Also persist to PostgreSQL session if active
    try:
        ord_uuid = safe_uuid(payload.order_id) if payload.order_id else uuid.uuid4()
        wh_uuid = safe_uuid(payload.warehouse_id) if payload.warehouse_id else None
        shp_uuid = safe_uuid(shp_id)
        pg_shipment = Shipment(
            shipment_id=shp_uuid,
            order_id=ord_uuid,
            warehouse_id=wh_uuid,
            carrier=payload.carrier,
            carrier_tracking_id=tracking_code,
            route=f"{payload.origin} -> {payload.destination}",
            freight_mode=payload.freight_mode,
            status="in_transit",
        )
        session.add(pg_shipment)
        await session.flush()
    except Exception as exc:
        try:
            await session.rollback()
        except Exception:
            pass
        logger.warning("Could not persist shipment to PostgreSQL ORM", error=str(exc))

    return {"shipment_id": shp_id, "status": "in_transit", "tracking_number": tracking_code}


@router.post("/{shipment_id}/status", summary="Update shipment status / log delay exception")
async def update_status(
    shipment_id: str,
    payload: UpdateShipmentStatusRequest,
    session: AsyncSession = Depends(get_db_session),
    current_user: dict[str, Any] = Depends(require_authenticated_role(["admin", "operator", "analyst"])),
) -> dict[str, Any]:
    """Update shipment waypoint or trigger autonomous delay remediation."""
    existing = await _load_shipment(shipment_id, session)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Shipment '{shipment_id}' not found")
    if existing.get("status") == "cancelled" and payload.status != "cancelled":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition shipment '{shipment_id}' from terminal status 'cancelled' to '{payload.status}'",
        )
    updated = persistence.update_shipment_status(
        shipment_id=shipment_id,
        status=payload.status,
        current_location=payload.current_location,
        delay_reason=payload.delay_reason,
    )
    if not updated:
        raise HTTPException(status_code=404, detail=f"Shipment '{shipment_id}' not found")

    # If delayed, dispatch DeliveryDelayed canonical event to trigger ADS-06 rerouting
    event_dispatched = None
    if payload.status == "delayed":
        event_dispatched = await dispatch_event(
            event_type="DeliveryDelayed",
            source_agent="TMS-Telemetry",
            payload={
                "shipment_id": shipment_id,
                "carrier": updated.get("carrier"),
                "freight_mode": updated.get("freight_mode"),
                "delay_reason": payload.delay_reason or "Severe logistical transit bottleneck",
                "current_location": payload.current_location or updated.get("current_location"),
            },
        )

    return {
        "shipment": updated,
        "autonomous_remediation_event": event_dispatched,
    }


@router.post("/{shipment_id}/reroute", summary="Autonomous or manual freight reroute")
async def reroute_freight(
    shipment_id: str,
    payload: RerouteShipmentRequest,
    session: AsyncSession = Depends(get_db_session),
    current_user: dict[str, Any] = Depends(require_authenticated_role(["admin", "operator", "analyst"])),
) -> dict[str, Any]:
    """Reroute freight mode (e.g., from delayed ocean/road to expedited air cargo)."""
    existing = await _load_shipment(shipment_id, session)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Shipment '{shipment_id}' not found")
    if existing.get("status") in ("delivered", "cancelled", "failed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot reroute shipment '{shipment_id}' in terminal status '{existing.get('status')}'",
        )
    rerouted = persistence.reroute_shipment(
        shipment_id=shipment_id,
        new_mode=payload.new_freight_mode,
        new_carrier=payload.new_carrier,
        reason=payload.reason,
    )
    if not rerouted:
        raise HTTPException(status_code=404, detail=f"Shipment '{shipment_id}' not found")

    # Record event in digital twin audit trail
    event_dispatched = await dispatch_event(
        event_type="RouteOptimized",
        source_agent="ADS-06",
        payload={
            "shipment_id": shipment_id,
            "new_freight_mode": payload.new_freight_mode,
            "new_carrier": payload.new_carrier,
            "resolution_reason": payload.reason,
        },
    )

    return {
        "success": True,
        "shipment": rerouted,
        "audit_event": event_dispatched,
    }

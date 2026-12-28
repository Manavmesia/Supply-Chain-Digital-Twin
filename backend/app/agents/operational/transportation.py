"""
ADS-06 — Transportation Agent

Responsibilities (from AIS-06 spec):
  - Select carrier based on order priority:
      standard  → cheapest available carrier with matching freight mode
      high      → fastest carrier (minimum transit days)
      critical  → air freight mandatory
  - Find optimal route (origin warehouse → customer region)
  - Create Shipment record with tracking ID and ETA
  - Update order status to in_transit
  - Publish ShipmentCreated + ShipmentDispatched events
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.savepoint import savepoint
from app.agents.base_agent import BaseAgent, safe_uuid
from app.graph.state import SupplyChainState
from app.models.carrier import Carrier
from app.models.order import Order
from app.models.shipment import Shipment
from app.models.transportation_route import TransportationRoute

logger = structlog.get_logger(__name__)


class TransportationAgent(BaseAgent):
    agent_code = "ADS-06"
    agent_name = "Transportation Agent"

    async def _execute(self, state: SupplyChainState) -> dict[str, Any]:
        session: AsyncSession = self.session
        order: dict = state.get("order") or {}
        warehouse_state: dict = state.get("warehouse") or {}

        order_id_str = order.get("order_id")
        priority = order.get("priority", "standard")
        warehouse_id_str = warehouse_state.get("warehouse_id")
        warehouse_city = warehouse_state.get("city", "Newark")
        warehouse_country = warehouse_state.get("country", "US")

        if not order_id_str:
            raise ValueError("No order_id in state")

        origin_location = f"{warehouse_city}, {warehouse_country}"

        # ── 1. Determine required freight mode ────────────────────────────────
        required_mode: str | None = None
        if priority == "critical":
            required_mode = "air"  # AIS-06 rule: critical → always air

        # ── 2. Find active carriers ───────────────────────────────────────────
        carrier_query = select(Carrier).where(Carrier.status == "active")
        if required_mode:
            # Filter carriers that include the required freight mode in their array
            carrier_query = carrier_query.where(
                Carrier.freight_modes.contains([required_mode])
            )
        carrier_result = await session.execute(carrier_query)
        carriers = carrier_result.scalars().all()

        if not carriers:
            # Fallback: any active carrier
            r = await session.execute(
                select(Carrier).where(Carrier.status == "active").limit(1)
            )
            carriers = r.scalars().all()

        # ── 3. Find available routes ──────────────────────────────────────────
        route_query = select(TransportationRoute).where(
            TransportationRoute.is_active.is_(True),
            TransportationRoute.origin_location == origin_location,
        )
        if required_mode:
            route_query = route_query.where(
                TransportationRoute.freight_mode == required_mode
            )

        route_result = await session.execute(route_query)
        routes = route_result.scalars().all()

        # ── 4. Select optimal route + carrier (LLM-driven if API key present) ─
        from pydantic import BaseModel

        class TransportDecisionSchema(BaseModel):
            selected_carrier_id: str
            selected_route_id: str
            freight_mode: str
            transit_days: int
            rationale: str

        selected_route: TransportationRoute | None = None
        selected_carrier: Carrier | None = None

        if routes and carriers:
            carrier_ids = {c.carrier_id for c in carriers}
            eligible_routes = [r for r in routes if r.carrier_id in carrier_ids]

            def _fallback_transport() -> TransportDecisionSchema:
                if eligible_routes:
                    if priority in ("high", "critical"):
                        s_route = min(eligible_routes, key=lambda r: r.transit_days)
                    else:
                        s_route = min(eligible_routes, key=lambda r: r.base_cost)
                    s_carrier = next((c for c in carriers if c.carrier_id == s_route.carrier_id), carriers[0])
                    return TransportDecisionSchema(
                        selected_carrier_id=str(s_carrier.carrier_id),
                        selected_route_id=str(s_route.route_id),
                        freight_mode=s_route.freight_mode,
                        transit_days=s_route.transit_days,
                        rationale=f"Selected {s_carrier.name} ({s_route.freight_mode}) with {s_route.transit_days} days transit based on priority '{priority}'",
                    )
                c0 = max(carriers, key=lambda c: c.reliability_score)
                return TransportDecisionSchema(
                    selected_carrier_id=str(c0.carrier_id),
                    selected_route_id="",
                    freight_mode=required_mode or "road",
                    transit_days=5,
                    rationale=f"Fallback carrier {c0.name}",
                )

            transport_context = {
                "order_priority": priority,
                "origin": origin_location,
                "eligible_routes": [
                    {
                        "route_id": str(r.route_id),
                        "carrier_id": str(r.carrier_id),
                        "mode": r.freight_mode,
                        "transit_days": r.transit_days,
                        "base_cost": str(r.base_cost),
                    }
                    for r in eligible_routes
                ],
                "carriers": [
                    {"carrier_id": str(c.carrier_id), "name": c.name, "reliability": float(c.reliability_score)}
                    for c in carriers
                ],
            }
            transport_rules = [
                "Priority 'critical' requires the fastest route (mandatory air mode if available).",
                "Priority 'high' prioritizes the fastest transit days.",
                "Priority 'standard' prioritizes the lowest base cost.",
                "Rationale must clearly detail the transit duration, freight mode, and carrier chosen.",
            ]

            llm_trans_decision, trans_src = await self.decide_with_llm(
                decision_topic="Select optimal logistics route and carrier",
                context=transport_context,
                rules=transport_rules,
                schema=TransportDecisionSchema,
                fallback_callable=_fallback_transport,
                state=state,
                candidate_id_whitelist={
                    "selected_route_id": [str(r.route_id) for r in eligible_routes],
                    "selected_carrier_id": [str(c.carrier_id) for c in carriers],
                },
            )

            # Match chosen route by route_id
            for r in eligible_routes:
                if str(r.route_id) == llm_trans_decision.selected_route_id:
                    selected_route = r
                    break
            if selected_route is None and eligible_routes:
                if priority in ("high", "critical"):
                    selected_route = min(eligible_routes, key=lambda r: r.transit_days)
                else:
                    selected_route = min(eligible_routes, key=lambda r: r.base_cost)

            for c in carriers:
                if selected_route and c.carrier_id == selected_route.carrier_id:
                    selected_carrier = c
                    break
        else:
            trans_src = "rule_engine"

        # Fallback if no route found — use first available carrier
        if selected_carrier is None and carriers:
            selected_carrier = max(carriers, key=lambda c: c.reliability_score)

        # ── 5. Calculate ETA ──────────────────────────────────────────────────
        transit_days = max(1, int(selected_route.transit_days if selected_route else 5))
        eta = datetime.now(tz=timezone.utc) + timedelta(days=transit_days)

        # ── 6. Generate tracking ID ───────────────────────────────────────────
        tracking_raw = f"{order_id_str}-{uuid.uuid4().hex[:8].upper()}"
        tracking_id = tracking_raw

        freight_mode = selected_route.freight_mode if selected_route else (required_mode or "road")

        # ── 7. Create Shipment record ─────────────────────────────────────────
        shipment_id = uuid.uuid4()
        shipment = Shipment(
            shipment_id=shipment_id,
            order_id=safe_uuid(order_id_str),
            warehouse_id=safe_uuid(warehouse_id_str) if warehouse_id_str else None,
            carrier=selected_carrier.name if selected_carrier else "Unknown",
            carrier_tracking_id=tracking_id,
            route=f"{origin_location} → {selected_route.destination if selected_route else 'TBD'}",
            freight_mode=freight_mode,
            eta=eta,
            status="dispatched",
        )
        try:
            async with savepoint(session):
                session.add(shipment)

                # ── 8. Update order status to in_transit ──────────────────────────────
                await session.execute(
                    update(Order)
                    .where(Order.order_id == safe_uuid(order_id_str))
                    .values(status="in_transit")
                )
                await session.flush()
        except Exception as db_exc:
            self._log.warning("Transportation DB update continuing in standby mode", error=str(db_exc))

        # ── 9. Publish events ─────────────────────────────────────────────────
        created_payload = {
            "shipment_id": str(shipment_id),
            "order_id": order_id_str,
            "carrier": selected_carrier.name if selected_carrier else "Unknown",
            "carrier_id": str(selected_carrier.carrier_id) if selected_carrier else None,
            "freight_mode": freight_mode,
            "tracking_id": tracking_id,
            "eta": eta.isoformat(),
            "transit_days": transit_days,
        }
        dispatched_payload = {**created_payload, "dispatched_at": datetime.now(tz=timezone.utc).isoformat()}

        await self._publish(state, "ShipmentCreated", created_payload)
        await self._publish(state, "ShipmentDispatched", dispatched_payload)
        # Build event_history incrementally: start from state, add both events
        event_history = self._append_event(state, "ShipmentCreated", created_payload)
        # Create a temporary state snapshot with first event to chain off correctly
        _tmp_state = {**state, "event_history": event_history}
        event_history = self._append_event(_tmp_state, "ShipmentDispatched", dispatched_payload)

        decisions = self._record_decision(
            state, "shipment_dispatched",
            f"Shipment {shipment_id} dispatched via {selected_carrier.name if selected_carrier else 'Unknown'} (ETA {eta.strftime('%Y-%m-%d')})",
            created_payload,
            source=trans_src,
        )

        logger.info(
            "Shipment dispatched",
            shipment_id=str(shipment_id),
            carrier=selected_carrier.name if selected_carrier else "Unknown",
            eta=eta.isoformat(),
            workflow_id=state.get("workflow_id"),
        )

        return {
            "shipment": {
                "shipment_id": str(shipment_id),
                "order_id": order_id_str,
                "carrier": selected_carrier.name if selected_carrier else "Unknown",
                # AUD-45 Fix: carrier_id FK included in state so downstream agents
                # (Risk, Reporting) can reference the carrier without a DB query
                "carrier_id": str(selected_carrier.carrier_id) if selected_carrier else None,
                "tracking_id": tracking_id,
                "freight_mode": freight_mode,
                "eta": eta.isoformat(),
                "transit_days": transit_days,
                "status": "dispatched",
            },
            "order": {**order, "status": "in_transit"},
            "decisions": decisions,
            "event_history": event_history,
        }

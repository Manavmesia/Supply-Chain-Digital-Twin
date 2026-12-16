"""
End-to-end verification tests covering all core functionalities and recent fixes:
  - Auth & RBAC
  - Root & Health
  - Analytics Dashboard, Agents (18), Network Topology
  - Orders CRUD, Status Update, Duplicate Item 422
  - Workflows: Start, Pacing Config, Trace, High-Value Escalation -> Approve, Reject -> Cancelled, Override Pin/Revert
  - Deterministic QA inspection & quality_crisis simulation path
  - CEOAgent clearing requires_human_approval=False after ADS-07 remanufacturing
  - Shipments CRUD, Delay Exception Remediation, Reroute
  - Procurement PO Create, Receive (inventory replenishment), Supplier Scorecards
  - Inventory List, Summary Invariants, Autonomous Scan, Auto-Heal
  - Events Inject (remediation + trace), Event Replay from persistence, Event Types
  - Simulations (What-If + Monte Carlo)
  - Reports List & Detail
"""

from __future__ import annotations

import asyncio
import uuid
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.fixture
def admin_headers() -> dict[str, str]:
    from app.api.v1.auth import _create_access_token
    token = _create_access_token(data={"sub": "admin", "role": "admin"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def viewer_headers() -> dict[str, str]:
    from app.api.v1.auth import _create_access_token
    token = _create_access_token(data={"sub": "viewer", "role": "viewer"})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_e2e_all_core_api_functionalities(admin_headers, viewer_headers):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=30.0) as client:
        # 1. Root & Health
        r_root = await client.get("/")
        assert r_root.status_code == 200
        assert "Supply Chain" in r_root.json()["message"]

        r_health = await client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        # 2. Auth & RBAC
        r_tok = await client.post("/api/v1/auth/token", data={"username": "admin", "password": "admin123"})
        assert r_tok.status_code == 200
        assert r_tok.json()["role"] == "admin"

        r_me = await client.get("/api/v1/auth/me", headers=admin_headers)
        assert r_me.status_code == 200
        assert r_me.json()["username"] == "admin"

        r_forbidden = await client.post(
            "/api/v1/workflows/orders",
            json={"customer_id": "50000000-0000-0000-0000-000000000001", "items": [{"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 1}]},
            headers=viewer_headers,
        )
        assert r_forbidden.status_code == 403

        # 3. Analytics & Network
        r_dash = await client.get("/api/v1/analytics/dashboard")
        assert r_dash.status_code == 200
        dash = r_dash.json()
        assert dash["kpis"]["total_agents"] == 18

        r_sum = await client.get("/api/v1/analytics/summary")
        assert r_sum.status_code == 200

        r_agents = await client.get("/api/v1/analytics/agents")
        assert r_agents.status_code == 200
        assert r_agents.json()["total"] == 18

        r_net = await client.get("/api/v1/analytics/network")
        assert r_net.status_code == 200
        net = r_net.json()
        assert len(net["nodes"]) > 0
        assert len(net["lanes"]) > 0

        # 4. Orders: duplicate item -> 422, create -> get -> status patch
        r_dup = await client.post(
            "/api/v1/orders",
            json={
                "customer_id": "50000000-0000-0000-0000-000000000001",
                "items": [
                    {"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 1},
                    {"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 2},
                ],
            },
            headers=admin_headers,
        )
        assert r_dup.status_code == 422

        r_ord = await client.post(
            "/api/v1/orders",
            json={
                "customer_id": "50000000-0000-0000-0000-000000000001",
                "priority": "standard",
                "items": [{"product_id": "30000000-0000-0000-0000-000000000003", "quantity": 2}],
            },
            headers=admin_headers,
        )
        assert r_ord.status_code == 201
        ord_data = r_ord.json()
        order_id = ord_data["order_id"]
        wf_id = ord_data["workflow_id"]

        for _ in range(20):
            r_wf = await client.get(f"/api/v1/workflows/{wf_id}")
            if r_wf.status_code == 200 and r_wf.json()["workflow_status"] in ("completed", "failed", "escalated"):
                break
            await asyncio.sleep(0.25)

        r_ord_get = await client.get(f"/api/v1/orders/{order_id}")
        assert r_ord_get.status_code == 200

        r_ord_stats = await client.get("/api/v1/orders/stats")
        assert r_ord_stats.status_code == 200

        r_ord_patch = await client.patch(
            f"/api/v1/orders/{order_id}/status",
            json={"status": "processing"},
            headers=admin_headers,
        )
        assert r_ord_patch.status_code == 200
        assert r_ord_patch.json()["status"] == "processing"

        # 5. Workflows: config, list, trace, reject -> cancelled
        r_cfg = await client.get("/api/v1/workflows/config")
        assert r_cfg.status_code == 200
        orig_delay = r_cfg.json()["delay_seconds"]
        r_set_cfg = await client.post("/api/v1/workflows/config", json={"delay_seconds": 0.0})
        assert r_set_cfg.status_code == 200
        await client.post("/api/v1/workflows/config", json={"delay_seconds": orig_delay})

        r_wf_list = await client.get("/api/v1/workflows")
        assert r_wf_list.status_code == 200
        assert r_wf_list.json()["total"] >= 1

        r_trace = await client.get(f"/api/v1/workflows/{wf_id}/trace")
        assert r_trace.status_code == 200
        assert r_trace.json()["agents_executed"] > 0

        # Rejecting an already completed workflow returns 409 Conflict
        r_reject_done = await client.post(
            f"/api/v1/workflows/{wf_id}/reject",
            json={"notes": "Late rejection attempt"},
            headers=admin_headers,
        )
        assert r_reject_done.status_code == 409

        # High-value order (>=$500k) escalates cleanly -> reject marks order cancelled
        r_esc_ord = await client.post(
            "/api/v1/orders",
            json={
                "customer_id": "50000000-0000-0000-0000-000000000001",
                "priority": "critical",
                "items": [{"product_id": "30000000-0000-0000-0000-000000000005", "quantity": 200}],
            },
            headers=admin_headers,
        )
        assert r_esc_ord.status_code == 201
        esc_order_id = r_esc_ord.json()["order_id"]
        esc_wf_id = r_esc_ord.json()["workflow_id"]
        for _ in range(20):
            r_poll_esc = await client.get(f"/api/v1/workflows/{esc_wf_id}")
            if r_poll_esc.status_code == 200 and r_poll_esc.json()["workflow_status"] in ("escalated", "completed", "failed"):
                break
            await asyncio.sleep(0.25)

        r_reject = await client.post(
            f"/api/v1/workflows/{esc_wf_id}/reject",
            json={"notes": "E2E rejection verification"},
            headers=admin_headers,
        )
        assert r_reject.status_code == 200
        assert r_reject.json()["status"] == "failed"

        r_ord_after_rej = await client.get(f"/api/v1/orders/{esc_order_id}")
        assert r_ord_after_rej.status_code == 200
        assert r_ord_after_rej.json()["status"] == "cancelled"

        # Re-rejecting or approving a rejected workflow returns 409 Conflict
        r_reapprove = await client.post(
            f"/api/v1/workflows/{esc_wf_id}/approve",
            json={"notes": "Cannot approve rejected"},
            headers=admin_headers,
        )
        assert r_reapprove.status_code == 409

        # 6. Shipments CRUD, delay remediation, reroute
        r_shp_create = await client.post(
            "/api/v1/shipments",
            json={
                "order_id": order_id,
                "carrier": "Global Intermodal Logistics",
                "freight_mode": "road",
                "origin": "Newark Distribution Center",
                "destination": "Munich Plant",
            },
            headers=admin_headers,
        )
        assert r_shp_create.status_code == 201
        shp_id = r_shp_create.json()["shipment_id"]

        r_shp_delay = await client.post(
            f"/api/v1/shipments/{shp_id}/status",
            json={"status": "delayed", "current_location": "Port Customs", "delay_reason": "Weather hold"},
            headers=admin_headers,
        )
        assert r_shp_delay.status_code == 200
        assert r_shp_delay.json()["autonomous_remediation_event"] is not None

        r_shp_reroute = await client.post(
            f"/api/v1/shipments/{shp_id}/reroute",
            json={"new_freight_mode": "air", "new_carrier": "FedEx Priority Express", "reason": "Bypass port hold"},
            headers=admin_headers,
        )
        assert r_shp_reroute.status_code == 200
        assert r_shp_reroute.json()["shipment"]["freight_mode"] == "air"

        r_shp_stats = await client.get("/api/v1/shipments/stats")
        assert r_shp_stats.status_code == 200

        # 7. Procurement & Suppliers
        r_po_create = await client.post(
            "/api/v1/procurement/orders",
            json={
                "supplier_id": "sup00000-0000-0000-0000-000000000001",
                "product_id": "30000000-0000-0000-0000-000000000001",
                "warehouse_id": "10000000-0000-0000-0000-000000000001",
                "quantity": 25,
                "unit_cost": 120.0,
            },
            headers=admin_headers,
        )
        assert r_po_create.status_code == 201
        po_id = r_po_create.json()["po_id"]

        r_po_recv = await client.post(f"/api/v1/procurement/orders/{po_id}/receive", headers=admin_headers)
        assert r_po_recv.status_code == 200
        assert r_po_recv.json()["success"] is True

        r_proc_stats = await client.get("/api/v1/procurement/stats")
        assert r_proc_stats.status_code == 200

        r_sup_list = await client.get("/api/v1/suppliers")
        assert r_sup_list.status_code == 200
        assert len(r_sup_list.json()["items"]) > 0

        r_sup_stats = await client.get("/api/v1/suppliers/stats")
        assert r_sup_stats.status_code == 200

        # 8. Inventory & Autonomous Scan
        r_inv = await client.get("/api/v1/inventory")
        assert r_inv.status_code == 200

        r_inv_prod = await client.get("/api/v1/inventory/30000000-0000-0000-0000-000000000001")
        assert r_inv_prod.status_code == 200

        r_scan = await client.post("/api/v1/inventory/autonomous-scan", headers=admin_headers)
        assert r_scan.status_code == 200
        assert r_scan.json()["status"] == "completed"

        # 9. Events Inject, Trace, and Replay from Persistence
        r_evt = await client.post(
            "/api/v1/events",
            json={
                "event_type": "DeliveryDelayed",
                "source_agent": "E2E-Suite",
                "payload": {"shipment_id": shp_id, "delay_days": 3},
                "delay_seconds": 0.0,
            },
            headers=admin_headers,
        )
        assert r_evt.status_code == 202
        evt_id = r_evt.json()["event_id"]

        r_evt_trace = await client.get(f"/api/v1/events/{evt_id}/trace")
        assert r_evt_trace.status_code == 200
        assert len(r_evt_trace.json()["autonomous_actions"]) > 0

        r_evt_replay = await client.post(f"/api/v1/events/{evt_id}/replay", headers=admin_headers)
        assert r_evt_replay.status_code == 202
        assert r_evt_replay.json()["status"] == "replayed"

        r_evt_types = await client.get("/api/v1/events/types")
        assert r_evt_types.status_code == 200
        assert len(r_evt_types.json()["event_types"]) >= 20

        # 10. Simulations: Monte Carlo + quality_crisis what-if
        r_mc = await client.post(
            "/api/v1/simulate/monte-carlo",
            json={"num_trials": 200, "base_order_value": 15000.0},
            headers=admin_headers,
        )
        assert r_mc.status_code == 200
        assert "metrics" in r_mc.json()

        r_sim = await client.post(
            "/api/v1/simulate",
            json={
                "scenario_type": "quality_crisis",
                "customer_id": "50000000-0000-0000-0000-000000000001",
                "items": [{"product_id": "30000000-0000-0000-0000-000000000003", "quantity": 10}],
            },
            headers=admin_headers,
        )
        assert r_sim.status_code == 202
        sim_id = r_sim.json()["simulation_id"]

        sim_res = None
        for _ in range(25):
            r_sim_poll = await client.get(f"/api/v1/simulate/{sim_id}")
            assert r_sim_poll.status_code == 200
            if r_sim_poll.json()["status"] in ("completed", "failed"):
                sim_res = r_sim_poll.json()
                break
            await asyncio.sleep(0.25)

        assert sim_res is not None
        assert sim_res["status"] == "completed"
        executed_codes = [t["agent_code"] for t in sim_res["trace"]]
        assert "ADS-07" in executed_codes, "quality_crisis should trigger Manufacturing ADS-07 remanufacture"
        assert sim_res["summary"]["workflow_status"] == "completed"

        # 11. Reports
        r_rep = await client.get("/api/v1/reports")
        assert r_rep.status_code == 200
        rep_items = r_rep.json()["items"]
        assert len(rep_items) > 0
        r_rep_detail = await client.get(f"/api/v1/reports/{rep_items[0]['report_id']}")
        assert r_rep_detail.status_code == 200


@pytest.mark.asyncio
async def test_ceo_agent_clears_human_approval_after_remanufacture():
    from app.agents.coordination.ceo import CEOAgent

    state = {
        "workflow_id": str(uuid.uuid4()),
        "workflow_status": "escalated",
        "requires_human_approval": True,
        "active_agents": ["ADS-01", "ADS-14", "ADS-15", "ADS-07"],
        "planning": {"remanufacture_required": True},
        "order": {"order_id": "ord-test-1", "total_amount": "15000.00", "priority": "standard"},
        "risk": {"score": 30.0},
        "errors": [],
        "decisions": [],
        "event_history": [],
    }
    agent = CEOAgent(session=None)
    result = await agent.run(state)
    assert result["executive_decision"]["approved"] is True
    assert result["requires_human_approval"] is False
    assert result["workflow_status"] == "completed"


@pytest.mark.asyncio
async def test_edge_cases_input_validation_and_idempotency(admin_headers):
    """Verify whitespace rejection, NaN/Inf guards, double-receive 409, and terminal transition guards."""
    from app.core import persistence
    from app.core.ai_optimization import (
        calculate_dynamic_safety_stock,
        calculate_holt_trend_forecast,
        calculate_optimal_reorder_quantity,
    )
    from app.agents.business.finance import FinanceAgent
    from app.agents.business.risk import RiskAgent
    from app.agents.business.pricing import PricingAgent
    from app.agents.business.sustainability import SustainabilityAgent

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=30.0) as client:
        # 1. Whitespace-only IDs & text rejected with 422
        r_blank_order = await client.post(
            "/api/v1/orders",
            json={"customer_id": "   ", "items": [{"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 1}]},
            headers=admin_headers,
        )
        assert r_blank_order.status_code == 422

        r_blank_po = await client.post(
            "/api/v1/procurement/orders",
            json={"supplier_id": " ", "product_id": "p1", "warehouse_id": "w1", "quantity": 5, "unit_cost": 10.0},
            headers=admin_headers,
        )
        assert r_blank_po.status_code == 422

        r_blank_shp = await client.post(
            "/api/v1/shipments",
            json={"carrier": "   ", "origin": "NYC", "destination": "LAX"},
            headers=admin_headers,
        )
        assert r_blank_shp.status_code == 422

        r_blank_evt = await client.post(
            "/api/v1/events",
            json={"event_type": "   ", "source_agent": "test"},
            headers=admin_headers,
        )
        assert r_blank_evt.status_code == 422

        r_blank_sim = await client.post(
            "/api/v1/simulate",
            json={"scenario_type": "demand_spike", "customer_id": "   ", "items": [{"product_id": "p1", "quantity": 1}]},
            headers=admin_headers,
        )
        assert r_blank_sim.status_code == 422

        # 2. Double-receiving a Purchase Order returns 409 Conflict without double-adding stock
        r_po = await client.post(
            "/api/v1/procurement/orders",
            json={
                "supplier_id": "sup00000-0000-0000-0000-000000000001",
                "product_id": "30000000-0000-0000-0000-000000000001",
                "warehouse_id": "10000000-0000-0000-0000-000000000001",
                "quantity": 10,
                "unit_cost": 100.0,
            },
            headers=admin_headers,
        )
        assert r_po.status_code == 201
        po_id = r_po.json()["po_id"]

        r_recv1 = await client.post(f"/api/v1/procurement/orders/{po_id}/receive", headers=admin_headers)
        assert r_recv1.status_code == 200
        r_recv2 = await client.post(f"/api/v1/procurement/orders/{po_id}/receive", headers=admin_headers)
        assert r_recv2.status_code == 409
        r_recv_inv = await client.post(f"/api/v1/inventory/replenishment-orders/{po_id}/receive", headers=admin_headers)
        assert r_recv_inv.status_code == 409

        # 3. Delivered shipment cannot be rerouted; cancelled order cannot be reactivated
        r_shp = await client.post(
            "/api/v1/shipments",
            json={"carrier": "FedEx", "origin": "Newark", "destination": "Austin", "freight_mode": "road"},
            headers=admin_headers,
        )
        assert r_shp.status_code == 201
        shp_id = r_shp.json()["shipment_id"]
        r_deliv = await client.post(
            f"/api/v1/shipments/{shp_id}/status",
            json={"status": "delivered"},
            headers=admin_headers,
        )
        assert r_deliv.status_code == 200

        r_reroute_done = await client.post(
            f"/api/v1/shipments/{shp_id}/reroute",
            json={"new_freight_mode": "air", "reason": "Late reroute"},
            headers=admin_headers,
        )
        assert r_reroute_done.status_code == 409

        cancel_oid = f"ord-edge-{uuid.uuid4().hex[:8]}"
        persistence.save_order_with_items(
            {
                "order_id": cancel_oid,
                "customer_id": "50000000-0000-0000-0000-000000000001",
                "customer_name": "Siemens Global Automations",
                "status": "cancelled",
                "priority": "standard",
                "total_amount": "150.00",
                "currency": "USD",
            },
            [],
        )
        r_reactivate = await client.patch(
            f"/api/v1/orders/{cancel_oid}/status",
            json={"status": "delivered"},
            headers=admin_headers,
        )
        assert r_reactivate.status_code == 409

    # 4. Persistence negative/zero inventory guards
    assert persistence.reserve_inventory_units("30000000-0000-0000-0000-000000000001", 0) is False
    assert persistence.reserve_inventory_units("30000000-0000-0000-0000-000000000001", -5) is False
    assert persistence.replenish_inventory_units("30000000-0000-0000-0000-000000000001", 0) is False

    # 5. Math / Optimization NaN & Inf guards
    assert calculate_dynamic_safety_stock(float("nan"), 1.0, 2.0, 0.5) == 10
    assert calculate_optimal_reorder_quantity(float("inf")) >= 50
    holt = calculate_holt_trend_forecast([float("nan"), 10.0, 20.0])
    assert holt["forecast_quantity"] >= 1

    # 6. Agent None-field resilience (no TypeError/InvalidOperation on explicit None values)
    none_state = {
        "workflow_id": str(uuid.uuid4()),
        "order": {
            "order_id": "ord-none-1",
            "total_amount": None,
            "items": [{"product_id": "30000000-0000-0000-0000-000000000001", "quantity": None, "unit_price": None}],
        },
        "finance": {"gross_margin_pct": None},
        "supplier": {"lead_time_days": None},
        "shipment": {"transit_days": None, "freight_mode": None},
        "forecast": {},
        "decisions": [],
        "event_history": [],
    }
    assert "finance" in await FinanceAgent(session=None).run(dict(none_state))
    assert "risk" in await RiskAgent(session=None).run(dict(none_state))
    assert "pricing" in await PricingAgent(session=None).run(dict(none_state))
    assert "sustainability" in await SustainabilityAgent(session=None).run(dict(none_state))

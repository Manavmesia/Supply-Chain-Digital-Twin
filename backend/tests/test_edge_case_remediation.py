"""Regression tests for edge-case fixes across orders, workflows, persistence, auth, events, and traces."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.coordination.ceo import CEOAgent
from app.agents.operational.order_management import OrderManagementAgent
from app.api.v1.auth import _FAILED_LOGIN_ATTEMPTS, _create_access_token, hash_password
from app.core import persistence
from app.core.config import settings
from app.core.standby_session import create_standby_session
from app.graph.workflow import compile_workflow
from app.main import app


@pytest.mark.asyncio
async def test_unknown_customer_and_product_rejected_on_commercial_order():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res_cust = await ac.post(
            "/api/v1/orders",
            json={
                "customer_id": str(uuid.uuid4()),
                "items": [{"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 1}],
            },
        )
        assert res_cust.status_code == 404

        res_prod = await ac.post(
            "/api/v1/orders",
            json={
                "customer_id": "50000000-0000-0000-0000-000000000001",
                "items": [{"product_id": str(uuid.uuid4()), "quantity": 1}],
            },
        )
        assert res_prod.status_code == 404


@pytest.mark.asyncio
async def test_order_management_rejects_unknown_product_without_fake_fallback():
    unknown_pid = str(uuid.uuid4())
    cust_id = uuid.UUID("50000000-0000-0000-0000-000000000001")
    standby = create_standby_session(customer_id=cust_id, items=[{"product_id": unknown_pid, "quantity": 1}])

    agent = OrderManagementAgent(session=standby)
    result = await agent.run({
        "workflow_id": str(uuid.uuid4()),
        "order": {
            "customer_id": str(cust_id),
            "items": [{"product_id": unknown_pid, "quantity": 1}],
        },
        "active_agents": [],
        "decisions": [],
        "event_history": [],
        "errors": [],
    })
    assert result["workflow_status"] == "failed"
    assert any("not found" in str(e.get("error", "")).lower() for e in result["errors"])


@pytest.mark.asyncio
async def test_ceo_preserves_escalation_when_finance_denied_despite_remanufacture():
    state = {
        "workflow_id": str(uuid.uuid4()),
        "workflow_status": "escalated",
        "requires_human_approval": True,
        "active_agents": ["ADS-01", "ADS-14", "ADS-09", "ADS-15", "ADS-07"],
        "planning": {"remanufacture_required": True},
        "finance": {"approval_status": "denied", "gross_margin_pct": -25.0},
        "order": {"order_id": "ord-fin-deny", "total_amount": "1500.00", "priority": "standard"},
        "risk": {"score": 40.0},
        "blackboard": {
            "finance": [{"agent_id": "ADS-09", "status": "contested", "data": {"approval_status": "denied"}}],
            "quality": [{"agent_id": "ADS-14", "status": "contested", "data": {"status": "failed"}}],
        },
        "errors": [],
        "decisions": [],
        "event_history": [],
    }
    agent = CEOAgent(session=None)
    result = await agent.run(state)
    assert result["executive_decision"]["approved"] is False
    assert result["requires_human_approval"] is True
    assert result["workflow_status"] == "escalated"


@pytest.mark.asyncio
async def test_override_rejects_terminal_workflow_and_revert_restores_prior():
    from app.api.v1.workflows import _save_workflow_state

    completed_id = str(uuid.uuid4())
    _save_workflow_state(completed_id, {"workflow_id": completed_id, "workflow_status": "completed"})

    escalated_id = str(uuid.uuid4())
    _save_workflow_state(escalated_id, {
        "workflow_id": escalated_id,
        "workflow_status": "escalated",
        "requires_human_approval": True,
        "order": {
            "order_id": f"ord-esc-{uuid.uuid4().hex[:8]}",
            "customer_id": "50000000-0000-0000-0000-000000000001",
            "items": [{"product_id": "30000000-0000-0000-0000-000000000005", "quantity": 200}],
        },
        "blackboard": {
            "pricing": [{"agent_id": "ADS-11", "status": "proposed", "data": {"adjustment_pct": 5.0}}],
        },
    })

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res_done = await ac.post(
            f"/api/v1/workflows/{completed_id}/override",
            json={"topic": "pricing", "action": "pin", "value": {"adjustment_pct": 0.0}},
        )
        assert res_done.status_code == 409

        res_pin = await ac.post(
            f"/api/v1/workflows/{escalated_id}/override",
            json={"topic": "pricing", "action": "pin", "value": {"adjustment_pct": 0.0}},
        )
        assert res_pin.status_code == 202

        res_rev = await ac.post(
            f"/api/v1/workflows/{escalated_id}/override",
            json={"topic": "pricing", "action": "revert", "value": {}},
        )
        assert res_rev.status_code == 202
        wf = persistence.get_workflow(escalated_id)
        assert wf is not None
        assert "pricing" not in (wf.get("human_overrides") or {})


def test_save_workflow_fulfills_inventory_at_most_once():
    prod_id = "30000000-0000-0000-0000-000000000004"
    before = sum(r["available_qty"] for r in persistence.get_inventory_for_product(prod_id))

    wf_id = str(uuid.uuid4())
    ord_id = f"ord-idem-{uuid.uuid4().hex[:8]}"
    state = {
        "workflow_id": wf_id,
        "correlation_id": str(uuid.uuid4()),
        "workflow_status": "completed",
        "order": {
            "order_id": ord_id,
            "customer_id": "50000000-0000-0000-0000-000000000001",
            "status": "delivered",
            "items": [{"product_id": prod_id, "quantity": 10}],
        },
    }
    persistence.save_workflow(wf_id, state, [])
    persistence.save_workflow(wf_id, state, [])

    after = sum(r["available_qty"] for r in persistence.get_inventory_for_product(prod_id))
    assert before - after == 10


def test_receive_purchase_order_is_concurrent_safe():
    po_id = f"po-race-{uuid.uuid4().hex[:8]}"
    prod_id = "30000000-0000-0000-0000-000000000006"
    wh_id = "10000000-0000-0000-0000-000000000001"
    before = sum(r["available_qty"] for r in persistence.get_inventory_for_product(prod_id))

    persistence.save_purchase_order({
        "po_id": po_id,
        "supplier_id": "sup00000-0000-0000-0000-000000000001",
        "supplier_name": "Apex Microelectronics Inc.",
        "product_id": prod_id,
        "product_name": "Stainless Steel Valve Assembly",
        "sku": "MECH-003",
        "warehouse_id": wh_id,
        "warehouse_name": "Newark Distribution Center",
        "quantity": 25,
        "unit_cost": 500.0,
        "total_cost": 12500.0,
        "lead_time_days": 4,
        "status": "in_transit",
    })

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: persistence.receive_purchase_order(po_id), range(4)))

    successes = [r for r in results if r and not r.get("already_received")]
    duplicates = [r for r in results if r and r.get("already_received")]
    assert len(successes) == 1
    assert len(duplicates) == 3

    after = sum(r["available_qty"] for r in persistence.get_inventory_for_product(prod_id))
    assert after - before == 25


@pytest.mark.asyncio
async def test_auth_inactive_user_and_viewer_rbac_and_production_reads():
    persistence.save_user({
        "username": "disabled_op",
        "password_hash": hash_password("Secret123!"),
        "role": "operator",
        "full_name": "Disabled Operator",
        "is_active": False,
    })
    disabled_token = _create_access_token({"sub": "disabled_op", "role": "operator"})
    viewer_token = _create_access_token({"sub": "viewer", "role": "viewer"})
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res_login = await ac.post(
            "/api/v1/auth/token",
            data={"username": "disabled_op", "password": "Secret123!"},
        )
        assert res_login.status_code == 401

        res_me = await ac.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {disabled_token}"},
        )
        assert res_me.status_code == 401

        assert (await ac.post(
            "/api/v1/orders",
            headers=viewer_headers,
            json={"customer_id": "50000000-0000-0000-0000-000000000001", "items": [{"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 1}]},
        )).status_code == 403

        assert (await ac.post(
            "/api/v1/workflows/config",
            headers=viewer_headers,
            json={"delay_seconds": 0.0},
        )).status_code == 403

        with patch.object(settings, "ENVIRONMENT", "production"):
            assert (await ac.get("/api/v1/orders")).status_code == 401
            assert (await ac.get("/api/v1/analytics/dashboard")).status_code == 401
            assert (await ac.post("/api/v1/workflows/config", json={"delay_seconds": 0.0})).status_code == 401
            assert (await ac.get("/health")).status_code == 200


@pytest.mark.asyncio
async def test_ip_rate_limit_blocks_username_rotation():
    _FAILED_LOGIN_ATTEMPTS.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        for i in range(settings.LOGIN_RATE_LIMIT_PER_MINUTE * 4):
            r = await ac.post(
                "/api/v1/auth/token",
                data={"username": f"rotating_user_{i}", "password": "bad"},
            )
            assert r.status_code == 401

        blocked = await ac.post(
            "/api/v1/auth/token",
            data={"username": "rotating_user_final", "password": "bad"},
        )
        assert blocked.status_code == 429
    _FAILED_LOGIN_ATTEMPTS.clear()


@pytest.mark.asyncio
async def test_unknown_event_type_marked_recorded_not_remediated():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.post(
            "/api/v1/events",
            json={"event_type": "UnregisteredCustomSignal", "source_agent": "test", "payload": {}, "delay_seconds": 0.0},
        )
        assert res.status_code == 202
        data = res.json()
        assert data["status"] == "recorded"
        assert data["remediation_status"] == "recorded"
        assert data["subscribers"] == []


@pytest.mark.asyncio
async def test_trace_compacts_blackboard_history():
    trace: list[dict] = []
    cust_id = uuid.UUID("50000000-0000-0000-0000-000000000001")
    items = [{"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 2}]
    standby = create_standby_session(customer_id=cust_id, items=items)

    async def _factory():
        return standby

    compiled = compile_workflow(session_factory=_factory, trace_collector=trace, delay_seconds=0.0)
    await compiled.ainvoke(
        {
            "workflow_id": str(uuid.uuid4()),
            "correlation_id": str(uuid.uuid4()),
            "workflow_status": "received",
            "active_agents": [],
            "event_history": [],
            "decisions": [],
            "errors": [],
            "messages": [],
            "retries": {},
            "blackboard": {},
            "order": {"customer_id": str(cust_id), "items": items},
        },
        config={"configurable": {"thread_id": str(uuid.uuid4())}},
    )
    assert len(trace) > 0
    for step in trace:
        bb_out = step["output"].get("blackboard")
        if bb_out:
            for topic_summary in bb_out.values():
                assert isinstance(topic_summary, dict)
                assert "entries" in topic_summary

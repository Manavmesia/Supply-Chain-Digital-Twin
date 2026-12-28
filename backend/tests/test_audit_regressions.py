"""Regression tests for the security and data-integrity fixes from the codebase audit."""

import os
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.business.sustainability import SustainabilityAgent
from app.agents.coordination.ceo import CEOAgent
from app.agents.operational.supplier import SupplierAgent
from app.api.v1 import simulate
from app.core import persistence
from app.core.standby_session import StandbySupplier, StandbySupplierProduct
from app.main import app


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_invalid_token_is_rejected_even_in_development():
    async with _client() as client:
        response = await client.get("/api/v1/orders", headers={"Authorization": "Bearer not-a-token"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_untrusted_origin_is_not_echoed():
    async with _client() as client:
        response = await client.get("/", headers={"Origin": "http://localhost.example.com"})
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.asyncio
async def test_simulation_leaves_business_records_untouched():
    """A what-if run must not issue purchase orders, write reports or reserve stock."""

    def snapshot():
        return (
            len(persistence.list_purchase_orders(limit=1000)),
            persistence.list_reports(limit=1)[1],
            persistence.get_inventory_summary(),
        )

    before = snapshot()
    scenario = simulate.SimulationScenario(
        scenario_type="bulk_order",
        customer_id="50000000-0000-0000-0000-000000000001",
        items=[{"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 100_000}],
    )
    await simulate._run_simulation("audit-dry-run", scenario)

    assert snapshot() == before
    assert persistence.DRY_RUN.get() is False


def test_sqlite_connection_is_closed_after_use():
    with persistence._get_connection() as conn:
        conn.execute("SELECT 1")
    with pytest.raises(Exception, match="closed"):
        conn.execute("SELECT 1")


@pytest.mark.asyncio
async def test_model_cannot_approve_what_the_approval_rules_escalate(monkeypatch):
    """An AI answer may be stricter than the written rules, never looser."""

    async def approve_everything(self, **kwargs):
        approval = kwargs["schema"](
            approved=True,
            approval_tier="auto",
            requires_human_approval=False,
            workflow_status="completed",
            rationale="looks fine",
        )
        return approval, "llm_groq"

    monkeypatch.setattr(CEOAgent, "decide_with_llm", approve_everything)
    result = await CEOAgent(session=None)._execute({"order": {"order_id": "o-1", "total_amount": "600000"}})

    assert result["requires_human_approval"] is True
    assert result["workflow_status"] == "escalated"
    assert result["order"]["status"] == "pending"


@pytest.mark.asyncio
async def test_missing_supplier_keeps_earlier_events():
    """A product with no supplier must not discard what was recorded for earlier products."""
    found, missing = MagicMock(), MagicMock()
    supplier = StandbySupplier()
    found.all.return_value = [(StandbySupplierProduct(supplier.supplier_id, uuid.uuid4()), supplier)]
    missing.all.return_value = []
    session = AsyncMock()
    session.add = MagicMock()
    session.execute = AsyncMock(side_effect=[found, missing])
    state = {
        "order": {"order_id": "o-1", "items": []},
        "warehouse": {"warehouse_id": "10000000-0000-0000-0000-000000000001"},
        "replenishment_requests": [
            {"product_id": "30000000-0000-0000-0000-000000000001", "quantity": 10},
            {"product_id": "30000000-0000-0000-0000-000000000002", "quantity": 10},
        ],
    }

    token = persistence.DRY_RUN.set(True)
    try:
        result = await SupplierAgent(session=session)._execute(state)
    finally:
        persistence.DRY_RUN.reset(token)

    events = [e["event_type"] for e in result["event_history"]]
    assert events[0] == "SupplierSelected"
    assert events[-1] == "SupplierUnavailable"


@pytest.mark.asyncio
async def test_ocean_freight_is_not_costed_as_road():
    result = await SustainabilityAgent(session=AsyncMock(add=MagicMock()))._execute(
        {"order": {"items": [{"quantity": 10}]}, "shipment": {"freight_mode": "ocean"}}
    )
    assert result["sustainability"]["freight_mode"] == "sea"


@pytest.mark.parametrize(("environment", "expected"), [("production", "0"), ("development", "4")])
def test_demo_accounts_are_seeded_only_in_development(tmp_path, environment, expected):
    env = {
        **os.environ,
        "ENVIRONMENT": environment,
        "SECRET_KEY": "test-only-secret-key-of-sufficient-length-0123",
        "DIGITAL_TWIN_STORAGE_DIR": str(tmp_path),
    }
    script = "from app.core import persistence as p\np.init_db()\nprint(len(p._get_connection().execute('SELECT 1 FROM users').fetchall()))"
    output = subprocess.run(
        [sys.executable, "-c", script], env=env, cwd=Path(__file__).parents[1],
        capture_output=True, text=True, check=True,
    ).stdout
    assert output.strip().splitlines()[-1] == expected

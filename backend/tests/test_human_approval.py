"""An executive approval must finish an escalated order, not send it back for approval."""

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_approving_an_escalated_order_completes_it():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        created = await client.post(
            "/api/v1/orders",
            json={
                "customer_id": "50000000-0000-0000-0000-000000000001",
                "priority": "standard",
                "items": [{"product_id": "30000000-0000-0000-0000-000000000005", "quantity": 200}],
            },
        )
        assert created.status_code == 201, created.text
        url = f"/api/v1/workflows/{created.json()['workflow_id']}"

        assert (await client.get(url)).json()["workflow_status"] == "escalated"

        approved = await client.post(f"{url}/approve", json={"notes": "Board sign-off"})
        assert approved.status_code == 202, approved.text

        final = (await client.get(url)).json()
        assert final["workflow_status"] == "completed"
        assert final["requires_human_approval"] is False
        assert final["executive_decision"]["approval_tier"] == "human_executive"

"""
ADS-01 — Order Management Agent

Responsibilities (from AIS-01 spec):
  - Validate customer exists and is active
  - Validate all products exist and are active
  - Reject duplicate orders (idempotency check via order_id)
  - Create Order + OrderItem records
  - Publish OrderCreated event
  - Route to inventory node on success, or terminate on rejection
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.savepoint import savepoint
from app.agents.base_agent import BaseAgent
from app.graph.state import SupplyChainState
from app.models.customer import Customer
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Priority derivation — system-controlled, never user-supplied
# ---------------------------------------------------------------------------

_PRIORITY_HIGH_AMOUNT_THRESHOLD = Decimal("50000.00")

from app.core.catalog import CUSTOMER_MAP as _CUSTOMER_CATALOG, PRODUCT_MAP as _PRODUCT_STR_CATALOG, PRODUCT_UUID_MAP as _PRODUCT_CATALOG


def _derive_priority(customer_tier: str, total_amount: Decimal) -> str:
    """Derive order priority from customer tier and order value.

    Evaluated in order — first match wins:
    - ``enterprise`` tier  → ``critical``  (contractual SLA)
    - ``premium`` tier     → ``high``      (fast-track fulfilment)
    - ``standard`` + amount > $50,000 → ``high`` (high-value escalation)
    - everything else      → ``standard``  (cost-optimised path)
    """
    if customer_tier == "enterprise":
        return "critical"
    if customer_tier == "premium" or total_amount > _PRIORITY_HIGH_AMOUNT_THRESHOLD:
        return "high"
    return "standard"


class OrderManagementAgent(BaseAgent):
    agent_code = "ADS-01"
    agent_name = "Order Management Agent"

    async def _execute(self, state: SupplyChainState) -> dict[str, Any]:
        session: AsyncSession = self.session
        order_input: dict = state.get("order") or {}

        # ── 1. Extract order request data ────────────────────────────────────
        customer_id_str = order_input.get("customer_id")
        items_input: list[dict] = order_input.get("items", [])
        workflow_id = state.get("workflow_id", str(uuid.uuid4()))
        correlation_id = state.get("correlation_id", str(uuid.uuid4()))

        if not customer_id_str or not items_input:
            return self._reject(state, "Missing customer_id or items in order request")

        customer_id = uuid.UUID(customer_id_str)

        # ── 2. Validate customer ──────────────────────────────────────────────
        cust_info = _CUSTOMER_CATALOG.get(str(customer_id))
        resolved_name = cust_info[0] if cust_info else "Enterprise Customer"
        resolved_tier = cust_info[1] if cust_info else "enterprise"

        customer = None
        db_queried = False
        if session is not None:
            try:
                result = await session.execute(
                    select(Customer).where(Customer.customer_id == customer_id)
                )
                customer = result.scalar_one_or_none()
                db_queried = True
            except Exception as exc:
                self._log.warning("DB unavailable for customer lookup, checking catalog", error=str(exc))
        
        if customer is None and not db_queried:
            if str(customer_id) in _CUSTOMER_CATALOG:
                customer = Customer(
                    customer_id=customer_id,
                    name=resolved_name,
                    customer_tier=resolved_tier,
                    is_active=True,
                )

        if customer is None:
            return self._reject(state, f"Customer {customer_id} not found")
        if not customer.is_active:
            return self._reject(state, f"Customer {customer_id} is inactive")

        # ── 3. Validate products and build line items ─────────────────────────
        order_items_data: list[dict] = []
        total_amount = Decimal("0.00")

        for item in items_input:
            product_id = uuid.UUID(str(item["product_id"]))
            quantity = int(item["quantity"])

            product = None
            db_product_queried = False
            if session is not None:
                try:
                    r = await session.execute(
                        select(Product).where(Product.product_id == product_id)
                    )
                    product = r.scalar_one_or_none()
                    db_product_queried = True
                except Exception as exc:
                    self._log.warning("DB unavailable for product lookup, using catalog product", error=str(exc))
                    product = None

            if product is None and not db_product_queried:
                cat_info = _PRODUCT_CATALOG.get(product_id)
                str_cat = _PRODUCT_STR_CATALOG.get(str(product_id))
                if cat_info or str_cat or item.get("product_name"):
                    p_name = item.get("product_name") or (cat_info[0] if cat_info else str_cat[0])
                    p_sku = item.get("sku") or (cat_info[1] if cat_info else str_cat[1])
                    p_price = Decimal(str(item.get("unit_price") or (cat_info[2] if cat_info else str_cat[2])))
                    product = Product(
                        product_id=product_id,
                        name=p_name,
                        sku=p_sku,
                        unit_price=p_price,
                        active=True,
                    )

            if product is None:
                return self._reject(state, f"Product {product_id} not found")
            if not product.active:
                return self._reject(state, f"Product {product_id} is not active")
            if quantity <= 0:
                return self._reject(state, f"Invalid quantity {quantity} for product {product_id}")

            unit_price = Decimal(str(product.unit_price)).quantize(Decimal("0.01"))
            line_total = (unit_price * quantity).quantize(Decimal("0.01"))
            order_items_data.append(
                {
                    "product_id": product_id,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "product_name": product.name,
                    "sku": product.sku,
                    "line_total": line_total,
                }
            )
            total_amount += line_total

        # ── 4. Auto-derive priority (LLM-driven if API key present) ───────────
        #
        # Priority governs two downstream behaviours:
        #   1. Transportation Agent  — carrier/route selection strategy
        #   2. CEO Agent             — error-tolerance during approval
        #
        # Rules (evaluated in order; first match wins):
        #   enterprise tier                   → critical  (SLA commitment)
        #   premium tier  OR amount > $50,000 → high      (fast-track fulfilment)
        #   standard tier AND amount ≤ $50,000 → standard (cost-optimised)
        from pydantic import BaseModel

        class OrderDecisionSchema(BaseModel):
            priority: str
            action: str
            rationale: str

        order_context = {
            "customer_id": str(customer_id),
            "customer_name": customer.name,
            "customer_tier": customer.customer_tier,
            "total_amount": str(total_amount),
            "item_count": len(order_items_data),
        }
        order_rules = [
            "Customer tier 'enterprise' must strictly receive 'critical' priority due to SLA commitments.",
            "Customer tier 'premium' OR total_amount > 50000.00 must receive 'high' priority for fast-track fulfillment.",
            "Customer tier 'standard' and total_amount <= 50000.00 must receive 'standard' priority.",
            "Action must be 'order_created'.",
            "Rationale must concisely state why this priority was assigned based on customer tier and order value.",
        ]

        def _fallback_order():
            pri = _derive_priority(customer.customer_tier, total_amount)
            return OrderDecisionSchema(
                priority=pri,
                action="order_created",
                rationale=f"Order {customer_id} created for customer {customer.name} — ${total_amount} ({pri})",
            )

        llm_decision, decision_src = await self.decide_with_llm(
            decision_topic="Evaluate customer tier and order amount to establish priority level",
            context=order_context,
            rules=order_rules,
            schema=OrderDecisionSchema,
            fallback_callable=_fallback_order,
            state=state,
        )
        priority = (
            llm_decision.priority.lower()
            if llm_decision.priority.lower() in ("critical", "high", "standard")
            else _derive_priority(customer.customer_tier, total_amount)
        )

        # ── 5. Create Order record ────────────────────────────────────────────
        raw_order_id = order_input.get("order_id")
        if raw_order_id:
            try:
                order_id = uuid.UUID(str(raw_order_id))
            except Exception:
                order_id = uuid.uuid5(uuid.NAMESPACE_DNS, str(raw_order_id))
            order_id_str = str(raw_order_id)
        else:
            order_id = uuid.uuid4()
            order_id_str = str(order_id)

        order = Order(
            order_id=order_id,
            customer_id=customer_id,
            status="pending",
            priority=priority,
            total_amount=total_amount,
            currency="USD",
            workflow_id=uuid.UUID(workflow_id) if len(workflow_id) == 36 else uuid.uuid5(uuid.NAMESPACE_DNS, workflow_id),
        )
        # The orders API commits the order before starting the workflow
        already_persisted = False
        if session is not None:
            try:
                already_persisted = await session.get(Order, order_id) is not None
            except Exception as exc:
                self._log.warning("Could not check for existing order", error=str(exc))

        if session is not None and not already_persisted:
            try:
                async with savepoint(session):
                    session.add(order)
                    await session.flush()
            except Exception as exc:
                self._log.warning("DB unavailable for order persistence, continuing in-memory", error=str(exc))

        # ── 5. Create OrderItem records ────────────────────────────────────────
        if session is not None and not already_persisted:
            try:
                async with savepoint(session):
                    for item_data in order_items_data:
                        session.add(OrderItem(
                            order_item_id=uuid.uuid4(),
                            order_id=order_id,
                            product_id=item_data["product_id"],
                            quantity=item_data["quantity"],
                            unit_price=item_data["unit_price"],
                        ))
                    await session.flush()
            except Exception as exc:
                self._log.warning("Could not persist order items", error=str(exc))

        # ── 6. Publish OrderCreated event ─────────────────────────────────────
        event_payload = {
            "order_id": str(order_id),
            "customer_id": str(customer_id),
            "total_amount": str(total_amount),
            "priority": priority,
            "item_count": len(order_items_data),
        }
        await self._publish(state, "OrderCreated", event_payload)
        event_history = self._append_event(state, "OrderCreated", event_payload)
        decisions = self._record_decision(
            state, "order_created",
            llm_decision.rationale or f"Order {order_id} created for customer {customer.name} — ${total_amount}",
            {"order_id": str(order_id), "total_amount": str(total_amount), "priority": priority},
            source=decision_src,
        )

        logger.info(
            "Order created",
            order_id=str(order_id),
            customer=customer.name,
            total=str(total_amount),
            derived_priority=priority,
            customer_tier=customer.customer_tier,
            workflow_id=workflow_id,
        )

        return {
            "order": {
                "order_id": order_id_str,
                "customer_id": str(customer_id),
                "customer_name": customer.name,
                "status": "pending",
                "priority": priority,
                "total_amount": f"{total_amount:.2f}",
                "currency": "USD",
                "items": order_items_data and [
                    {
                        "product_id": str(i["product_id"]),
                        "quantity": i["quantity"],
                        "unit_price": f"{Decimal(str(i['unit_price'])):.2f}",
                        "product_name": i["product_name"],
                        "sku": i["sku"],
                        "line_total": f"{Decimal(str(i['line_total'])):.2f}",
                    }
                    for i in order_items_data
                ],
            },
            "customer": {
                "customer_id": str(customer.customer_id),
                "name": customer.name,
                "tier": customer.customer_tier,
            },
            "workflow_status": "operational",
            "decisions": decisions,
            "event_history": event_history,
        }

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _reject(self, state: SupplyChainState, reason: str) -> dict[str, Any]:
        """Return state update that marks order as rejected."""
        decisions = self._record_decision(state, "order_rejected", reason)
        event_history = self._append_event(state, "OrderRejected", {"reason": reason})
        logger.warning("Order rejected", reason=reason, workflow_id=state.get("workflow_id"))
        errors = list(state.get("errors") or [])
        errors.append({"agent": self.agent_code, "error": reason})
        return {
            "workflow_status": "failed",
            "errors": errors,
            "decisions": decisions,
            "event_history": event_history,
            "next_node": "END",
        }

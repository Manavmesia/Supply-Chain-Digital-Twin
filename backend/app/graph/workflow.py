"""
Supply Chain LangGraph Workflow

Assembles the StateGraph for Phase 5 — Decentralized Peer-to-Peer Multi-Agent Loop.

Graph topology:
    START
      → order_management (intake)
           ↓
      → demand_forecast (loop start)
      → inventory
      → warehouse / supplier
      → transportation
      → sustainability
      → quality_assurance
      → finance
      → pricing
      → risk
      → procurement_strategy
      → planner
      → negotiation
           ↓
      → consensus_checker (evaluates blackboard consensus/objections)
           ↓ (if contested & loop_count < 3)  → loops back to demand_forecast
           ↓ (if consensus reached or limit)   → customer_service
      → customer_service
      → manufacturing (remanufacture if QA/Planner triggered)
      → reporting (audit)
      → END
"""

from __future__ import annotations

from typing import Any
from datetime import datetime, timezone

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.business.demand_forecast import DemandForecastAgent
from app.agents.business.finance import FinanceAgent
from app.agents.business.pricing import PricingAgent
from app.agents.business.procurement_strategy import ProcurementStrategyAgent
from app.agents.business.quality_assurance import QualityAssuranceAgent
from app.agents.business.risk import RiskAgent
from app.agents.business.sustainability import SustainabilityAgent
from app.agents.coordination.ceo import CEOAgent
from app.agents.coordination.negotiation import NegotiationAgent
from app.agents.coordination.planner import PlannerAgent
from app.agents.coordination.reporting import ReportingAgent
from app.agents.operational.customer_service import CustomerServiceAgent
from app.agents.operational.inventory import InventoryAgent
from app.agents.operational.manufacturing import ManufacturingAgent
from app.agents.operational.order_management import OrderManagementAgent
from app.agents.operational.supplier import SupplierAgent
from app.agents.operational.transportation import TransportationAgent
from app.agents.operational.warehouse import WarehouseAgent
from app.core.execution_config import get_agent_delay
from app.graph.state import SupplyChainState, BlackboardEntry


# ---------------------------------------------------------------------------
# Node factory — creates a bound async callable for each agent
# ---------------------------------------------------------------------------

def _make_node(
    agent_cls,
    session_factory=None,
    publisher=None,
    trace_collector=None,
    delay_seconds: float | None = None,
    on_step_update=None,
):
    """
    Return an async function that:
      1. Creates a new agent instance (with session + publisher injected)
      2. Invokes on_step_update callback (if provided) and injects visual delay
      3. Calls agent.run(state)
      4. Records input snapshot + output diff in trace_collector (if provided)
      5. Returns the partial state update
    """
    import asyncio
    import time
    from datetime import datetime, timezone

    _SKIP_KEYS = {"messages"}
    _TRUNCATE_KEYS = {"event_history", "active_agents", "decisions", "errors"}
    _TRUNCATE_N = 3

    def _summarize_blackboard(bb: dict) -> dict:
        summary = {}
        for topic, entries in bb.items():
            if isinstance(entries, list) and entries:
                latest = entries[-1]
                summary[topic] = {
                    "entries": len(entries),
                    "agent_id": latest.get("agent_id"),
                    "status": latest.get("status"),
                    "confidence": latest.get("confidence"),
                    "rationale": latest.get("rationale"),
                }
        return summary

    def _snapshot(state: dict) -> dict:
        snap = {}
        for k, v in state.items():
            if k in _SKIP_KEYS:
                continue
            if k == "blackboard" and isinstance(v, dict):
                snap[k] = _summarize_blackboard(v)
            elif k in _TRUNCATE_KEYS and isinstance(v, list):
                snap[k] = v[-_TRUNCATE_N:] if v else []
                snap[k + "__total"] = len(v)
            else:
                snap[k] = v
        return snap

    async def node_fn(state: SupplyChainState) -> dict[str, Any]:
        # Determine delay for visual pacing
        effective_delay = delay_seconds if delay_seconds is not None else get_agent_delay()

        # Step start notification
        if on_step_update:
            try:
                await on_step_update(
                    agent_code=agent_cls.agent_code,
                    agent_name=agent_cls.agent_name,
                    status="running",
                    state=state,
                )
            except Exception:
                pass

        if effective_delay > 0:
            await asyncio.sleep(effective_delay)

        t_start = time.perf_counter()
        started_at = datetime.now(tz=timezone.utc).isoformat()

        input_snapshot = _snapshot(dict(state))

        session = await session_factory() if session_factory else None
        agent = agent_cls(session=session, publisher=publisher)
        output = await agent.run(state)

        duration_ms = round((time.perf_counter() - t_start) * 1000, 1)
        finished_at = datetime.now(tz=timezone.utc).isoformat()

        trace_entry = {
            "agent_code": agent_cls.agent_code,
            "agent_name": agent_cls.agent_name,
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_ms": duration_ms,
            "status": "failed" if output.get("workflow_status") == "failed" else "completed",
            "input": input_snapshot,
            "output": _snapshot(output),
            "decision": next(
                (d for d in reversed(output.get("decisions") or [])
                 if d.get("agent") == agent_cls.agent_code),
                None,
            ),
            "events_published": [
                e for e in (output.get("event_history") or [])
                 if e.get("source_agent") == agent_cls.agent_code
            ],
        }

        if trace_collector is not None:
            trace_collector.append(trace_entry)

        # Step complete notification
        if on_step_update:
            try:
                await on_step_update(
                    agent_code=agent_cls.agent_code,
                    agent_name=agent_cls.agent_name,
                    status="completed",
                    state={**state, **output},
                    trace_entry=trace_entry,
                )
            except Exception:
                pass

        return output

    node_fn.__name__ = agent_cls.agent_code
    return node_fn


# ---------------------------------------------------------------------------
# Decentralized Loop & Consensus Checker
# ---------------------------------------------------------------------------

async def consensus_checker(state: SupplyChainState) -> dict[str, Any]:
    """
    Evaluates the Blackboard status:
      - Validates consensus across active blackboard topics.
      - If active contested constraints exist, marks for executive sign-off and proceeds
        cleanly to customer service and CEO governance without redundant full-pipeline restarts.
      - Otherwise, commits clean consensus.
    """
    blackboard = state.get("blackboard") or {}

    has_contested = False
    contested_topics = []
    for topic, entries in blackboard.items():
        active_entries = [e for e in entries if e.get("status") in ("proposed", "contested", "accepted")]
        if active_entries and active_entries[-1].get("status") == "contested":
            has_contested = True
            contested_topics.append(topic)

    if has_contested:
        return {
            "workflow_status": "escalated",
            "requires_human_approval": True,
            "next_node": "customer_service",
            "contested_topics": contested_topics,
        }

    return {
        "workflow_status": "completed",
        "next_node": "customer_service",
    }


def route_after_consensus_checker(state: SupplyChainState) -> str:
    """Return the designated next node based on consensus checker result."""
    return state.get("next_node") or "customer_service"


# ---------------------------------------------------------------------------
# Existing Routing helpers
# ---------------------------------------------------------------------------

def route_after_inventory(state: SupplyChainState) -> str:
    next_node = state.get("next_node")
    if next_node in ("supplier", "warehouse"):
        return next_node
    inventory = state.get("inventory") or {}
    for _, data in inventory.items():
        if isinstance(data, dict) and data.get("status") in ("out_of_stock", "critical"):
            return "supplier"
    return "warehouse"


def route_after_order_management(state: SupplyChainState) -> str:
    if state.get("workflow_status") == "failed":
        return END
    return "demand_forecast"


def route_after_supplier(state: SupplyChainState) -> str:
    supplier_state = state.get("supplier") or {}
    if supplier_state.get("purchase_orders"):
        return "procurement_strategy"
    next_node = state.get("next_node")
    if next_node in ("procurement_strategy", "warehouse", "transportation"):
        return next_node
    return "transportation"


def route_after_negotiation(state: SupplyChainState) -> str:
    next_node = state.get("next_node")
    if next_node in ("warehouse", "transportation"):
        return next_node
    active = state.get("active_agents") or []
    if "ADS-04" in active:
        return "transportation"
    return "warehouse"


def route_after_finance(state: SupplyChainState) -> str:
    next_node = state.get("next_node")
    if next_node in ("pricing", "risk"):
        return next_node
    finance_state = state.get("finance") or {}
    margin_pct = float(finance_state.get("gross_margin_pct", 25.0))
    event_history = state.get("event_history") or []
    has_spike = any(e.get("event_type") == "DemandSpikeDetected" for e in event_history)
    forecast_state = state.get("forecast") or {}
    has_promo = any(
        isinstance(f, dict) and float(f.get("promo_multiplier", 1.0)) > 1.05
        for f in forecast_state.values()
    )
    if margin_pct < 15.0 or finance_state.get("approval_status") == "denied" or has_spike or has_promo:
        return "pricing"
    return "risk"


def route_after_risk(state: SupplyChainState) -> str:
    next_node = state.get("next_node")
    if next_node in ("planner", "consensus_checker"):
        return next_node
    risk_state = state.get("risk") or {}
    quality_state = state.get("quality") or {}
    risk_score = float(risk_state.get("score", 0.0))
    quality_failed = not quality_state.get("all_passed", True)
    if risk_score >= 70.0 or quality_failed:
        return "planner"
    return "consensus_checker"


def route_after_customer_service(state: SupplyChainState) -> str:
    planning = state.get("planning") or {}
    if planning.get("remanufacture_required"):
        return "manufacturing"
    return "legacy_ceo_compat"


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

def build_workflow(
    session_factory=None,
    publisher=None,
    trace_collector=None,
    delay_seconds: float | None = None,
    on_step_update=None,
) -> StateGraph:
    """Assemble and compile the LangGraph StateGraph."""
    graph = StateGraph(SupplyChainState)

    def _node(cls):
        return _make_node(
            cls,
            session_factory=session_factory,
            publisher=publisher,
            trace_collector=trace_collector,
            delay_seconds=delay_seconds,
            on_step_update=on_step_update,
        )

    # ── Operational Nodes ─────────────────────────────────────────────────────
    graph.add_node("order_management", _node(OrderManagementAgent))
    graph.add_node("inventory",        _node(InventoryAgent))
    graph.add_node("warehouse",        _node(WarehouseAgent))
    graph.add_node("supplier",         _node(SupplierAgent))
    graph.add_node("transportation",   _node(TransportationAgent))
    graph.add_node("manufacturing",    _node(ManufacturingAgent))
    graph.add_node("customer_service", _node(CustomerServiceAgent))
    graph.add_node("legacy_ceo_compat", _node(CEOAgent))

    # ── BI Nodes ─────────────────────────────────────────────────────────────
    graph.add_node("demand_forecast",      _node(DemandForecastAgent))
    graph.add_node("sustainability",       _node(SustainabilityAgent))
    graph.add_node("quality_assurance",    _node(QualityAssuranceAgent))
    graph.add_node("finance",              _node(FinanceAgent))
    graph.add_node("pricing",              _node(PricingAgent))
    graph.add_node("risk",                 _node(RiskAgent))
    graph.add_node("procurement_strategy", _node(ProcurementStrategyAgent))
    graph.add_node("planner",              _node(PlannerAgent))
    graph.add_node("negotiation",          _node(NegotiationAgent))

    # ── Coordination & Consensus ──────────────────────────────────────────────
    graph.add_node("consensus_checker", consensus_checker)
    graph.add_node("reporting",         _node(ReportingAgent))

    # ── Flow connections ────────────────--------------------------------──────
    graph.add_edge(START, "order_management")

    graph.add_conditional_edges(
        "order_management",
        route_after_order_management,
        {"demand_forecast": "demand_forecast", END: END},
    )

    graph.add_edge("demand_forecast", "inventory")

    graph.add_conditional_edges(
        "inventory",
        route_after_inventory,
        {"warehouse": "warehouse", "supplier": "supplier"},
    )

    graph.add_edge("warehouse", "transportation")

    # Sourcing path: supplier -> procurement_strategy -> negotiation -> warehouse/transportation
    graph.add_conditional_edges(
        "supplier",
        route_after_supplier,
        {
            "procurement_strategy": "procurement_strategy",
            "warehouse": "warehouse",
            "transportation": "transportation",
        },
    )
    graph.add_edge("procurement_strategy", "negotiation")
    graph.add_conditional_edges(
        "negotiation",
        route_after_negotiation,
        {"warehouse": "warehouse", "transportation": "transportation"},
    )

    # In-stock path / Sourcing handoff to Logistics
    graph.add_edge("transportation",       "sustainability")
    graph.add_edge("sustainability",       "quality_assurance")
    graph.add_edge("quality_assurance",    "finance")

    # Dynamic Pricing branch
    graph.add_conditional_edges(
        "finance",
        route_after_finance,
        {"pricing": "pricing", "risk": "risk"},
    )
    graph.add_edge("pricing", "risk")

    # Dynamic Planning branch
    graph.add_conditional_edges(
        "risk",
        route_after_risk,
        {"planner": "planner", "consensus_checker": "consensus_checker"},
    )
    graph.add_edge("planner", "consensus_checker")

    # Consensus evaluator conditional edge
    graph.add_conditional_edges(
        "consensus_checker",
        route_after_consensus_checker,
        {"demand_forecast": "demand_forecast", "customer_service": "customer_service"},
    )

    graph.add_conditional_edges(
        "customer_service",
        route_after_customer_service,
        {"legacy_ceo_compat": "legacy_ceo_compat", "manufacturing": "manufacturing"},
    )

    graph.add_edge("manufacturing", "legacy_ceo_compat")
    graph.add_edge("legacy_ceo_compat", "reporting")
    graph.add_edge("reporting", END)

    return graph


def compile_workflow(
    session_factory=None,
    publisher=None,
    trace_collector=None,
    delay_seconds: float | None = None,
    on_step_update=None,
):
    """Build and compile the workflow graph with in-memory checkpointing."""
    graph = build_workflow(
        session_factory=session_factory,
        publisher=publisher,
        trace_collector=trace_collector,
        delay_seconds=delay_seconds,
        on_step_update=on_step_update,
    )
    checkpointer = MemorySaver()
    return graph.compile(checkpointer=checkpointer)

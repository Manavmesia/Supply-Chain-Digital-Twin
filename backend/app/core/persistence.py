"""Persistent local storage engine for Supply Chain Digital Twin.

Provides SQLite-backed persistence so workflows, simulations, orders, and
events survive server reloads, worker restarts, and browser page refreshes.
Maintains live database tables for customers, products, warehouses, inventory,
suppliers, carriers, routes, orders, order items, workflows, and events.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# Storage directory in backend/.storage (overridable via DIGITAL_TWIN_STORAGE_DIR for isolated tests)
STORAGE_DIR = Path(
    os.environ.get("DIGITAL_TWIN_STORAGE_DIR")
    or (Path(__file__).resolve().parent.parent.parent / ".storage")
)
DB_PATH = STORAGE_DIR / "digital_twin.db"


def _get_connection() -> sqlite3.Connection:
    """Acquire a thread-safe connection to the SQLite persistent database."""
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


from app.core.catalog import (
    BASELINE_CARRIERS as _BASELINE_CARRIERS,
    BASELINE_CUSTOMERS as _BASELINE_CUSTOMERS,
    BASELINE_INVENTORY as _BASELINE_INVENTORY,
    BASELINE_ORDERS as _BASELINE_ORDERS,
    BASELINE_PRODUCTS as _BASELINE_PRODUCTS,
    BASELINE_PURCHASE_ORDERS as _BASELINE_PURCHASE_ORDERS,
    BASELINE_REPORTS as _BASELINE_REPORTS,
    BASELINE_ROUTES as _BASELINE_ROUTES,
    BASELINE_SHIPMENTS as _BASELINE_SHIPMENTS,
    BASELINE_SUPPLIERS as _BASELINE_SUPPLIERS,
    BASELINE_WAREHOUSES as _BASELINE_WAREHOUSES,
)


def init_db() -> None:
    """Initialize SQLite database tables and seed baseline data if empty."""
    with _get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS workflows (
                workflow_id TEXT PRIMARY KEY,
                correlation_id TEXT,
                status TEXT,
                state_json TEXT,
                trace_json TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS simulations (
                simulation_id TEXT PRIMARY KEY,
                scenario_type TEXT,
                status TEXT,
                description TEXT,
                data_json TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT,
                source_agent TEXT,
                workflow_id TEXT,
                payload_json TEXT,
                timestamp TEXT,
                status TEXT
            );

            CREATE TABLE IF NOT EXISTS customers (
                customer_id TEXT PRIMARY KEY,
                name TEXT,
                customer_tier TEXT,
                email TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS products (
                product_id TEXT PRIMARY KEY,
                sku TEXT UNIQUE,
                name TEXT,
                category TEXT,
                subcategory TEXT,
                unit_price REAL,
                weight_kg REAL,
                volume_m3 REAL,
                active INTEGER DEFAULT 1,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS warehouses (
                warehouse_id TEXT PRIMARY KEY,
                name TEXT,
                city TEXT,
                country TEXT,
                capacity_units INTEGER,
                current_load INTEGER,
                status TEXT
            );

            CREATE TABLE IF NOT EXISTS inventory (
                inventory_id TEXT PRIMARY KEY,
                product_id TEXT,
                warehouse_id TEXT,
                available_qty INTEGER,
                reserved_qty INTEGER,
                safety_stock INTEGER,
                reorder_point INTEGER,
                status TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS suppliers (
                supplier_id TEXT PRIMARY KEY,
                name TEXT,
                country TEXT,
                lead_time_days INTEGER,
                reliability_score REAL,
                rating REAL,
                status TEXT
            );

            CREATE TABLE IF NOT EXISTS carriers (
                carrier_id TEXT PRIMARY KEY,
                name TEXT,
                code TEXT,
                modes_json TEXT,
                reliability_score REAL,
                status TEXT
            );

            CREATE TABLE IF NOT EXISTS transportation_routes (
                route_id TEXT PRIMARY KEY,
                carrier_id TEXT,
                origin_location TEXT,
                destination TEXT,
                freight_mode TEXT,
                transit_days INTEGER,
                base_cost REAL,
                is_active INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_id TEXT,
                customer_name TEXT,
                status TEXT,
                priority TEXT,
                total_amount TEXT,
                currency TEXT,
                workflow_id TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS order_items (
                order_item_id TEXT PRIMARY KEY,
                order_id TEXT,
                product_id TEXT,
                sku TEXT,
                product_name TEXT,
                quantity INTEGER,
                unit_price REAL,
                line_total REAL
            );

            CREATE TABLE IF NOT EXISTS reports (
                report_id TEXT PRIMARY KEY,
                report_type TEXT,
                title TEXT,
                status TEXT,
                workflow_id TEXT,
                generated_by_agent TEXT,
                created_at TEXT,
                payload_json TEXT
            );

            CREATE TABLE IF NOT EXISTS purchase_orders (
                po_id TEXT PRIMARY KEY,
                supplier_id TEXT,
                supplier_name TEXT,
                product_id TEXT,
                product_name TEXT,
                sku TEXT,
                warehouse_id TEXT,
                warehouse_name TEXT,
                quantity INTEGER,
                unit_cost REAL,
                total_cost REAL,
                lead_time_days INTEGER,
                status TEXT DEFAULT 'in_transit',
                workflow_id TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS shipments (
                shipment_id TEXT PRIMARY KEY,
                order_id TEXT,
                warehouse_id TEXT,
                carrier TEXT,
                carrier_tracking_id TEXT,
                route TEXT,
                freight_mode TEXT,
                origin TEXT,
                destination TEXT,
                eta TEXT,
                actual_delivery TEXT,
                status TEXT DEFAULT 'pending',
                delay_reason TEXT,
                current_location TEXT,
                carrier_id TEXT,
                workflow_id TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password_hash TEXT,
                role TEXT,
                full_name TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS fulfilled_orders (
                order_id TEXT PRIMARY KEY,
                fulfilled_at TEXT
            );
            """
        )

        now_iso = datetime.now(timezone.utc).isoformat()

        # Seed users if empty
        if conn.execute("SELECT COUNT(*) as count FROM users").fetchone()["count"] == 0:
            import hashlib
            def _h(pwd: str) -> str:
                salt = b"\x10\x20\x30\x40\x50\x60\x70\x80\x90\xa0\xb0\xc0\xd0\xe0\xf0\x00"
                dk = hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"), salt, 100_000)
                return f"{salt.hex()}:{dk.hex()}"

            conn.executemany(
                "INSERT OR IGNORE INTO users (username, password_hash, role, full_name, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                [
                    ("admin", _h("admin123"), "admin", "System Administrator", now_iso),
                    ("operator", _h("operator123"), "operator", "Supply Chain Operator", now_iso),
                    ("analyst", _h("analyst123"), "analyst", "Supply Chain Analyst", now_iso),
                    ("viewer", _h("viewer123"), "viewer", "Dashboard Viewer", now_iso),
                ],
            )

        # Seed customers if empty
        if conn.execute("SELECT COUNT(*) as count FROM customers").fetchone()["count"] == 0:
            conn.executemany(
                "INSERT OR IGNORE INTO customers (customer_id, name, customer_tier, email, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                [(c[0], c[1], c[2], c[3], now_iso) for c in _BASELINE_CUSTOMERS],
            )

        # Seed products if empty
        if conn.execute("SELECT COUNT(*) as count FROM products").fetchone()["count"] == 0:
            conn.executemany(
                "INSERT OR IGNORE INTO products (product_id, sku, name, category, subcategory, unit_price, weight_kg, volume_m3, active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                [(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], now_iso) for p in _BASELINE_PRODUCTS],
            )

        # Seed warehouses if empty
        if conn.execute("SELECT COUNT(*) as count FROM warehouses").fetchone()["count"] == 0:
            conn.executemany(
                "INSERT OR IGNORE INTO warehouses (warehouse_id, name, city, country, capacity_units, current_load, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                _BASELINE_WAREHOUSES,
            )

        # Seed inventory if empty
        if conn.execute("SELECT COUNT(*) as count FROM inventory").fetchone()["count"] == 0:
            conn.executemany(
                """
                INSERT OR IGNORE INTO inventory (
                    inventory_id, product_id, warehouse_id, available_qty, reserved_qty,
                    safety_stock, reorder_point, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [(i[0], i[1], i[2], i[3], i[4], i[5], i[6], i[7], now_iso) for i in _BASELINE_INVENTORY],
            )

        # Seed suppliers if empty
        if conn.execute("SELECT COUNT(*) as count FROM suppliers").fetchone()["count"] == 0:
            conn.executemany(
                "INSERT OR IGNORE INTO suppliers (supplier_id, name, country, lead_time_days, reliability_score, rating, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                _BASELINE_SUPPLIERS,
            )

        # Seed/update carriers
        conn.executemany(
            "INSERT OR REPLACE INTO carriers (carrier_id, name, code, modes_json, reliability_score, status) VALUES (?, ?, ?, ?, ?, ?)",
            _BASELINE_CARRIERS,
        )

        # Seed/update routes
        conn.executemany(
            "INSERT OR REPLACE INTO transportation_routes (route_id, carrier_id, origin_location, destination, freight_mode, transit_days, base_cost, is_active) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            _BASELINE_ROUTES,
        )

        # Seed baseline orders if table is empty
        cur = conn.execute("SELECT COUNT(*) as count FROM orders")
        if cur.fetchone()["count"] == 0:
            conn.executemany(
                """
                INSERT OR IGNORE INTO orders (
                    order_id, customer_id, customer_name, status, priority,
                    total_amount, currency, workflow_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _BASELINE_ORDERS,
            )

        # Seed baseline events if empty
        cur = conn.execute("SELECT COUNT(*) as count FROM events")
        if cur.fetchone()["count"] == 0:
            conn.execute(
                """
                INSERT OR IGNORE INTO events (
                    event_id, event_type, source_agent, workflow_id,
                    payload_json, timestamp, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    "SystemInitialized",
                    "system",
                    None,
                    json.dumps({"message": "Digital Twin persistent engine active"}),
                    now_iso,
                    "completed",
                ),
            )

        # Seed baseline reports if empty
        cur = conn.execute("SELECT COUNT(*) as count FROM reports")
        if cur.fetchone()["count"] == 0:
            for rep in _BASELINE_REPORTS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO reports (
                        report_id, report_type, title, status, workflow_id,
                        generated_by_agent, created_at, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rep["report_id"],
                        rep["report_type"],
                        rep["title"],
                        rep["status"],
                        rep.get("workflow_id"),
                        rep.get("generated_by_agent", "ADS-18"),
                        rep.get("created_at", now_iso),
                        json.dumps(rep.get("payload_summary", {})),
                    ),
                )

        # Seed baseline purchase orders if empty
        cur = conn.execute("SELECT COUNT(*) as count FROM purchase_orders")
        if cur.fetchone()["count"] == 0:
            conn.executemany(
                """
                INSERT OR IGNORE INTO purchase_orders (
                    po_id, supplier_id, supplier_name, product_id, product_name,
                    sku, warehouse_id, warehouse_name, quantity, unit_cost,
                    total_cost, lead_time_days, status, workflow_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _BASELINE_PURCHASE_ORDERS,
            )

        # Seed baseline shipments if empty
        cur = conn.execute("SELECT COUNT(*) as count FROM shipments")
        if cur.fetchone()["count"] == 0:
            conn.executemany(
                """
                INSERT OR IGNORE INTO shipments (
                    shipment_id, order_id, warehouse_id, carrier, carrier_tracking_id,
                    route, freight_mode, origin, destination, eta, actual_delivery,
                    status, delay_reason, current_location, carrier_id, workflow_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7], s[8], s[9],
                        s[10], s[11], s[12], s[13], s[14], s[15], s[16], s[16],
                    )
                    for s in _BASELINE_SHIPMENTS
                ],
            )


# Initialize DB immediately on module import
init_db()


# ── Inventory Live Persistence ────────────────────────────────────────────────

def list_inventory(
    skip: int = 0,
    limit: int = 50,
    low_stock_only: bool = False,
) -> dict[str, Any]:
    """Retrieve live inventory levels joined with product and warehouse records."""
    with _get_connection() as conn:
        where_clause = "WHERE (i.available_qty - i.reserved_qty) < i.safety_stock" if low_stock_only else ""

        count_sql = f"SELECT COUNT(*) as total FROM inventory i {where_clause}"
        total = conn.execute(count_sql).fetchone()["total"]

        sql = f"""
            SELECT 
                i.inventory_id,
                i.product_id,
                COALESCE(p.name, 'Industrial Sensor Module') as product_name,
                COALESCE(p.sku, 'ELEC-001') as sku,
                i.warehouse_id,
                COALESCE(w.name, 'Distribution Center') as warehouse_name,
                COALESCE(w.city, 'Newark') as warehouse_city,
                i.available_qty,
                i.reserved_qty,
                (i.available_qty - i.reserved_qty) as net_available,
                i.safety_stock,
                i.reorder_point,
                CASE
                    WHEN (i.available_qty - i.reserved_qty) <= 0 THEN 'critical'
                    WHEN (i.available_qty - i.reserved_qty) < i.safety_stock THEN 'low'
                    ELSE 'ok'
                END as derived_status
            FROM inventory i
            LEFT JOIN products p ON i.product_id = p.product_id
            LEFT JOIN warehouses w ON i.warehouse_id = w.warehouse_id
            {where_clause}
            ORDER BY i.product_id, i.warehouse_id
            LIMIT ? OFFSET ?
        """
        rows = conn.execute(sql, (limit, skip)).fetchall()

        items = [
            {
                "inventory_id": r["inventory_id"],
                "product_id": r["product_id"],
                "product_name": r["product_name"],
                "sku": r["sku"],
                "warehouse_id": r["warehouse_id"],
                "warehouse_name": r["warehouse_name"],
                "warehouse_city": r["warehouse_city"],
                "available_qty": int(r["available_qty"]),
                "reserved_qty": int(r["reserved_qty"]),
                "net_available": int(r["net_available"]),
                "safety_stock": int(r["safety_stock"]),
                "reorder_point": int(r["reorder_point"]) if r["reorder_point"] is not None else None,
                "status": r["derived_status"],
            }
            for r in rows
        ]

        low_count_sql = """
            SELECT COUNT(*) as cnt 
            FROM inventory 
            WHERE (available_qty - reserved_qty) < safety_stock
        """
        low_count = conn.execute(low_count_sql).fetchone()["cnt"]

        return {
            "items": items,
            "total": total,
            "skip": skip,
            "limit": limit,
            "low_stock_count": low_count,
        }


def get_inventory_summary() -> dict[str, Any]:
    """Calculate exact aggregate inventory metrics directly from live SQLite database."""
    with _get_connection() as conn:
        row = conn.execute(
            """
            SELECT 
                COUNT(*) as total_records,
                COALESCE(SUM(available_qty), 0) as total_available,
                COALESCE(SUM(reserved_qty), 0) as total_reserved,
                COUNT(CASE WHEN (available_qty - reserved_qty) < safety_stock AND (available_qty - reserved_qty) > 0 THEN 1 END) as low_stock_count,
                COUNT(CASE WHEN (available_qty - reserved_qty) <= 0 THEN 1 END) as out_of_stock_count
            FROM inventory
            """
        ).fetchone()

        total_records = int(row["total_records"])
        total_available = int(row["total_available"])
        total_reserved = int(row["total_reserved"])
        net_available = total_available - total_reserved
        low_stock = int(row["low_stock_count"])
        out_of_stock = int(row["out_of_stock_count"])
        fill_rate = round(100.0 * (1 - out_of_stock / max(total_records, 1)), 1)

        return {
            "total_sku_locations": total_records,
            "total_available_units": total_available,
            "total_reserved_units": total_reserved,
            "net_available_units": net_available,
            "low_stock_locations": low_stock,
            "out_of_stock_locations": out_of_stock,
            "fill_rate_pct": fill_rate,
        }


def get_inventory_for_product(product_id: str) -> list[dict[str, Any]]:
    """Fetch live inventory records for a specific product."""
    with _get_connection() as conn:
        rows = conn.execute(
            """
            SELECT 
                i.inventory_id,
                i.product_id,
                COALESCE(p.name, 'Product') as product_name,
                COALESCE(p.sku, 'SKU') as sku,
                i.warehouse_id,
                COALESCE(w.name, 'Warehouse') as warehouse_name,
                COALESCE(w.city, '') as warehouse_city,
                i.available_qty,
                i.reserved_qty,
                (i.available_qty - i.reserved_qty) as net_available,
                i.safety_stock,
                i.reorder_point,
                CASE
                    WHEN (i.available_qty - i.reserved_qty) <= 0 THEN 'critical'
                    WHEN (i.available_qty - i.reserved_qty) < i.safety_stock THEN 'low'
                    ELSE 'ok'
                END as status
            FROM inventory i
            LEFT JOIN products p ON i.product_id = p.product_id
            LEFT JOIN warehouses w ON i.warehouse_id = w.warehouse_id
            WHERE i.product_id = ?
            """,
            (product_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_inventory_for_warehouse(warehouse_id: str) -> list[dict[str, Any]]:
    """Fetch live inventory records for a specific warehouse."""
    with _get_connection() as conn:
        rows = conn.execute(
            """
            SELECT 
                i.inventory_id,
                i.product_id,
                COALESCE(p.name, 'Product') as product_name,
                COALESCE(p.sku, 'SKU') as sku,
                i.warehouse_id,
                COALESCE(w.name, 'Warehouse') as warehouse_name,
                COALESCE(w.city, '') as warehouse_city,
                i.available_qty,
                i.reserved_qty,
                (i.available_qty - i.reserved_qty) as net_available,
                i.safety_stock,
                i.reorder_point,
                CASE
                    WHEN (i.available_qty - i.reserved_qty) <= 0 THEN 'critical'
                    WHEN (i.available_qty - i.reserved_qty) < i.safety_stock THEN 'low'
                    ELSE 'ok'
                END as status
            FROM inventory i
            LEFT JOIN products p ON i.product_id = p.product_id
            LEFT JOIN warehouses w ON i.warehouse_id = w.warehouse_id
            WHERE i.warehouse_id = ?
            """,
            (warehouse_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def reserve_inventory_units(
    product_id: str,
    quantity: int,
    warehouse_id: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> bool:
    """Reserve required units in live inventory table when an order is placed."""
    if int(quantity) <= 0:
        return False
    now_iso = datetime.now(timezone.utc).isoformat()
    if conn is not None:
        return _do_reserve(conn, product_id, quantity, warehouse_id, now_iso)
    with _get_connection() as c:
        return _do_reserve(c, product_id, quantity, warehouse_id, now_iso)


def _do_reserve(
    conn: sqlite3.Connection,
    product_id: str,
    quantity: int,
    warehouse_id: str | None,
    now_iso: str,
) -> bool:
    if warehouse_id:
        row = conn.execute(
            "SELECT inventory_id, available_qty, reserved_qty, safety_stock FROM inventory WHERE product_id = ? AND warehouse_id = ?",
            (product_id, warehouse_id),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT inventory_id, available_qty, reserved_qty, safety_stock 
            FROM inventory 
            WHERE product_id = ? AND (available_qty - reserved_qty) >= ?
            ORDER BY (available_qty - reserved_qty) DESC
            LIMIT 1
            """,
            (product_id, quantity),
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT inventory_id, available_qty, reserved_qty, safety_stock FROM inventory WHERE product_id = ? LIMIT 1",
                (product_id,),
            ).fetchone()

    if row:
        inv_id = row["inventory_id"]
        new_reserved = int(row["reserved_qty"]) + int(quantity)
        net = int(row["available_qty"]) - new_reserved
        st = "critical" if net <= 0 else ("low" if net < int(row["safety_stock"]) else "ok")
        conn.execute(
            """
            UPDATE inventory 
            SET reserved_qty = ?, status = ?, updated_at = ?
            WHERE inventory_id = ?
            """,
            (new_reserved, st, now_iso, inv_id),
        )
        return True
    return False


def fulfill_inventory_units(
    product_id: str,
    quantity: int,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Commit and deduct fulfilled units from live available and reserved stock."""
    if int(quantity) <= 0:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    if conn is not None:
        _do_fulfill(conn, product_id, quantity, now_iso)
    else:
        with _get_connection() as c:
            _do_fulfill(c, product_id, quantity, now_iso)


def _do_fulfill(
    conn: sqlite3.Connection,
    product_id: str,
    quantity: int,
    now_iso: str,
) -> None:
    row = conn.execute(
        """
        SELECT inventory_id, available_qty, reserved_qty, safety_stock 
        FROM inventory 
        WHERE product_id = ? AND reserved_qty >= ?
        LIMIT 1
        """,
        (product_id, quantity),
    ).fetchone()

    if not row:
        row = conn.execute(
            "SELECT inventory_id, available_qty, reserved_qty, safety_stock FROM inventory WHERE product_id = ? LIMIT 1",
            (product_id,),
        ).fetchone()

    if row:
        inv_id = row["inventory_id"]
        new_avail = max(0, int(row["available_qty"]) - int(quantity))
        new_res = max(0, int(row["reserved_qty"]) - int(quantity))
        net = new_avail - new_res
        st = "critical" if net <= 0 else ("low" if net < int(row["safety_stock"]) else "ok")
        conn.execute(
            """
            UPDATE inventory 
            SET available_qty = ?, reserved_qty = ?, status = ?, updated_at = ?
            WHERE inventory_id = ?
            """,
            (new_avail, new_res, st, now_iso, inv_id),
        )


# ── Workflow Persistence ───────────────────────────────────────────────────────

def save_workflow(
    workflow_id: str,
    state: dict[str, Any],
    trace: list[dict[str, Any]] | None = None,
) -> None:
    """Save or update workflow state and execution trace in persistent storage."""
    now_iso = datetime.now(timezone.utc).isoformat()
    status_val = str(state.get("workflow_status") or "running")
    correlation_id = str(state.get("correlation_id") or "")
    state_str = json.dumps(state, default=str)

    order = state.get("order") if isinstance(state.get("order"), dict) else None
    items = (order.get("items") or []) if order else []

    with _get_connection() as conn:
        if trace is not None:
            trace_str = json.dumps(trace, default=str)
            conn.execute(
                """
                INSERT INTO workflows (workflow_id, correlation_id, status, state_json, trace_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    status = excluded.status,
                    state_json = excluded.state_json,
                    trace_json = excluded.trace_json,
                    updated_at = excluded.updated_at
                """,
                (workflow_id, correlation_id, status_val, state_str, trace_str, now_iso, now_iso),
            )
        else:
            conn.execute(
                """
                INSERT INTO workflows (workflow_id, correlation_id, status, state_json, trace_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, '[]', ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    status = excluded.status,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (workflow_id, correlation_id, status_val, state_str, now_iso, now_iso),
            )

        # If order exists in state, persist to orders and order_items tables
        if order and order.get("order_id"):
            ord_id = str(order.get("order_id"))
            calc_tot = sum(
                float(it.get("line_total") or (float(it.get("unit_price") or 150) * float(it.get("quantity") or 1)))
                for it in items
            )
            raw_tot = order.get("total_amount")
            final_total_amt = f"{float(raw_tot):.2f}" if raw_tot is not None and float(raw_tot) > 0 else (f"{calc_tot:.2f}" if calc_tot > 0 else "0.00")
            derived_status = str(order.get("status") or ("delivered" if status_val == "completed" else "in_transit"))
            derived_priority = str(order.get("priority") or "standard")
            cust_name = state.get("customer", {}).get("name") if isinstance(state.get("customer"), dict) else "Enterprise Customer"

            conn.execute(
                """
                INSERT INTO orders (order_id, customer_id, customer_name, status, priority, total_amount, currency, workflow_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    status = excluded.status,
                    priority = excluded.priority,
                    total_amount = excluded.total_amount
                """,
                (
                    ord_id,
                    str(order.get("customer_id") or "00000000-0000-0000-0000-000000000001"),
                    cust_name,
                    derived_status,
                    derived_priority,
                    final_total_amt,
                    str(order.get("currency") or "USD"),
                    workflow_id,
                    now_iso,
                ),
            )

            # Persist line items
            for idx, item in enumerate(items):
                item_id = item.get("order_item_id") or f"item-{ord_id[:8]}-{idx+1}"
                p_id = str(item.get("product_id") or "30000000-0000-0000-0000-000000000001")
                sku = str(item.get("sku") or "ELEC-001")
                p_name = str(item.get("product_name") or "Industrial Sensor Module")
                qty = int(item.get("quantity") or 1)
                u_price = float(item.get("unit_price") or 150.0)
                l_tot = float(item.get("line_total") or (u_price * qty))
                conn.execute(
                    """
                    INSERT OR REPLACE INTO order_items (
                        order_item_id, order_id, product_id, sku, product_name, quantity, unit_price, line_total
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (item_id, ord_id, p_id, sku, p_name, qty, u_price, l_tot),
                )

        # Live inventory updates when order transitions (idempotent per order_id)
        if order and items and order.get("order_id") and (status_val == "completed" or order.get("status") == "delivered"):
            cur_fulfilled = conn.execute(
                "INSERT OR IGNORE INTO fulfilled_orders (order_id, fulfilled_at) VALUES (?, ?)",
                (str(order.get("order_id")), now_iso),
            )
            if cur_fulfilled.rowcount > 0:
                for item in items:
                    p_id = str(item.get("product_id"))
                    qty = int(item.get("quantity") or 1)
                    fulfill_inventory_units(p_id, qty, conn=conn)

        # Persist event history if present
        events = state.get("event_history")
        if events and isinstance(events, list):
            for ev in events:
                if isinstance(ev, dict):
                    ev_type = ev.get("event_type") or "WorkflowEvent"
                    ev_src = ev.get("source_agent") or "system"
                    ev_payload = json.dumps(ev.get("payload") or {}, default=str)
                    ev_ts = ev.get("timestamp") or now_iso
                    ev_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{workflow_id}:{ev_type}:{ev_ts}"))
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO events (
                            event_id, event_type, source_agent, workflow_id,
                            payload_json, timestamp, status
                        ) VALUES (?, ?, ?, ?, ?, ?, 'completed')
                        """,
                        (ev_id, ev_type, ev_src, workflow_id, ev_payload, ev_ts),
                    )


def get_workflow(workflow_id: str) -> dict[str, Any] | None:
    """Retrieve workflow state from persistent database."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT state_json FROM workflows WHERE workflow_id = ?",
            (workflow_id,),
        ).fetchone()
        if row and row["state_json"]:
            try:
                state = json.loads(row["state_json"])
                # If linked commercial order exists, synchronize order metadata
                ord_row = conn.execute(
                    "SELECT order_id, customer_id, customer_name, total_amount, priority, status FROM orders WHERE workflow_id = ?",
                    (workflow_id,)
                ).fetchone()
                if ord_row:
                    if not isinstance(state.get("order"), dict):
                        state["order"] = {}
                    state["order"]["order_id"] = ord_row["order_id"]
                    state["order"]["customer_id"] = ord_row["customer_id"]
                    state["order"]["customer_name"] = ord_row["customer_name"]
                    state["order"]["total_amount"] = str(ord_row["total_amount"])
                    state["order"]["priority"] = ord_row["priority"]
                    state["order"]["status"] = ord_row["status"]

                    state["customer"] = {
                        "customer_id": ord_row["customer_id"],
                        "name": ord_row["customer_name"],
                        "tier": ord_row["priority"],
                    }

                    items_rows = conn.execute(
                        "SELECT product_id, sku, product_name, quantity, unit_price, line_total FROM order_items WHERE order_id = ?",
                        (ord_row["order_id"],)
                    ).fetchall()
                    if items_rows:
                        state["order"]["items"] = [
                            {
                                "product_id": it["product_id"],
                                "sku": it["sku"],
                                "product_name": it["product_name"],
                                "quantity": it["quantity"],
                                "unit_price": str(it["unit_price"]),
                                "line_total": str(it["line_total"]),
                            }
                            for it in items_rows
                        ]
                return state
            except Exception:
                return None
    return None


def get_workflow_trace(workflow_id: str) -> list[dict[str, Any]]:
    """Retrieve per-agent traces for a workflow from persistent database."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT trace_json FROM workflows WHERE workflow_id = ?",
            (workflow_id,),
        ).fetchone()
        if row and row["trace_json"]:
            try:
                return json.loads(row["trace_json"])
            except Exception:
                return []
    return []


def list_workflows(limit: int = 50) -> list[dict[str, Any]]:
    """List recent workflows with summary metadata."""
    with _get_connection() as conn:
        rows = conn.execute(
            """
            SELECT workflow_id, correlation_id, status, created_at, updated_at, state_json
            FROM workflows
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        items = []
        for r in rows:
            st = {}
            if r["state_json"]:
                try:
                    st = json.loads(r["state_json"])
                except Exception:
                    pass
            order = st.get("order") or {}
            ord_row = conn.execute(
                "SELECT order_id, customer_id, customer_name, total_amount, status FROM orders WHERE workflow_id = ?",
                (r["workflow_id"],)
            ).fetchone()

            resolved_order_id = (ord_row["order_id"] if ord_row else None) or order.get("order_id")
            resolved_customer_id = (ord_row["customer_id"] if ord_row else None) or order.get("customer_id")
            resolved_total = (str(ord_row["total_amount"]) if ord_row else None) or str(order.get("total_amount") or "0.00")
            resolved_status = (ord_row["status"] if ord_row else None) or order.get("status")

            items.append({
                "workflow_id": r["workflow_id"],
                "correlation_id": r["correlation_id"],
                "workflow_status": r["status"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "order_id": resolved_order_id,
                "customer_id": resolved_customer_id,
                "total_amount": resolved_total,
                "order_status": resolved_status,
                "requires_human_approval": bool(st.get("requires_human_approval")),
                "active_agents": st.get("active_agents") or [],
                "event_count": len(st.get("event_history") or []),
                "error_count": len(st.get("errors") or []),
            })
        return items


# ── Simulation Persistence ─────────────────────────────────────────────────────

def save_simulation(simulation_id: str, data: dict[str, Any]) -> None:
    """Save simulation run state and traces to persistent database."""
    now_iso = datetime.now(timezone.utc).isoformat()
    scenario_type = data.get("scenario_type") or "unknown"
    sim_status = data.get("status") or "queued"
    desc = data.get("description") or ""
    data_str = json.dumps(data, default=str)

    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO simulations (simulation_id, scenario_type, status, description, data_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(simulation_id) DO UPDATE SET
                status = excluded.status,
                description = excluded.description,
                data_json = excluded.data_json,
                updated_at = excluded.updated_at
            """,
            (simulation_id, scenario_type, sim_status, desc, data_str, now_iso, now_iso),
        )


def get_simulation(simulation_id: str) -> dict[str, Any] | None:
    """Retrieve simulation run data from persistent database."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT data_json FROM simulations WHERE simulation_id = ?",
            (simulation_id,),
        ).fetchone()
        if row and row["data_json"]:
            try:
                return json.loads(row["data_json"])
            except Exception:
                return None
    return None


def list_simulations(limit: int = 50) -> list[dict[str, Any]]:
    """List recent simulation runs from persistent database."""
    with _get_connection() as conn:
        rows = conn.execute(
            """
            SELECT simulation_id, scenario_type, status, description, updated_at, data_json
            FROM simulations
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        items = []
        for r in rows:
            agents_executed = 0
            if r["data_json"]:
                try:
                    d = json.loads(r["data_json"])
                    agents_executed = d.get("agents_executed", len(d.get("trace", [])))
                except Exception:
                    pass
            items.append({
                "simulation_id": r["simulation_id"],
                "scenario_type": r["scenario_type"],
                "status": r["status"],
                "description": r["description"],
                "agents_executed": agents_executed,
                "updated_at": r["updated_at"],
            })
        return items


# ── Events Persistence ─────────────────────────────────────────────────────────

def save_event(event: dict[str, Any]) -> None:
    """Persist an individual event record."""
    ev_id = str(event.get("event_id") or uuid.uuid4())
    ev_type = str(event.get("event_type") or "GenericEvent")
    src = str(event.get("source_agent") or "system")
    wf_id = event.get("workflow_id")
    
    payload = dict(event.get("payload") or {})
    if "subscribers" in event and "_subscribers" not in payload:
        payload["_subscribers"] = event["subscribers"]
    if "remediation_summary" in event and "_remediation_summary" not in payload:
        payload["_remediation_summary"] = event["remediation_summary"]
    if "autonomous_actions" in event and "_autonomous_actions" not in payload:
        payload["_autonomous_actions"] = event["autonomous_actions"]
    if "remediation_trace" in event and "_remediation_trace" not in payload:
        payload["_remediation_trace"] = event["remediation_trace"]

    payload_str = json.dumps(payload, default=str)
    ts = str(event.get("timestamp") or datetime.now(timezone.utc).isoformat())
    ev_status = str(event.get("status") or "completed")

    with _get_connection() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO events (
                event_id, event_type, source_agent, workflow_id,
                payload_json, timestamp, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (ev_id, ev_type, src, wf_id, payload_str, ts, ev_status),
        )


def list_events(limit: int = 100, event_type: str | None = None) -> list[dict[str, Any]]:
    """Retrieve recent event history from persistent storage."""
    with _get_connection() as conn:
        if event_type:
            rows = conn.execute(
                """
                SELECT event_id, event_type, source_agent, workflow_id, payload_json, timestamp, status
                FROM events
                WHERE event_type = ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (event_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT event_id, event_type, source_agent, workflow_id, payload_json, timestamp, status
                FROM events
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        items = []
        for r in rows:
            payload = {}
            if r["payload_json"]:
                try:
                    payload = json.loads(r["payload_json"])
                except Exception:
                    pass
            subscribers = payload.pop("_subscribers", None)
            remediation_summary = payload.pop("_remediation_summary", None)
            autonomous_actions = payload.pop("_autonomous_actions", None)
            remediation_trace = payload.pop("_remediation_trace", None)
            items.append({
                "event_id": r["event_id"],
                "event_type": r["event_type"],
                "source_agent": r["source_agent"],
                "workflow_id": r["workflow_id"],
                "payload": payload,
                "timestamp": r["timestamp"],
                "status": r["status"],
                "subscribers": subscribers or [],
                "remediation_summary": remediation_summary or "",
                "autonomous_actions": autonomous_actions or [],
                "remediation_trace": remediation_trace or [],
            })
        return items


def get_event(event_id: str) -> dict[str, Any] | None:
    """Retrieve an individual event record with full payload and remediation trace."""
    with _get_connection() as conn:
        r = conn.execute(
            """
            SELECT event_id, event_type, source_agent, workflow_id, payload_json, timestamp, status
            FROM events
            WHERE event_id = ?
            LIMIT 1
            """,
            (event_id,),
        ).fetchone()
        if not r:
            return None
        payload = {}
        if r["payload_json"]:
            try:
                payload = json.loads(r["payload_json"])
            except Exception:
                pass
        subscribers = payload.pop("_subscribers", None)
        remediation_summary = payload.pop("_remediation_summary", None)
        autonomous_actions = payload.pop("_autonomous_actions", None)
        remediation_trace = payload.pop("_remediation_trace", None)
        return {
            "event_id": r["event_id"],
            "event_type": r["event_type"],
            "source_agent": r["source_agent"],
            "workflow_id": r["workflow_id"],
            "payload": payload,
            "timestamp": r["timestamp"],
            "status": r["status"],
            "subscribers": subscribers or [],
            "remediation_summary": remediation_summary or "",
            "autonomous_actions": autonomous_actions or [],
            "remediation_trace": remediation_trace or [],
        }



# ── Orders Persistence ─────────────────────────────────────────────────────────

def save_order(order: dict[str, Any]) -> None:
    """Save an order record to the persistent database."""
    now_iso = datetime.now(timezone.utc).isoformat()
    ord_id = str(order.get("order_id") or uuid.uuid4())
    cust_id = str(order.get("customer_id") or uuid.uuid4())
    cust_name = str(order.get("customer_name") or "Enterprise Client")
    status_val = str(order.get("status") or "pending")
    priority_val = str(order.get("priority") or "standard")
    total_val = str(order.get("total_amount") or "0.00")
    curr_val = str(order.get("currency") or "USD")
    wf_id = order.get("workflow_id")
    created_at_val = str(order.get("created_at") or now_iso)

    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO orders (
                order_id, customer_id, customer_name, status, priority,
                total_amount, currency, workflow_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_id) DO UPDATE SET
                status = excluded.status,
                priority = excluded.priority,
                total_amount = excluded.total_amount
            """,
            (ord_id, cust_id, cust_name, status_val, priority_val, total_val, curr_val, wf_id, created_at_val),
        )


def get_order(order_id: str) -> dict[str, Any] | None:
    """Retrieve full order detail including line items from persistent storage."""
    with _get_connection() as conn:
        row = conn.execute(
            """
            SELECT order_id, customer_id, customer_name, status, priority, total_amount, currency, workflow_id, created_at
            FROM orders
            WHERE order_id = ?
            """,
            (order_id,),
        ).fetchone()
        if not row:
            return None

        # Read line items from order_items table
        items_rows = conn.execute(
            """
            SELECT order_item_id, product_id, sku, product_name, quantity, unit_price, line_total
            FROM order_items
            WHERE order_id = ?
            """,
            (order_id,),
        ).fetchall()

        items = [
            {
                "order_item_id": r["order_item_id"],
                "product_id": r["product_id"],
                "sku": r["sku"],
                "product_name": r["product_name"],
                "quantity": int(r["quantity"]),
                "unit_price": f"{float(r['unit_price']):.2f}",
                "line_total": f"{float(r['line_total']):.2f}",
            }
            for r in items_rows
        ]

        # If order_items table had no rows, recover line items from workflow state
        if not items and row["workflow_id"]:
            wf_row = conn.execute(
                "SELECT state_json FROM workflows WHERE workflow_id = ?",
                (row["workflow_id"],),
            ).fetchone()
            if wf_row and wf_row["state_json"]:
                try:
                    wf_st = json.loads(wf_row["state_json"])
                    raw_items = (wf_st.get("order") or {}).get("items") or []
                    for idx, it in enumerate(raw_items):
                        u_price = float(it.get("unit_price") or 150.0)
                        qty = int(it.get("quantity") or 1)
                        l_total = float(it.get("line_total") or (u_price * qty))
                        items.append({
                            "order_item_id": it.get("order_item_id") or f"item-{row['order_id'][:8]}-{idx+1}",
                            "product_id": it.get("product_id") or "30000000-0000-0000-0000-000000000001",
                            "product_name": it.get("product_name") or "Industrial Sensor Module",
                            "sku": it.get("sku") or "ELEC-001",
                            "quantity": qty,
                            "unit_price": f"{u_price:.2f}",
                            "line_total": f"{l_total:.2f}",
                        })
                except Exception:
                    pass

        # Fallback line item
        if not items:
            tot = float(row["total_amount"] or 0)
            items = [
                {
                    "order_item_id": f"item-{row['order_id'][:8]}-1",
                    "product_id": "30000000-0000-0000-0000-000000000001",
                    "product_name": "Industrial Component System",
                    "sku": "ELEC-001",
                    "quantity": 1,
                    "unit_price": f"{tot:.2f}",
                    "line_total": f"{tot:.2f}",
                }
            ]

        return {
            "order_id": row["order_id"],
            "customer_id": row["customer_id"],
            "customer": {
                "name": row["customer_name"],
                "tier": row["priority"],
                "email": f"contact@{row['customer_name'].lower().replace(' ', '')}.com",
            },
            "status": row["status"],
            "priority": row["priority"],
            "total_amount": row["total_amount"],
            "currency": row["currency"],
            "workflow_id": row["workflow_id"],
            "created_at": row["created_at"],
            "items": items,
        }


def list_orders(
    skip: int = 0,
    limit: int = 50,
    status_filter: str | None = None,
    priority_filter: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """List orders with pagination and filtering from persistent storage."""
    with _get_connection() as conn:
        conditions = []
        params: list[Any] = []
        if status_filter:
            conditions.append("status = ?")
            params.append(status_filter)
        if priority_filter:
            conditions.append("priority = ?")
            params.append(priority_filter)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        count_sql = f"SELECT COUNT(*) as total FROM orders {where_clause}"
        total = conn.execute(count_sql, params).fetchone()["total"]

        sql = f"""
            SELECT order_id, customer_id, customer_name, status, priority, total_amount, currency, workflow_id, created_at
            FROM orders
            {where_clause}
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """
        rows = conn.execute(sql, [*params, limit, skip]).fetchall()

        items = [
            {
                "order_id": r["order_id"],
                "customer_id": r["customer_id"],
                "customer_name": r["customer_name"],
                "status": r["status"],
                "priority": r["priority"],
                "total_amount": r["total_amount"],
                "currency": r["currency"],
                "workflow_id": r["workflow_id"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
        return items, total


def get_dashboard_metrics() -> dict[str, Any]:
    """Aggregate KPIs and recent orders from persistent storage."""
    with _get_connection() as conn:
        orders_rows = conn.execute("SELECT status, total_amount, priority, order_id, created_at FROM orders").fetchall()

        total_orders = len(orders_rows)
        total_revenue = sum(float(r["total_amount"] or 0) for r in orders_rows)
        status_counts: dict[str, int] = {}
        priority_counts: dict[str, int] = {}
        for r in orders_rows:
            st = r["status"]
            status_counts[st] = status_counts.get(st, 0) + 1
            pr = r["priority"] or "standard"
            priority_counts[pr] = priority_counts.get(pr, 0) + 1

        delivered = status_counts.get("delivered", 0)
        fill_rate = round(100.0 * delivered / max(total_orders, 1), 1)

        recent_orders_rows = conn.execute(
            """
            SELECT order_id, status, priority, total_amount, created_at
            FROM orders
            ORDER BY created_at DESC
            LIMIT 10
            """
        ).fetchall()

        recent_orders = [
            {
                "order_id": r["order_id"],
                "status": r["status"],
                "priority": r["priority"],
                "total_amount": r["total_amount"],
                "created_at": r["created_at"],
            }
            for r in recent_orders_rows
        ]

        inv_summary = get_inventory_summary()
        tot_locs = inv_summary["total_sku_locations"]
        l_stock = inv_summary["low_stock_locations"]
        o_stock = inv_summary["out_of_stock_locations"]
        h_stock = max(0, tot_locs - l_stock - o_stock)

        sup_rows = conn.execute("SELECT count(*), AVG(reliability_score) FROM suppliers WHERE status != 'inactive'").fetchone()
        active_sups = sup_rows[0] if sup_rows and sup_rows[0] is not None else 0
        avg_rel = round(float(sup_rows[1] or 0.0), 1) if sup_rows and sup_rows[1] is not None else 0.0

        return {
            "kpis": {
                "total_orders": total_orders,
                "total_revenue": f"{total_revenue:.2f}",
                "delivered_orders": delivered,
                "fill_rate_pct": fill_rate,
                "active_suppliers": active_sups,
                "avg_supplier_reliability": avg_rel,
                "low_stock_alerts": l_stock,
                "out_of_stock_alerts": o_stock,
                "total_inventory_locations": tot_locs,
                "sku_availability_pct": inv_summary["fill_rate_pct"],
                "total_agents": 18,
            },
            "orders_by_status": status_counts,
            "orders_by_priority": priority_counts,
            "recent_orders": recent_orders,
            "inventory_health": {
                "total_locations": tot_locs,
                "low_stock": l_stock,
                "out_of_stock": o_stock,
                "healthy": h_stock,
            },
        }


# ── Reports Live Persistence ──────────────────────────────────────────────────

def save_report(report_dict: dict[str, Any]) -> None:
    """Save or update an immutable executive report record in SQLite."""
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO reports (
                report_id, report_type, title, status, workflow_id,
                generated_by_agent, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(report_dict.get("report_id", uuid.uuid4())),
                str(report_dict.get("report_type", "executive_summary")),
                str(report_dict.get("title", "Autonomous Supply Chain Operational Synthesis")),
                str(report_dict.get("status", "ready")),
                str(report_dict.get("workflow_id")) if report_dict.get("workflow_id") else None,
                str(report_dict.get("generated_by_agent", "ADS-18")),
                str(report_dict.get("created_at") or datetime.now(timezone.utc).isoformat()),
                json.dumps(report_dict.get("payload_summary") or {}),
            ),
        )


def list_reports(
    skip: int = 0,
    limit: int = 50,
    status_filter: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Retrieve historical reports from SQLite ordered by creation time descending."""
    with _get_connection() as conn:
        query = "SELECT * FROM reports"
        count_query = "SELECT COUNT(*) as count FROM reports"
        params: list[Any] = []
        if status_filter:
            query += " WHERE status = ?"
            count_query += " WHERE status = ?"
            params.append(status_filter)

        total = conn.execute(count_query, params).fetchone()["count"]
        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        rows = conn.execute(query, [*params, limit, skip]).fetchall()

        items = []
        for r in rows:
            payload = {}
            if r["payload_json"]:
                try:
                    payload = json.loads(r["payload_json"])
                except Exception:
                    payload = {}
            items.append({
                "report_id": r["report_id"],
                "report_type": r["report_type"],
                "title": r["title"],
                "status": r["status"],
                "workflow_id": r["workflow_id"],
                "generated_by_agent": r["generated_by_agent"],
                "created_at": r["created_at"],
                "payload_summary": payload,
            })
        return items, total


def get_report(report_id: str) -> dict[str, Any] | None:
    """Retrieve a single report by ID from SQLite."""
    with _get_connection() as conn:
        row = conn.execute("SELECT * FROM reports WHERE report_id = ?", (str(report_id),)).fetchone()
        if not row:
            return None
        payload = {}
        if row["payload_json"]:
            try:
                payload = json.loads(row["payload_json"])
            except Exception:
                payload = {}
        return {
            "report_id": row["report_id"],
            "report_type": row["report_type"],
            "title": row["title"],
            "status": row["status"],
            "workflow_id": row["workflow_id"],
            "generated_by_agent": row["generated_by_agent"],
            "created_at": row["created_at"],
            "payload_summary": payload,
        }


# ── Purchase Orders & Autonomous Replenishment ────────────────────────────────

def save_purchase_order(po_dict: dict[str, Any]) -> None:
    """Save or update an autonomous inbound replenishment Purchase Order."""
    now_iso = datetime.now(timezone.utc).isoformat()
    raw_sname = str(po_dict.get("supplier_name", "Primary Supplier"))
    if "Mock" in raw_sname:
        raw_sname = "Global Precision Systems GmbH"
    raw_sid = str(po_dict.get("supplier_id", ""))
    if "Mock" in raw_sid or not raw_sid:
        raw_sid = "33333333-0000-0000-0000-000000000001"
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO purchase_orders (
                po_id, supplier_id, supplier_name, product_id, product_name,
                sku, warehouse_id, warehouse_name, quantity, unit_cost,
                total_cost, lead_time_days, status, workflow_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(po_dict.get("po_id", uuid.uuid4())),
                raw_sid,
                raw_sname,
                str(po_dict.get("product_id", "")),
                str(po_dict.get("product_name", "Component")),
                str(po_dict.get("sku", "SKU-001")),
                str(po_dict.get("warehouse_id", "")),
                str(po_dict.get("warehouse_name", "Main Hub")),
                int(po_dict.get("quantity", 100)),
                float(po_dict.get("unit_cost", 0.0)),
                float(po_dict.get("total_cost", 0.0)),
                int(po_dict.get("lead_time_days", 5)),
                str(po_dict.get("status", "in_transit")),
                str(po_dict.get("workflow_id")) if po_dict.get("workflow_id") else None,
                str(po_dict.get("created_at") or now_iso),
            ),
        )


def list_purchase_orders(
    limit: int = 50,
    status_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve autonomous purchase orders from SQLite ordered by creation time descending."""
    with _get_connection() as conn:
        query = "SELECT * FROM purchase_orders"
        params: list[Any] = []
        if status_filter:
            query += " WHERE status = ?"
            params.append(status_filter)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def replenish_inventory_units(
    product_id: str,
    quantity: int,
    warehouse_id: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> bool:
    """Add procured units back into live warehouse inventory (closes replenishment loop)."""
    if int(quantity) <= 0:
        return False
    now_iso = datetime.now(timezone.utc).isoformat()

    def _do_replenish(c: sqlite3.Connection) -> bool:
        row = None
        if warehouse_id:
            row = c.execute(
                "SELECT inventory_id, available_qty, reserved_qty, safety_stock FROM inventory WHERE product_id = ? AND warehouse_id = ?",
                (product_id, warehouse_id),
            ).fetchone()
        if not row:
            row = c.execute(
                "SELECT inventory_id, available_qty, reserved_qty, safety_stock FROM inventory WHERE product_id = ? LIMIT 1",
                (product_id,),
            ).fetchone()

        if row:
            inv_id = row["inventory_id"]
            new_available = int(row["available_qty"]) + int(quantity)
            net = new_available - int(row["reserved_qty"])
            st = "critical" if net <= 0 else ("low" if net < int(row["safety_stock"]) else "ok")
            c.execute(
                """
                UPDATE inventory 
                SET available_qty = ?, status = ?, updated_at = ?
                WHERE inventory_id = ?
                """,
                (new_available, st, now_iso, inv_id),
            )
            return True
        return False

    if conn is not None:
        return _do_replenish(conn)
    with _get_connection() as c:
        return _do_replenish(c)


def receive_purchase_order(po_id: str) -> dict[str, Any] | None:
    """Mark an inbound purchase order as received and replenish warehouse stock atomically."""
    with _get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM purchase_orders WHERE po_id = ?",
            (po_id,),
        ).fetchone()
        if not row:
            return None
        if row["status"] == "received":
            return {
                "po_id": row["po_id"],
                "status": "received",
                "product_id": row["product_id"],
                "quantity_replenished": 0,
                "warehouse_id": row["warehouse_id"],
                "already_received": True,
            }
        if row["status"] == "cancelled":
            return {
                "po_id": row["po_id"],
                "status": "cancelled",
                "product_id": row["product_id"],
                "quantity_replenished": 0,
                "warehouse_id": row["warehouse_id"],
                "cancelled": True,
            }
        cur = conn.execute(
            "UPDATE purchase_orders SET status = 'received' WHERE po_id = ? AND status != 'received' AND status != 'cancelled'",
            (po_id,),
        )
        if cur.rowcount == 0:
            return {
                "po_id": row["po_id"],
                "status": "received",
                "product_id": row["product_id"],
                "quantity_replenished": 0,
                "warehouse_id": row["warehouse_id"],
                "already_received": True,
            }
        # Mark any active deficit events for this product as remediated
        conn.execute(
            """
            UPDATE events 
            SET status = 'remediated' 
            WHERE event_type IN ('InventoryLow', 'InventoryOutOfStock', 'WarehouseStockout') 
              AND status != 'remediated'
              AND payload_json LIKE ?
            """,
            (f'%"{row["product_id"]}"%',),
        )
        # Add units to inventory inside the same atomic transaction
        replenish_inventory_units(
            product_id=row["product_id"],
            quantity=int(row["quantity"]),
            warehouse_id=row["warehouse_id"],
            conn=conn,
        )
    return {
        "po_id": row["po_id"],
        "status": "received",
        "product_id": row["product_id"],
        "quantity_replenished": row["quantity"],
        "warehouse_id": row["warehouse_id"],
    }


# ── Transportation & Logistics (TMS Shipments) ──────────────────────────────

def save_shipment(shipment: dict[str, Any]) -> str:
    """Save or update a shipment record."""
    now_iso = datetime.now(timezone.utc).isoformat()
    shp_id = str(shipment.get("shipment_id") or f"shp-{uuid.uuid4().hex[:12]}")
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO shipments (
                shipment_id, order_id, warehouse_id, carrier, carrier_tracking_id,
                route, freight_mode, origin, destination, eta, actual_delivery,
                status, delay_reason, current_location, carrier_id, workflow_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(shipment_id) DO UPDATE SET
                carrier = excluded.carrier,
                freight_mode = excluded.freight_mode,
                status = excluded.status,
                delay_reason = excluded.delay_reason,
                current_location = excluded.current_location,
                eta = excluded.eta,
                actual_delivery = excluded.actual_delivery,
                updated_at = excluded.updated_at
            """,
            (
                shp_id,
                str(shipment.get("order_id")) if shipment.get("order_id") else None,
                str(shipment.get("warehouse_id")) if shipment.get("warehouse_id") else None,
                str(shipment.get("carrier", "Global Intermodal Logistics")),
                str(shipment.get("carrier_tracking_id") or f"TRK-{uuid.uuid4().hex[:8].upper()}"),
                str(shipment.get("route", "Direct Route")),
                str(shipment.get("freight_mode", "road")),
                str(shipment.get("origin", "Distribution Center")),
                str(shipment.get("destination", "Customer Destination")),
                str(shipment.get("eta") or now_iso),
                str(shipment.get("actual_delivery")) if shipment.get("actual_delivery") else None,
                str(shipment.get("status", "pending")),
                str(shipment.get("delay_reason")) if shipment.get("delay_reason") else None,
                str(shipment.get("current_location", "Origin Hub")),
                str(shipment.get("carrier_id")) if shipment.get("carrier_id") else None,
                str(shipment.get("workflow_id")) if shipment.get("workflow_id") else None,
                str(shipment.get("created_at") or now_iso),
                now_iso,
            ),
        )
    return shp_id


def list_shipments(
    skip: int = 0,
    limit: int = 50,
    status_filter: str | None = None,
    freight_mode: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Retrieve paginated list of shipments with optional filtering."""
    with _get_connection() as conn:
        base_query = "FROM shipments"
        clauses = []
        params: list[Any] = []
        if status_filter:
            clauses.append("status = ?")
            params.append(status_filter)
        if freight_mode:
            clauses.append("freight_mode = ?")
            params.append(freight_mode)

        if clauses:
            base_query += " WHERE " + " AND ".join(clauses)

        count_sql = f"SELECT COUNT(*) as count {base_query}"
        total = conn.execute(count_sql, params).fetchone()["count"]

        data_sql = f"SELECT * {base_query} ORDER BY created_at DESC LIMIT ? OFFSET ?"
        rows = conn.execute(data_sql, params + [limit, skip]).fetchall()
        return [dict(r) for r in rows], total


def get_shipment(shipment_id: str) -> dict[str, Any] | None:
    """Retrieve shipment details by shipment_id or carrier_tracking_id."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM shipments WHERE shipment_id = ? OR carrier_tracking_id = ?",
            (shipment_id, shipment_id),
        ).fetchone()
        return dict(row) if row else None


def update_shipment_status(
    shipment_id: str,
    status: str,
    current_location: str | None = None,
    delay_reason: str | None = None,
) -> dict[str, Any] | None:
    """Update shipment status, telemetry waypoint, and delay note."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM shipments WHERE shipment_id = ?",
            (shipment_id,),
        ).fetchone()
        if not row:
            return None

        actual_del = now_iso if status == "delivered" else row["actual_delivery"]
        loc = current_location or row["current_location"]
        del_reason = delay_reason if delay_reason is not None else row["delay_reason"]

        conn.execute(
            """
            UPDATE shipments
            SET status = ?, current_location = ?, delay_reason = ?, actual_delivery = ?, updated_at = ?
            WHERE shipment_id = ?
            """,
            (status, loc, del_reason, actual_del, now_iso, shipment_id),
        )

        # Synchronize linked order status when shipment updates
        if row["order_id"] and status in ("delivered", "in_transit", "cancelled"):
            conn.execute(
                "UPDATE orders SET status = ? WHERE order_id = ?",
                (status, row["order_id"]),
            )

        if status == "delivered":
            conn.execute(
                """
                UPDATE events
                SET status = 'remediated'
                WHERE event_type IN ('DeliveryDelayed', 'CarrierDelayed', 'LogisticsDisruption')
                  AND status != 'remediated'
                  AND payload_json LIKE ?
                """,
                (f'%"{shipment_id}"%',),
            )

        updated_row = conn.execute(
            "SELECT * FROM shipments WHERE shipment_id = ?",
            (shipment_id,),
        ).fetchone()
        return dict(updated_row) if updated_row else None


def reroute_shipment(
    shipment_id: str,
    new_mode: str,
    new_carrier: str | None = None,
    reason: str | None = None,
) -> dict[str, Any] | None:
    """Autonomous or manual reroute: shifts shipment freight mode (e.g. road/ocean -> air)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM shipments WHERE shipment_id = ?",
            (shipment_id,),
        ).fetchone()
        if not row:
            return None

        carrier_name = new_carrier or ("Express Air Logistics" if new_mode == "air" else row["carrier"])
        note = f"Rerouted to {new_mode.upper()} via {carrier_name}: {reason or 'Disruption bypass'}"
        conn.execute(
            """
            UPDATE shipments
            SET freight_mode = ?, carrier = ?, delay_reason = ?, status = 'in_transit', updated_at = ?
            WHERE shipment_id = ?
            """,
            (new_mode, carrier_name, note, now_iso, shipment_id),
        )
        conn.execute(
            """
            UPDATE events
            SET status = 'remediated'
            WHERE event_type IN ('DeliveryDelayed', 'CarrierDelayed', 'LogisticsDisruption')
              AND status != 'remediated'
              AND payload_json LIKE ?
            """,
            (f'%"{shipment_id}"%',),
        )
        updated = conn.execute(
            "SELECT * FROM shipments WHERE shipment_id = ?",
            (shipment_id,),
        ).fetchone()
        return dict(updated) if updated else None


def get_shipment_by_order(order_id: str) -> dict[str, Any] | None:
    """Retrieve shipment associated with an order ID."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM shipments WHERE order_id = ? ORDER BY created_at DESC LIMIT 1",
            (order_id,),
        ).fetchone()
        return dict(row) if row else None


# ── Commercial Orders (OMS) ──────────────────────────────────────────────────

def save_order_with_items(
    order_data: dict[str, Any],
    items_data: list[dict[str, Any]],
) -> str:
    """Save commercial order with line items atomically into SQLite."""
    now_iso = datetime.now(timezone.utc).isoformat()
    ord_id = str(order_data.get("order_id") or f"ord-{uuid.uuid4().hex[:12]}")
    cust_id = str(order_data.get("customer_id") or uuid.uuid4())
    cust_name = str(order_data.get("customer_name") or "Enterprise Client")
    st = str(order_data.get("status") or "pending")
    priority = str(order_data.get("priority") or "standard")
    total_val = str(order_data.get("total_amount") or "0.00")
    curr = str(order_data.get("currency") or "USD")
    wf_id = str(order_data.get("workflow_id")) if order_data.get("workflow_id") else None

    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO orders (
                order_id, customer_id, customer_name, status, priority,
                total_amount, currency, workflow_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_id) DO UPDATE SET
                status = excluded.status,
                priority = excluded.priority,
                total_amount = excluded.total_amount,
                workflow_id = excluded.workflow_id
            """,
            (ord_id, cust_id, cust_name, st, priority, total_val, curr, wf_id, now_iso),
        )

        for item in items_data:
            item_id = str(item.get("order_item_id") or f"item-{uuid.uuid4().hex[:8]}")
            conn.execute(
                """
                INSERT OR REPLACE INTO order_items (
                    order_item_id, order_id, product_id, sku, product_name, quantity, unit_price, line_total
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    ord_id,
                    str(item.get("product_id", "")),
                    str(item.get("sku", "SKU")),
                    str(item.get("product_name", "Component")),
                    int(item.get("quantity", 1)),
                    float(item.get("unit_price", 0.0)),
                    float(item.get("line_total", 0.0)),
                ),
            )
    return ord_id


def update_order_status(order_id: str, new_status: str) -> bool:
    """Transition commercial order status (e.g. pending -> processing -> in_transit -> delivered -> cancelled)."""
    with _get_connection() as conn:
        cur = conn.execute(
            "UPDATE orders SET status = ? WHERE order_id = ?",
            (new_status, order_id),
        )
        if new_status in ("delivered", "in_transit", "cancelled"):
            cur_shp = conn.execute(
                "SELECT shipment_id FROM shipments WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            if cur_shp:
                conn.execute(
                    "UPDATE shipments SET status = ? WHERE shipment_id = ?",
                    (new_status, cur_shp["shipment_id"]),
                )
        return cur.rowcount > 0


def list_suppliers(limit: int = 100) -> list[dict[str, Any]]:
    """List all registered suppliers with reliability scores from persistent storage."""
    with _get_connection() as conn:
        rows = conn.execute(
            """
            SELECT supplier_id, name, country, lead_time_days, reliability_score, rating, status
            FROM suppliers
            ORDER BY reliability_score DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_user(username: str) -> dict[str, Any] | None:
    """Retrieve user record from persistent storage."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT username, password_hash, role, full_name, is_active FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        return dict(row) if row else None


def save_user(user_dict: dict[str, Any]) -> None:
    """Save or update user record in persistent storage."""
    with _get_connection() as conn:
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO users (username, password_hash, role, full_name, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                password_hash=excluded.password_hash,
                role=excluded.role,
                full_name=excluded.full_name,
                is_active=excluded.is_active
            """,
            (
                user_dict["username"],
                user_dict["password_hash"],
                user_dict.get("role", "viewer"),
                user_dict.get("full_name", user_dict["username"]),
                1 if user_dict.get("is_active", True) else 0,
                user_dict.get("created_at", now_iso),
            ),
        )


def list_users() -> list[dict[str, Any]]:
    """List all users from persistent storage."""
    with _get_connection() as conn:
        rows = conn.execute("SELECT username, role, full_name, is_active FROM users ORDER BY username").fetchall()
        return [dict(r) for r in rows]


def get_customer(customer_id: str) -> dict[str, Any] | None:
    """Retrieve a customer record by ID from persistent storage."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT customer_id, name, customer_tier, email, is_active FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()
        return dict(row) if row else None


def get_product(product_id: str) -> dict[str, Any] | None:
    """Retrieve a product record by ID from persistent storage."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT product_id, sku, name, category, unit_price, active FROM products WHERE product_id = ?",
            (product_id,),
        ).fetchone()
        return dict(row) if row else None




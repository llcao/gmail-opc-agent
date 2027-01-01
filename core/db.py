"""SQLite state ledger for customers, catalog, orders, tickets, payouts, lotteries, and audit trail."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

from core.config import get_data_dir, now_iso

DEFAULT_DB_PATH = get_data_dir() / "opc.db"

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    primary_email TEXT NOT NULL UNIQUE,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    tier TEXT NOT NULL DEFAULT 'Regular',
    company TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    manual_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS catalog_items (
    item_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'session',
    scheduled_date TEXT NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 20,
    booked_count INTEGER NOT NULL DEFAULT 0,
    price REAL NOT NULL DEFAULT 0.0,
    currency TEXT NOT NULL DEFAULT 'USD',
    status TEXT NOT NULL DEFAULT 'open',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    item_id TEXT NOT NULL REFERENCES catalog_items(item_id),
    scheduled_date TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    status TEXT NOT NULL DEFAULT 'confirmed',
    purchased_at TEXT NOT NULL,
    refund_eligible_until TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL UNIQUE,
    customer_id TEXT REFERENCES customers(customer_id),
    order_id TEXT REFERENCES orders(order_id),
    category TEXT NOT NULL DEFAULT 'inquiry',
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'open',
    subject TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    draft_id TEXT NOT NULL DEFAULT '',
    sla_due_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS service_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    order_id TEXT NOT NULL DEFAULT '',
    ticket_id TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payout_queue (
    payout_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'staged',
    created_at TEXT NOT NULL,
    approved_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS lottery_runs (
    campaign_id TEXT PRIMARY KEY,
    campaign_name TEXT NOT NULL,
    seed TEXT NOT NULL,
    candidate_count INTEGER NOT NULL,
    candidate_snapshot_sha256 TEXT NOT NULL,
    winners_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'committed',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    confirmed INTEGER NOT NULL DEFAULT 1
);
"""


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for key in list(d.keys()):
        if key.endswith("_json") and isinstance(d[key], str):
            base = key[:-5]
            try:
                d[base] = json.loads(d[key])
            except json.JSONDecodeError:
                d[base] = d[key]
    return d


class OPCDatabase:
    """Thin, safe SQLite wrapper for all OPC state and append-only audit logs."""

    def __init__(self, db_path: Path | str | None = None, *, mode: str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else (get_data_dir(mode) / "opc.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def reset(self) -> None:
        if self.db_path.exists():
            self.db_path.unlink()
        self.init_schema()

    # ---- Audit & Service Events ----

    def log_audit(
        self,
        *,
        actor: str,
        action: str,
        target_type: str,
        target_id: str,
        before: Any = None,
        after: Any = None,
        confirmed: bool = True,
        timestamp: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> int:
        ts = timestamp or now_iso()
        params = (
            ts,
            actor,
            action,
            target_type,
            target_id,
            json.dumps(before or {}, ensure_ascii=False),
            json.dumps(after or {}, ensure_ascii=False),
            1 if confirmed else 0,
        )
        sql = (
            "INSERT INTO audit_log (timestamp, actor, action, target_type, target_id, before_json, after_json, confirmed) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        )
        if conn is not None:
            cur = conn.execute(sql, params)
            return int(cur.lastrowid or 0)
        with self.connect() as c:
            cur = c.execute(sql, params)
            return int(cur.lastrowid or 0)

    def add_service_event(
        self,
        *,
        customer_id: str,
        event_type: str,
        summary: str,
        order_id: str = "",
        ticket_id: str = "",
        details: dict[str, Any] | None = None,
        created_at: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> int:
        ts = created_at or now_iso()
        params = (
            customer_id,
            order_id,
            ticket_id,
            event_type,
            summary,
            json.dumps(details or {}, ensure_ascii=False),
            ts,
        )
        sql = (
            "INSERT INTO service_events (customer_id, order_id, ticket_id, event_type, summary, details_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        if conn is not None:
            cur = conn.execute(sql, params)
            return int(cur.lastrowid or 0)
        with self.connect() as c:
            cur = c.execute(sql, params)
            return int(cur.lastrowid or 0)

    # ---- Readers ----

    def get_customer(self, customer_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
            return _row_to_dict(row)

    def list_customers(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM customers ORDER BY tier DESC, name ASC").fetchall()
            return [d for r in rows if (d := _row_to_dict(r)) is not None]

    def get_catalog_item(self, item_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM catalog_items WHERE item_id = ?", (item_id,)).fetchone()
            return _row_to_dict(row)

    def list_catalog_items(self, only_open: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM catalog_items"
        if only_open:
            sql += " WHERE status = 'open'"
        sql += " ORDER BY scheduled_date ASC, item_id ASC"
        with self.connect() as conn:
            rows = conn.execute(sql).fetchall()
            out = []
            for r in rows:
                d = _row_to_dict(r)
                if d:
                    d["spots_remaining"] = max(0, int(d["capacity"]) - int(d["booked_count"]))
                    out.append(d)
            return out

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            return _row_to_dict(row)

    def list_orders(self, customer_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if customer_id:
                rows = conn.execute(
                    "SELECT * FROM orders WHERE customer_id = ? ORDER BY purchased_at DESC", (customer_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM orders ORDER BY purchased_at DESC").fetchall()
            return [d for r in rows if (d := _row_to_dict(r)) is not None]

    def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
            return _row_to_dict(row)

    def get_ticket_by_thread(self, thread_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM tickets WHERE thread_id = ?", (thread_id,)).fetchone()
            return _row_to_dict(row)

    def list_tickets(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tickets WHERE status = ? ORDER BY updated_at DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM tickets ORDER BY updated_at DESC").fetchall()
            return [d for r in rows if (d := _row_to_dict(r)) is not None]

    def list_service_events(self, customer_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if customer_id:
                rows = conn.execute(
                    "SELECT * FROM service_events WHERE customer_id = ? ORDER BY created_at DESC, event_id DESC",
                    (customer_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM service_events ORDER BY created_at DESC, event_id DESC LIMIT 200"
                ).fetchall()
            return [d for r in rows if (d := _row_to_dict(r)) is not None]

    def get_payout_by_order(self, order_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM payout_queue WHERE order_id = ?", (order_id,)).fetchone()
            return _row_to_dict(row)

    def list_payouts(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM payout_queue ORDER BY created_at DESC").fetchall()
            return [d for r in rows if (d := _row_to_dict(r)) is not None]

    def get_lottery_run(self, campaign_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM lottery_runs WHERE campaign_id = ?", (campaign_id,)).fetchone()
            return _row_to_dict(row)

    def list_lottery_runs(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM lottery_runs ORDER BY created_at DESC").fetchall()
            return [d for r in rows if (d := _row_to_dict(r)) is not None]

    def list_audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY log_id DESC LIMIT ?", (limit,)).fetchall()
            return [d for r in rows if (d := _row_to_dict(r)) is not None]

    # ---- Writers (used by seed & two-step confirmed ops) ----

    def upsert_customer(self, customer: dict[str, Any], conn: sqlite3.Connection | None = None) -> None:
        ts = now_iso()
        params = (
            customer["customer_id"],
            customer["name"],
            customer["primary_email"].lower().strip(),
            json.dumps([a.lower().strip() for a in customer.get("aliases", [])], ensure_ascii=False),
            customer.get("tier", "Regular"),
            customer.get("company", ""),
            json.dumps(customer.get("tags", []), ensure_ascii=False),
            customer.get("manual_notes", ""),
            customer.get("created_at", ts),
            customer.get("updated_at", ts),
        )
        sql = """
        INSERT INTO customers (customer_id, name, primary_email, aliases_json, tier, company, tags_json, manual_notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(customer_id) DO UPDATE SET
            name = excluded.name,
            primary_email = excluded.primary_email,
            aliases_json = excluded.aliases_json,
            tier = excluded.tier,
            company = excluded.company,
            tags_json = excluded.tags_json,
            manual_notes = excluded.manual_notes,
            updated_at = excluded.updated_at
        """
        if conn is not None:
            conn.execute(sql, params)
            return
        with self.connect() as c:
            c.execute(sql, params)

    def upsert_catalog_item(self, item: dict[str, Any], conn: sqlite3.Connection | None = None) -> None:
        params = (
            item["item_id"],
            item["title"],
            item.get("item_type", "session"),
            item["scheduled_date"],
            int(item.get("capacity", 20)),
            int(item.get("booked_count", 0)),
            float(item.get("price", 0.0)),
            item.get("currency", "USD"),
            item.get("status", "open"),
            json.dumps(item.get("metadata", {}), ensure_ascii=False),
        )
        sql = """
        INSERT INTO catalog_items (item_id, title, item_type, scheduled_date, capacity, booked_count, price, currency, status, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(item_id) DO UPDATE SET
            title = excluded.title,
            item_type = excluded.item_type,
            scheduled_date = excluded.scheduled_date,
            capacity = excluded.capacity,
            booked_count = excluded.booked_count,
            price = excluded.price,
            currency = excluded.currency,
            status = excluded.status,
            metadata_json = excluded.metadata_json
        """
        if conn is not None:
            conn.execute(sql, params)
            return
        with self.connect() as c:
            c.execute(sql, params)

    def upsert_order(self, order: dict[str, Any], conn: sqlite3.Connection | None = None) -> None:
        params = (
            order["order_id"],
            order["customer_id"],
            order["item_id"],
            order["scheduled_date"],
            float(order["amount"]),
            order.get("currency", "USD"),
            order.get("status", "confirmed"),
            order["purchased_at"],
            order["refund_eligible_until"],
            json.dumps(order.get("metadata", {}), ensure_ascii=False),
        )
        sql = """
        INSERT INTO orders (order_id, customer_id, item_id, scheduled_date, amount, currency, status, purchased_at, refund_eligible_until, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(order_id) DO UPDATE SET
            item_id = excluded.item_id,
            scheduled_date = excluded.scheduled_date,
            amount = excluded.amount,
            status = excluded.status,
            refund_eligible_until = excluded.refund_eligible_until,
            metadata_json = excluded.metadata_json
        """
        if conn is not None:
            conn.execute(sql, params)
            return
        with self.connect() as c:
            c.execute(sql, params)

    def upsert_ticket(self, ticket: dict[str, Any], conn: sqlite3.Connection | None = None) -> None:
        ts = now_iso()
        params = (
            ticket["ticket_id"],
            ticket["thread_id"],
            ticket.get("customer_id"),
            ticket.get("order_id"),
            ticket.get("category", "inquiry"),
            ticket.get("priority", "normal"),
            ticket.get("status", "open"),
            ticket["subject"],
            ticket.get("summary", ""),
            ticket.get("draft_id", ""),
            ticket.get("sla_due_at", ""),
            ticket.get("created_at", ts),
            ticket.get("updated_at", ts),
        )
        sql = """
        INSERT INTO tickets (ticket_id, thread_id, customer_id, order_id, category, priority, status, subject, summary, draft_id, sla_due_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(thread_id) DO UPDATE SET
            customer_id = COALESCE(excluded.customer_id, tickets.customer_id),
            order_id = COALESCE(excluded.order_id, tickets.order_id),
            category = excluded.category,
            priority = excluded.priority,
            status = excluded.status,
            subject = excluded.subject,
            summary = excluded.summary,
            draft_id = CASE WHEN excluded.draft_id != '' THEN excluded.draft_id ELSE tickets.draft_id END,
            sla_due_at = CASE WHEN excluded.sla_due_at != '' THEN excluded.sla_due_at ELSE tickets.sla_due_at END,
            updated_at = excluded.updated_at
        """
        if conn is not None:
            conn.execute(sql, params)
            return
        with self.connect() as c:
            c.execute(sql, params)

    def export_payouts_csv(self, output_path: Path | None = None) -> Path:
        """Export staged/approved reimbursement payouts to CSV for manual owner execution."""
        out = output_path or (self.db_path.parent / "payouts_export.csv")
        payouts = self.list_payouts()
        with out.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["payout_id", "order_id", "customer_id", "amount", "currency", "status", "reason", "created_at"],
            )
            writer.writeheader()
            for p in payouts:
                writer.writerow({k: p.get(k, "") for k in writer.fieldnames})
        return out

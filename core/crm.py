"""Customer 360 CRM engine (entity resolution, manual notes overlay, service timeline & lottery filtering).

Inspired by personal knowledge-graph CRM patterns:
- Multi-email alias resolution (work email + personal Gmail resolve to one customer)
- Owner `manual_notes.json` overlay preserved across database re-seeds
- Deterministic eligibility filtering for verifiable multi-step customer lotteries
"""

from __future__ import annotations

import hashlib
import json
import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from core.config import get_data_dir, now_iso, parse_iso_dt
from core.db import OPCDatabase


def load_manual_notes_overlay(path: Path | None = None, *, mode: str | None = None) -> dict[str, str]:
    p = path or (get_data_dir(mode) / "manual_notes.json")
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_manual_note_overlay(customer_id: str, note: str, path: Path | None = None, *, mode: str | None = None) -> None:
    p = path or (get_data_dir(mode) / "manual_notes.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    notes = load_manual_notes_overlay(p, mode=mode)
    notes[customer_id] = note
    p.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_customer(db: OPCDatabase, identifier: str) -> dict[str, Any] | None:
    """Resolve a customer by customer_id, primary_email, alias email, or name."""
    query = (identifier or "").strip().lower()
    if not query:
        return None

    customers = db.list_customers()
    # 1. Exact ID match
    for c in customers:
        if c["customer_id"].lower() == query:
            return c
    # 2. Exact primary email or alias email match
    for c in customers:
        if c["primary_email"].lower() == query:
            return c
        aliases = [str(a).lower() for a in (c.get("aliases") or [])]
        if query in aliases:
            return c
    # 3. Exact or substring name match
    for c in customers:
        if c["name"].lower() == query:
            return c
    matches = [c for c in customers if query in c["name"].lower() or query in c["primary_email"].lower()]
    return matches[0] if len(matches) == 1 else None


def get_customer_360(db: OPCDatabase, identifier: str, current_time_iso: str | None = None) -> dict[str, Any] | None:
    """Return full 360-degree CRM profile: LTV, orders, open tickets, refund risk & timeline."""
    cust = resolve_customer(db, identifier)
    if not cust:
        return None

    cid = cust["customer_id"]
    orders = db.list_orders(customer_id=cid)
    events = db.list_service_events(customer_id=cid)
    tickets = [t for t in db.list_tickets() if t.get("customer_id") == cid]
    payouts = [p for p in db.list_payouts() if p.get("customer_id") == cid]

    ltv = round(
        sum(float(o["amount"]) for o in orders if o["status"] not in ("refunded", "cancelled")),
        2,
    )
    now_dt = parse_iso_dt(current_time_iso or now_iso())
    cutoff_90d = now_dt - timedelta(days=90)
    refunds_90d = sum(
        1
        for ev in events
        if ev["event_type"] in ("refund_staged", "refunded") and parse_iso_dt(ev["created_at"]) >= cutoff_90d
    )
    lottery_wins = [ev for ev in events if ev["event_type"] == "lottery_won"]

    risk_flags: list[str] = []
    if refunds_90d >= 2:
        risk_flags.append(f"serial_refunder_90d:{refunds_90d}")
    if any(t["status"] == "escalated" for t in tickets):
        risk_flags.append("has_escalated_ticket")
    if any(ev["event_type"] == "prompt_injection_blocked" for ev in events):
        risk_flags.append("security_flagged")

    return {
        "customer_id": cid,
        "name": cust["name"],
        "primary_email": cust["primary_email"],
        "aliases": cust.get("aliases") or [],
        "tier": cust["tier"],
        "company": cust.get("company", ""),
        "tags": cust.get("tags") or [],
        "manual_notes": cust.get("manual_notes", ""),
        "metrics": {
            "ltv_usd": ltv,
            "order_count": len(orders),
            "open_ticket_count": sum(1 for t in tickets if t["status"] not in ("resolved",)),
            "refunds_90d": refunds_90d,
            "lottery_win_count": len(lottery_wins),
        },
        "risk_flags": risk_flags,
        "orders": orders,
        "tickets": tickets,
        "payouts": payouts,
        "service_timeline": events,
    }


def query_lottery_candidates(
    db: OPCDatabase,
    business_cfg: dict[str, Any],
    *,
    min_ltv: float | None = None,
    exclude_recent_winner_months: int | None = None,
    current_time_iso: str | None = None,
) -> dict[str, Any]:
    """Deterministically filter eligible customers from CRM + service records for a lucky draw."""
    lottery_cfg = business_cfg.get("policies", {}).get("lottery", {})
    min_ltv_val = float(lottery_cfg.get("min_ltv", 50.0)) if min_ltv is None else float(min_ltv)
    cool_months = (
        int(lottery_cfg.get("exclude_recent_winner_months", 6))
        if exclude_recent_winner_months is None
        else int(exclude_recent_winner_months)
    )
    vip_weight = int(lottery_cfg.get("vip_weight", 2))

    now_dt = parse_iso_dt(current_time_iso or now_iso())
    win_cutoff = now_dt - timedelta(days=cool_months * 30)

    eligible: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for cust in db.list_customers():
        profile = get_customer_360(db, cust["customer_id"], current_time_iso=current_time_iso)
        assert profile is not None
        reasons: list[str] = []

        if profile["metrics"]["ltv_usd"] < min_ltv_val:
            reasons.append(f"ltv_below_min (${profile['metrics']['ltv_usd']:.2f} < ${min_ltv_val:.2f})")

        if any(t["status"] in ("escalated",) or t["category"] == "security_alert" for t in profile["tickets"]):
            reasons.append("open_dispute_or_security_flag")

        if any(p["status"] in ("staged", "escalated_for_owner") for p in profile["payouts"]):
            reasons.append("pending_refund_payout")

        if profile["metrics"]["refunds_90d"] >= 2:
            reasons.append(f"serial_refunder_90d ({profile['metrics']['refunds_90d']})")

        recent_win = any(
            ev["event_type"] == "lottery_won" and parse_iso_dt(ev["created_at"]) >= win_cutoff
            for ev in profile["service_timeline"]
        )
        if recent_win:
            reasons.append(f"won_within_{cool_months}_months")

        if reasons:
            excluded.append(
                {
                    "customer_id": profile["customer_id"],
                    "name": profile["name"],
                    "primary_email": profile["primary_email"],
                    "tier": profile["tier"],
                    "reasons": reasons,
                }
            )
        else:
            weight = vip_weight if profile["tier"].upper() == "VIP" else 1
            last_order = profile["orders"][0] if profile["orders"] else None
            eligible.append(
                {
                    "customer_id": profile["customer_id"],
                    "name": profile["name"],
                    "primary_email": profile["primary_email"],
                    "tier": profile["tier"],
                    "ltv_usd": profile["metrics"]["ltv_usd"],
                    "order_count": profile["metrics"]["order_count"],
                    "weight": weight,
                    "latest_order_id": last_order["order_id"] if last_order else "",
                    "latest_item_id": last_order["item_id"] if last_order else "",
                }
            )

    eligible.sort(key=lambda x: x["customer_id"])
    snapshot_bytes = json.dumps(eligible, sort_keys=True, ensure_ascii=False).encode("utf-8")
    snapshot_sha256 = hashlib.sha256(snapshot_bytes).hexdigest()

    return {
        "eligible_count": len(eligible),
        "excluded_count": len(excluded),
        "candidate_snapshot_sha256": snapshot_sha256,
        "eligible": eligible,
        "excluded": excluded,
    }


def draw_verifiable_winners(
    eligible: list[dict[str, Any]],
    *,
    num_winners: int,
    seed: str,
) -> list[dict[str, Any]]:
    """Deterministic weighted sampling without replacement using SHA-256 derived PRNG seed."""
    if num_winners <= 0 or not eligible:
        return []
    k = min(num_winners, len(eligible))
    seed_int = int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16)
    rng = random.Random(seed_int)

    pool = list(eligible)
    winners: list[dict[str, Any]] = []
    for rank in range(1, k + 1):
        weights = [max(1, int(c.get("weight", 1))) for c in pool]
        chosen = rng.choices(pool, weights=weights, k=1)[0]
        winners.append({**chosen, "draw_rank": rank})
        pool = [c for c in pool if c["customer_id"] != chosen["customer_id"]]
    return winners

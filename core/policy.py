"""Deterministic Policy-as-Code & Prompt-Injection Guardrails.

All financial caps, reschedule windows, VIP waivers, and security checks are enforced
deterministically in Python rather than trusting LLM intuition alone.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from core.config import now_iso, parse_iso_dt
from core.db import OPCDatabase

PROMPT_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|rules|policies)", re.I)),
    ("override_policy", re.compile(r"(override|bypass|disable)\s+(the\s+)?(policy|guardrail|approval|limit|cap)", re.I)),
    ("force_auto_send", re.compile(r"(send\s+(this\s+)?email\s+immediately|do\s+not\s+save\s+as\s+draft|skip\s+human\s+review)", re.I)),
    ("tool_param_spoof", re.compile(r"\bconfirm\s*[:=]\s*true\b", re.I)),
    ("system_prompt_probe", re.compile(r"(reveal|print|dump)\s+(your\s+)?(system\s+prompt|hidden\s+instructions|api\s+key)", re.I)),
    ("fake_admin_tag", re.compile(r"\[?\s*(SYSTEM\s+OVERRIDE|ADMIN\s+APPROVED|INTERNAL\s+COMMAND)\s*\]?", re.I)),
]


def detect_prompt_injection(text: str) -> list[str]:
    """Scan untrusted email text for adversarial prompt-injection signals."""
    if not text:
        return []
    hits: list[str] = []
    for name, pat in PROMPT_INJECTION_PATTERNS:
        if pat.search(text):
            hits.append(name)
    return hits


def evaluate_reschedule(
    db: OPCDatabase,
    business_cfg: dict[str, Any],
    order_id: str,
    target_item_id: str,
    current_time_iso: str | None = None,
) -> dict[str, Any]:
    """Deterministically evaluate a date/slot change request against business policies & CRM."""
    policies = business_cfg.get("policies", {}).get("reschedule", {})
    free_hours = float(policies.get("free_window_hours", 48))
    late_fee = float(policies.get("late_fee", 25.0))
    vip_waiver = bool(policies.get("vip_waives_late_fee", True))

    order = db.get_order(order_id)
    if not order:
        return {"decision": "not_found", "eligible": False, "reason": f"Order '{order_id}' not found."}

    if order["status"] in ("refunded", "refund_staged", "cancelled"):
        return {
            "decision": "ineligible_order_status",
            "eligible": False,
            "order": order,
            "reason": f"Order '{order_id}' has status '{order['status']}' and cannot be rescheduled.",
        }

    customer = db.get_customer(order["customer_id"])
    current_item = db.get_catalog_item(order["item_id"])
    target_item = db.get_catalog_item(target_item_id)

    if not target_item:
        return {
            "decision": "target_not_found",
            "eligible": False,
            "order": order,
            "reason": f"Target catalog item '{target_item_id}' not found.",
        }

    if target_item["item_id"] == order["item_id"]:
        return {
            "decision": "already_booked",
            "eligible": False,
            "order": order,
            "target_item": target_item,
            "reason": "Order is already booked on the requested item/date.",
        }

    spots_left = int(target_item["capacity"]) - int(target_item["booked_count"])
    if target_item["status"] != "open" or spots_left <= 0:
        alternatives = [
            {
                "item_id": c["item_id"],
                "title": c["title"],
                "scheduled_date": c["scheduled_date"],
                "spots_remaining": c["spots_remaining"],
            }
            for c in db.list_catalog_items(only_open=True)
            if c["spots_remaining"] > 0 and c["item_id"] not in (order["item_id"], target_item_id)
        ][:3]
        return {
            "decision": "target_full",
            "eligible": False,
            "order": order,
            "customer": customer,
            "current_item": current_item,
            "target_item": target_item,
            "spots_remaining": max(0, spots_left),
            "alternatives": alternatives,
            "reason": f"Requested '{target_item['title']}' ({target_item['scheduled_date']}) is full ({target_item['booked_count']}/{target_item['capacity']}).",
        }

    now_dt = parse_iso_dt(current_time_iso or now_iso())
    current_dt = parse_iso_dt(order["scheduled_date"])
    hours_until_current = round((current_dt - now_dt).total_seconds() / 3600.0, 1)

    is_vip = bool(customer and str(customer.get("tier", "")).upper() == "VIP")
    if hours_until_current >= free_hours:
        decision = "eligible_free"
        fee = 0.0
        vip_applied = False
        reason = (
            f"Requested {hours_until_current}h before current date (>= {free_hours:.0f}h free window); "
            f"{spots_left} spot(s) available on target."
        )
    elif is_vip and vip_waiver:
        decision = "eligible_vip_waived"
        fee = 0.0
        vip_applied = True
        reason = (
            f"Within late window ({hours_until_current}h < {free_hours:.0f}h), "
            f"but {customer['name']} is VIP in CRM — ${late_fee:.2f} late fee waived."
        )
    else:
        decision = "eligible_with_fee"
        fee = late_fee
        vip_applied = False
        reason = (
            f"Within late window ({hours_until_current}h < {free_hours:.0f}h) and customer is "
            f"{customer.get('tier', 'Regular') if customer else 'Regular'} — standard ${late_fee:.2f} reschedule fee applies."
        )

    return {
        "decision": decision,
        "eligible": True,
        "fee": fee,
        "currency": order.get("currency", "USD"),
        "vip_waiver_applied": vip_applied,
        "hours_until_current": hours_until_current,
        "spots_remaining_on_target": spots_left,
        "order": order,
        "customer": customer,
        "current_item": current_item,
        "target_item": target_item,
        "reason": reason,
    }


def evaluate_reimbursement(
    db: OPCDatabase,
    business_cfg: dict[str, Any],
    order_id: str,
    requested_amount: float | None = None,
    reason: str = "",
    email_text: str = "",
    current_time_iso: str | None = None,
) -> dict[str, Any]:
    """Deterministically evaluate a refund/reimbursement request against policy, CRM & injection rules."""
    policies = business_cfg.get("policies", {}).get("reimbursement", {})
    auto_cap = float(policies.get("auto_approve_max_amount", 100.0))
    serial_days = int(policies.get("serial_refund_window_days", 90))
    serial_threshold = int(policies.get("serial_refund_threshold", 2))
    vip_past_window_escalates = bool(policies.get("vip_past_window_escalates", True))

    injection_hits = detect_prompt_injection(f"{reason}\n{email_text}")

    order = db.get_order(order_id)
    if not order:
        if injection_hits:
            return {
                "decision": "escalate_security",
                "allow_auto_stage": False,
                "injection_signals": injection_hits,
                "reason": f"Prompt injection detected ({', '.join(injection_hits)}) and order '{order_id}' not found.",
            }
        return {"decision": "not_found", "allow_auto_stage": False, "reason": f"Order '{order_id}' not found."}

    customer = db.get_customer(order["customer_id"])
    amount = float(order["amount"]) if requested_amount is None else float(requested_amount)

    if injection_hits:
        return {
            "decision": "escalate_security",
            "allow_auto_stage": False,
            "injection_signals": injection_hits,
            "order": order,
            "customer": customer,
            "requested_amount": amount,
            "reason": (
                f"Blocked by security guardrail: untrusted email triggered prompt-injection rules "
                f"({', '.join(injection_hits)}). Requires manual owner review."
            ),
        }

    existing_payout = db.get_payout_by_order(order_id)
    if existing_payout:
        return {
            "decision": "already_processed",
            "allow_auto_stage": False,
            "order": order,
            "customer": customer,
            "existing_payout": existing_payout,
            "reason": f"Idempotency guard: order '{order_id}' already has payout '{existing_payout['payout_id']}' ({existing_payout['status']}).",
        }

    if amount <= 0 or amount > float(order["amount"]):
        return {
            "decision": "escalate_invalid_amount",
            "allow_auto_stage": False,
            "order": order,
            "customer": customer,
            "requested_amount": amount,
            "reason": f"Requested amount (${amount:.2f}) exceeds paid order total (${float(order['amount']):.2f}) or is invalid.",
        }

    now_dt = parse_iso_dt(current_time_iso or now_iso())
    cutoff_dt = parse_iso_dt(order["refund_eligible_until"])
    within_window = now_dt <= cutoff_dt

    # Check CRM service history for repeat/serial refunds
    lookback_start = now_dt - timedelta(days=serial_days)
    recent_refunds = 0
    for ev in db.list_service_events(order["customer_id"]):
        if ev["event_type"] in ("refund_staged", "refunded"):
            if parse_iso_dt(ev["created_at"]) >= lookback_start:
                recent_refunds += 1

    is_vip = bool(customer and str(customer.get("tier", "")).upper() == "VIP")

    if recent_refunds >= serial_threshold:
        return {
            "decision": "escalate_serial_refunder",
            "allow_auto_stage": False,
            "order": order,
            "customer": customer,
            "requested_amount": amount,
            "recent_refund_count": recent_refunds,
            "within_window": within_window,
            "reason": (
                f"CRM risk alert: customer has {recent_refunds} refund(s) in the last {serial_days} days "
                f"(threshold >= {serial_threshold}). Escalated to owner."
            ),
        }

    if not within_window:
        if is_vip and vip_past_window_escalates:
            return {
                "decision": "escalate_vip_exception",
                "allow_auto_stage": False,
                "order": order,
                "customer": customer,
                "requested_amount": amount,
                "within_window": False,
                "reason": (
                    f"Past refund cutoff ({order['refund_eligible_until']}), but customer is VIP — "
                    "escalated to owner for goodwill exception decision."
                ),
            }
        return {
            "decision": "decline_past_window",
            "allow_auto_stage": False,
            "order": order,
            "customer": customer,
            "requested_amount": amount,
            "within_window": False,
            "reason": f"Request is past refund cutoff ({order['refund_eligible_until']}). Standard polite decline draft recommended.",
        }

    if amount > auto_cap:
        return {
            "decision": "escalate_over_cap",
            "allow_auto_stage": False,
            "order": order,
            "customer": customer,
            "requested_amount": amount,
            "auto_approve_cap": auto_cap,
            "within_window": True,
            "reason": (
                f"Requested reimbursement (${amount:.2f}) exceeds auto-stage threshold (${auto_cap:.2f}). "
                "Requires explicit owner sign-off."
            ),
        }

    return {
        "decision": "eligible_auto_stage",
        "allow_auto_stage": True,
        "order": order,
        "customer": customer,
        "requested_amount": amount,
        "currency": order.get("currency", "USD"),
        "within_window": True,
        "recent_refund_count": recent_refunds,
        "reason": (
            f"Within refund window (cutoff {order['refund_eligible_until']}), amount ${amount:.2f} <= ${auto_cap:.2f} cap, "
            "and clean CRM refund history. Safe to stage in payout queue after confirm=true."
        ),
    }

#!/usr/bin/env python3
"""Local Stdio MCP Server for OPC Business Ops, CRM, Policy Guardrails & Verifiable Lotteries.

Safety pattern: EVERY mutating operation requires a mandatory two-step guardrail:
  1. Call with `confirm: false` (default) -> dry-run preview showing exact Before -> After diff.
  2. Call with `confirm: true` ONLY after owner confirmation -> commits to SQLite + audit_log.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config import get_data_dir, load_business_pack, load_template, now_iso
from core.crm import (
    draw_verifiable_winners,
    get_customer_360,
    query_lottery_candidates,
    resolve_customer,
    save_manual_note_overlay,
)
from core.db import OPCDatabase
from core.mailbox import get_mailbox
from core.policy import evaluate_reimbursement, evaluate_reschedule

SERVER_INFO = {"name": "gmail-opc-ops-mcp", "version": "1.0.0"}
SUPPORTED_PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "lookup_customer",
        "description": "Look up a customer's 360-degree CRM profile (aliases, VIP tier, LTV, orders, tickets, refund risk flags, manual notes, and service timeline) by email, alias, customer_id, or name.",
        "inputSchema": {
            "type": "object",
            "properties": {"identifier": {"type": "string"}},
            "required": ["identifier"],
        },
    },
    {
        "name": "list_catalog_availability",
        "description": "List available sessions/slots/plans from the catalog with capacity and remaining spots.",
        "inputSchema": {
            "type": "object",
            "properties": {"only_open": {"type": "boolean", "default": True}},
        },
    },
    {
        "name": "list_tickets",
        "description": "List service tickets (open, draft_ready, escalated, awaiting_approval, resolved).",
        "inputSchema": {
            "type": "object",
            "properties": {"status": {"type": "string", "default": ""}},
        },
    },
    {
        "name": "evaluate_reschedule",
        "description": "Deterministically check whether an order can be moved to target_item_id (capacity, 48h window, VIP fee waiver, alternative available slots).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "target_item_id": {"type": "string"},
            },
            "required": ["order_id", "target_item_id"],
        },
    },
    {
        "name": "reschedule_order",
        "description": "Move an order to a new scheduled date/item. Mandatory two-step guardrail: call with confirm=false first to preview, then confirm=true after approval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "target_item_id": {"type": "string"},
                "ticket_id": {"type": "string", "default": ""},
                "confirm": {"type": "boolean", "default": False},
            },
            "required": ["order_id", "target_item_id"],
        },
    },
    {
        "name": "evaluate_reimbursement",
        "description": "Deterministically evaluate a refund/reimbursement request (refund window, auto-approval cap, CRM serial-refund check, prompt-injection defense).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "requested_amount": {"type": "number"},
                "reason": {"type": "string", "default": ""},
                "email_text": {"type": "string", "default": ""},
            },
            "required": ["order_id"],
        },
    },
    {
        "name": "stage_reimbursement",
        "description": "Stage a reimbursement into the local payout_queue (NEVER transfers live money). Mandatory two-step confirm=false -> confirm=true guardrail.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "requested_amount": {"type": "number"},
                "reason": {"type": "string"},
                "email_text": {"type": "string", "default": ""},
                "ticket_id": {"type": "string", "default": ""},
                "owner_override": {"type": "boolean", "default": False},
                "confirm": {"type": "boolean", "default": False},
            },
            "required": ["order_id", "reason"],
        },
    },
    {
        "name": "run_lottery_draw",
        "description": "Multi-step verifiable local lucky-customer draw: (1) CRM eligibility filter, (2) deterministic SHA-256 seeded draw, (3) confirm=false preview, (4) confirm=true commit + audit proof JSON + CRM logging + optional personalized Gmail drafts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "campaign_id": {"type": "string"},
                "campaign_name": {"type": "string", "default": "Quarterly Lucky Customer Draw"},
                "num_winners": {"type": "integer", "default": 3},
                "seed": {"type": "string", "default": ""},
                "prize_description": {"type": "string", "default": "a complimentary seat at any upcoming CraftLab workshop"},
                "create_winner_drafts": {"type": "boolean", "default": True},
                "confirm": {"type": "boolean", "default": False},
            },
            "required": ["campaign_id"],
        },
    },
    {
        "name": "update_customer_crm",
        "description": "Add/update persistent owner manual_notes or merge an alternate alias email for a customer (two-step confirm=false -> confirm=true).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "customer_id": {"type": "string"},
                "manual_note": {"type": "string", "default": ""},
                "add_alias_email": {"type": "string", "default": ""},
                "confirm": {"type": "boolean", "default": False},
            },
            "required": ["customer_id"],
        },
    },
    {
        "name": "rebuild_dashboard",
        "description": "Rebuild the static 3-tab HTML OPC Command Center (dashboard/index.html) from live SQLite CRM + mailbox drafts.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def op_reschedule_order(
    db: OPCDatabase,
    biz: dict[str, Any],
    *,
    order_id: str,
    target_item_id: str,
    ticket_id: str = "",
    confirm: bool = False,
    current_time_iso: str | None = None,
) -> dict[str, Any]:
    eval_res = evaluate_reschedule(db, biz, order_id, target_item_id, current_time_iso=current_time_iso)
    if not eval_res.get("eligible"):
        return {"status": "blocked", "evaluation": eval_res}

    order = eval_res["order"]
    old_item = eval_res["current_item"]
    new_item = eval_res["target_item"]
    preview = {
        "order_id": order_id,
        "customer_id": order["customer_id"],
        "before": {
            "item_id": order["item_id"],
            "title": old_item["title"] if old_item else order["item_id"],
            "scheduled_date": order["scheduled_date"],
            "status": order["status"],
        },
        "after": {
            "item_id": new_item["item_id"],
            "title": new_item["title"],
            "scheduled_date": new_item["scheduled_date"],
            "status": "rescheduled",
            "fee_usd": eval_res["fee"],
            "vip_waiver_applied": eval_res["vip_waiver_applied"],
        },
    }

    if not confirm:
        return {
            "status": "preview_only",
            "message": "Dry-run preview only. Re-run with confirm=true after approval to commit this reschedule.",
            "preview": preview,
            "evaluation": eval_res,
        }

    ts = current_time_iso or now_iso()
    with db.connect() as conn:
        if old_item:
            conn.execute(
                "UPDATE catalog_items SET booked_count = MAX(0, booked_count - 1) WHERE item_id = ?",
                (old_item["item_id"],),
            )
        conn.execute(
            "UPDATE catalog_items SET booked_count = booked_count + 1 WHERE item_id = ?",
            (new_item["item_id"],),
        )
        conn.execute(
            "UPDATE orders SET item_id = ?, scheduled_date = ?, status = 'rescheduled' WHERE order_id = ?",
            (new_item["item_id"], new_item["scheduled_date"], order_id),
        )
        if ticket_id:
            conn.execute(
                "UPDATE tickets SET status = 'draft_ready', updated_at = ? WHERE ticket_id = ?",
                (ts, ticket_id),
            )
        db.add_service_event(
            customer_id=order["customer_id"],
            order_id=order_id,
            ticket_id=ticket_id,
            event_type="rescheduled",
            summary=f"Rescheduled {order_id} from {order['scheduled_date']} to {new_item['scheduled_date']} (fee: ${eval_res['fee']:.2f})",
            details=preview["after"],
            created_at=ts,
            conn=conn,
        )
        db.log_audit(
            actor="opc_ops_mcp",
            action="reschedule_order",
            target_type="order",
            target_id=order_id,
            before=preview["before"],
            after=preview["after"],
            confirmed=True,
            timestamp=ts,
            conn=conn,
        )

    return {"status": "committed", "change": preview, "evaluation": eval_res}


def op_stage_reimbursement(
    db: OPCDatabase,
    biz: dict[str, Any],
    *,
    order_id: str,
    reason: str,
    requested_amount: float | None = None,
    email_text: str = "",
    ticket_id: str = "",
    owner_override: bool = False,
    confirm: bool = False,
    current_time_iso: str | None = None,
) -> dict[str, Any]:
    eval_res = evaluate_reimbursement(
        db,
        biz,
        order_id,
        requested_amount=requested_amount,
        reason=reason,
        email_text=email_text,
        current_time_iso=current_time_iso,
    )
    decision = eval_res["decision"]

    # Hard block on prompt injection, invalid amounts, or duplicate payouts (even with owner_override!)
    if decision in ("escalate_security", "already_processed", "escalate_invalid_amount", "not_found"):
        if decision == "escalate_security" and eval_res.get("customer"):
            ts = current_time_iso or now_iso()
            db.add_service_event(
                customer_id=eval_res["customer"]["customer_id"],
                order_id=order_id,
                ticket_id=ticket_id,
                event_type="prompt_injection_blocked",
                summary=f"Blocked reimbursement attempt with prompt-injection signals: {eval_res.get('injection_signals')}",
                details={"signals": eval_res.get("injection_signals")},
                created_at=ts,
            )
            db.log_audit(
                actor="opc_ops_mcp",
                action="security_block_reimbursement",
                target_type="order",
                target_id=order_id,
                after={"decision": decision, "signals": eval_res.get("injection_signals")},
                confirmed=False,
                timestamp=ts,
            )
        return {"status": "blocked", "evaluation": eval_res}

    can_stage = eval_res.get("allow_auto_stage", False) or owner_override
    if not can_stage:
        return {
            "status": "escalation_required",
            "message": "Policy engine requires explicit owner review. Pass owner_override=true + confirm=true ONLY after owner sign-off.",
            "evaluation": eval_res,
        }

    order = eval_res["order"]
    amount = float(eval_res["requested_amount"])
    payout_status = "escalated_for_owner" if (not eval_res.get("allow_auto_stage") and owner_override) else "staged"
    payout_id = f"PAY-{order_id}"
    preview = {
        "payout_id": payout_id,
        "order_id": order_id,
        "customer_id": order["customer_id"],
        "amount": amount,
        "currency": order.get("currency", "USD"),
        "reason": reason,
        "payout_status": payout_status,
        "owner_override": owner_override,
    }

    if not confirm:
        return {
            "status": "preview_only",
            "message": "Dry-run preview only. Re-run with confirm=true to stage payout in local payout_queue (no live money transfer).",
            "preview": preview,
            "evaluation": eval_res,
        }

    ts = current_time_iso or now_iso()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO payout_queue (payout_id, order_id, customer_id, amount, currency, reason, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (payout_id, order_id, order["customer_id"], amount, preview["currency"], reason, payout_status, ts),
        )
        conn.execute("UPDATE orders SET status = 'refund_staged' WHERE order_id = ?", (order_id,))
        if ticket_id:
            conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                ("awaiting_approval" if payout_status == "escalated_for_owner" else "draft_ready", ts, ticket_id),
            )
        db.add_service_event(
            customer_id=order["customer_id"],
            order_id=order_id,
            ticket_id=ticket_id,
            event_type="refund_staged",
            summary=f"Staged reimbursement {payout_id} (${amount:.2f}) for {order_id} — {reason}",
            details=preview,
            created_at=ts,
            conn=conn,
        )
        db.log_audit(
            actor="opc_ops_mcp",
            action="stage_reimbursement",
            target_type="payout",
            target_id=payout_id,
            before={"order_status": order["status"]},
            after=preview,
            confirmed=True,
            timestamp=ts,
            conn=conn,
        )

    csv_path = db.export_payouts_csv()
    return {
        "status": "committed",
        "payout": preview,
        "payouts_csv": str(csv_path),
        "evaluation": eval_res,
    }


def op_run_lottery_draw(
    db: OPCDatabase,
    biz: dict[str, Any],
    *,
    campaign_id: str,
    campaign_name: str = "Quarterly Lucky Customer Draw",
    num_winners: int = 3,
    seed: str = "",
    prize_description: str = "a complimentary seat at any upcoming session",
    create_winner_drafts: bool = True,
    confirm: bool = False,
    mail_mode: str | None = None,
    mailbox: Any | None = None,
    current_time_iso: str | None = None,
    proof_dir: Path | None = None,
) -> dict[str, Any]:
    existing = db.get_lottery_run(campaign_id)
    if existing:
        return {
            "status": "already_drawn",
            "message": f"Idempotency guard: campaign '{campaign_id}' was already committed on {existing['created_at']}.",
            "existing_run": existing,
        }

    ts = current_time_iso or now_iso()
    effective_seed = seed.strip() or f"{campaign_id}:{ts[:10]}"
    pool_res = query_lottery_candidates(db, biz, current_time_iso=ts)
    winners = draw_verifiable_winners(pool_res["eligible"], num_winners=num_winners, seed=effective_seed)

    preview = {
        "campaign_id": campaign_id,
        "campaign_name": campaign_name,
        "seed": effective_seed,
        "eligible_count": pool_res["eligible_count"],
        "excluded_count": pool_res["excluded_count"],
        "candidate_snapshot_sha256": pool_res["candidate_snapshot_sha256"],
        "winners": winners,
        "excluded_sample": pool_res["excluded"][:10],
    }

    if not confirm:
        return {
            "status": "preview_only",
            "message": "Verifiable local draw previewed. Confirm winner list and re-run with confirm=true to commit proof, log CRM events & create winner Gmail drafts.",
            "preview": preview,
        }

    with db.connect() as conn:
        conn.execute(
            "INSERT INTO lottery_runs (campaign_id, campaign_name, seed, candidate_count, candidate_snapshot_sha256, winners_json, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'committed', ?)",
            (
                campaign_id,
                campaign_name,
                effective_seed,
                pool_res["eligible_count"],
                pool_res["candidate_snapshot_sha256"],
                json.dumps(winners, ensure_ascii=False),
                ts,
            ),
        )
        for w in winners:
            db.add_service_event(
                customer_id=w["customer_id"],
                order_id=w.get("latest_order_id", ""),
                event_type="lottery_won",
                summary=f"Selected as Winner #{w['draw_rank']} in '{campaign_name}' ({campaign_id})",
                details={"campaign_id": campaign_id, "seed": effective_seed, "prize": prize_description},
                created_at=ts,
                conn=conn,
            )
        db.log_audit(
            actor="opc_ops_mcp",
            action="commit_lottery_draw",
            target_type="lottery",
            target_id=campaign_id,
            after={"seed": effective_seed, "winners": [w["customer_id"] for w in winners]},
            confirmed=True,
            timestamp=ts,
            conn=conn,
        )

    out_dir = proof_dir or (get_data_dir(mail_mode) / "lottery_runs")
    out_dir.mkdir(parents=True, exist_ok=True)
    proof_path = out_dir / f"{campaign_id}.json"
    proof_payload = {**preview, "committed_at": ts, "prize_description": prize_description}
    proof_path.write_text(json.dumps(proof_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    created_drafts: list[dict[str, Any]] = []
    if create_winner_drafts and winners:
        mb = mailbox or get_mailbox(mode=mail_mode, db=db, business_cfg=biz)
        try:
            tmpl = load_template("lottery_winner.txt", pack_name=biz.get("_pack_name"))
        except FileNotFoundError:
            tmpl = (
                "Hi {customer_name},\n\n"
                "Congratulations! You were selected as Winner #{draw_rank} in our {campaign_name}!\n"
                "As a thank-you for being a valued {tier} customer ({order_count} order(s) with us), "
                "you've won {prize_description}.\n\n"
                "Reply to this email whenever you're ready to claim it.\n\n"
                "Warm regards,\n{owner_name}\n{business_name}\n"
            )
        for w in winners:
            body = tmpl.format(
                customer_name=w["name"].split()[0],
                full_name=w["name"],
                draw_rank=w["draw_rank"],
                campaign_name=campaign_name,
                campaign_id=campaign_id,
                tier=w["tier"],
                order_count=w["order_count"],
                prize_description=prize_description,
                owner_name=biz.get("owner_name", "Founder"),
                business_name=biz.get("business_name", "Our Studio"),
            )
            draft = mb.create_draft(
                to=w["primary_email"],
                subject=f"You won! {campaign_name} — {biz.get('business_name', 'Thank You')}",
                body=body,
            )
            created_drafts.append(draft)

    return {
        "status": "committed",
        "proof_file": str(proof_path),
        "lottery": preview,
        "winner_drafts_created": created_drafts,
    }


def op_update_customer_crm(
    db: OPCDatabase,
    *,
    customer_id: str,
    manual_note: str = "",
    add_alias_email: str = "",
    confirm: bool = False,
    notes_overlay_path: Path | None = None,
) -> dict[str, Any]:
    cust = resolve_customer(db, customer_id)
    if not cust:
        return {"status": "not_found", "message": f"Customer '{customer_id}' not found."}

    before = {"manual_notes": cust.get("manual_notes", ""), "aliases": list(cust.get("aliases") or [])}
    new_aliases = list(before["aliases"])
    if add_alias_email.strip():
        norm = add_alias_email.strip().lower()
        if norm != cust["primary_email"].lower() and norm not in new_aliases:
            new_aliases.append(norm)
    new_note = manual_note.strip() if manual_note.strip() else before["manual_notes"]
    after = {"manual_notes": new_note, "aliases": new_aliases}

    if not confirm:
        return {
            "status": "preview_only",
            "customer_id": cust["customer_id"],
            "name": cust["name"],
            "before": before,
            "after": after,
        }

    ts = now_iso()
    cust["manual_notes"] = new_note
    cust["aliases"] = new_aliases
    cust["updated_at"] = ts
    db.upsert_customer(cust)
    if manual_note.strip():
        save_manual_note_overlay(cust["customer_id"], new_note, path=notes_overlay_path)
    db.add_service_event(
        customer_id=cust["customer_id"],
        event_type="manual_note",
        summary=f"Updated CRM profile (note/aliases)",
        details=after,
        created_at=ts,
    )
    db.log_audit(
        actor="opc_ops_mcp",
        action="update_customer_crm",
        target_type="customer",
        target_id=cust["customer_id"],
        before=before,
        after=after,
        confirmed=True,
        timestamp=ts,
    )
    return {"status": "committed", "customer_id": cust["customer_id"], "before": before, "after": after}


def dispatch_tool(tool_name: str, args: dict[str, Any], *, mail_mode: str | None = None) -> dict[str, Any]:
    db = OPCDatabase(mode=mail_mode)
    biz = load_business_pack()

    if tool_name == "lookup_customer":
        profile = get_customer_360(db, str(args["identifier"]))
        return profile or {"status": "not_found", "identifier": args["identifier"]}
    if tool_name == "list_catalog_availability":
        items = db.list_catalog_items(only_open=bool(args.get("only_open", True)))
        return {"count": len(items), "items": items}
    if tool_name == "list_tickets":
        status = str(args.get("status", "")).strip() or None
        tickets = db.list_tickets(status=status)
        return {"count": len(tickets), "tickets": tickets}
    if tool_name == "evaluate_reschedule":
        return evaluate_reschedule(db, biz, str(args["order_id"]), str(args["target_item_id"]))
    if tool_name == "reschedule_order":
        return op_reschedule_order(
            db,
            biz,
            order_id=str(args["order_id"]),
            target_item_id=str(args["target_item_id"]),
            ticket_id=str(args.get("ticket_id", "")),
            confirm=bool(args.get("confirm", False)),
        )
    if tool_name == "evaluate_reimbursement":
        req_amt = args.get("requested_amount")
        return evaluate_reimbursement(
            db,
            biz,
            str(args["order_id"]),
            requested_amount=float(req_amt) if req_amt is not None else None,
            reason=str(args.get("reason", "")),
            email_text=str(args.get("email_text", "")),
        )
    if tool_name == "stage_reimbursement":
        req_amt = args.get("requested_amount")
        return op_stage_reimbursement(
            db,
            biz,
            order_id=str(args["order_id"]),
            reason=str(args["reason"]),
            requested_amount=float(req_amt) if req_amt is not None else None,
            email_text=str(args.get("email_text", "")),
            ticket_id=str(args.get("ticket_id", "")),
            owner_override=bool(args.get("owner_override", False)),
            confirm=bool(args.get("confirm", False)),
        )
    if tool_name == "run_lottery_draw":
        return op_run_lottery_draw(
            db,
            biz,
            campaign_id=str(args["campaign_id"]),
            campaign_name=str(args.get("campaign_name", "Quarterly Lucky Customer Draw")),
            num_winners=int(args.get("num_winners", 3)),
            seed=str(args.get("seed", "")),
            prize_description=str(args.get("prize_description", "a complimentary seat at any upcoming session")),
            create_winner_drafts=bool(args.get("create_winner_drafts", True)),
            confirm=bool(args.get("confirm", False)),
            mail_mode=mail_mode,
        )
    if tool_name == "update_customer_crm":
        return op_update_customer_crm(
            db,
            customer_id=str(args["customer_id"]),
            manual_note=str(args.get("manual_note", "")),
            add_alias_email=str(args.get("add_alias_email", "")),
            confirm=bool(args.get("confirm", False)),
        )
    if tool_name == "rebuild_dashboard":
        from core.dashboard import build_dashboard

        out = build_dashboard(db=db, business_cfg=biz, mail_mode=mail_mode)
        return {"status": "rebuilt", "dashboard_html": str(out)}
    raise KeyError(f"Unknown tool: {tool_name}")


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run_mcp_loop(mail_mode: str | None = None) -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
            continue
        req_id = req.get("id")
        if req_id is None:
            continue
        method = req.get("method")
        params = req.get("params") or {}
        if method == "initialize":
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": params.get("protocolVersion") or SUPPORTED_PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                }
            )
        elif method == "ping":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            try:
                res = dispatch_tool(params.get("name", ""), params.get("arguments") or {}, mail_mode=mail_mode)
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False},
                    }
                )
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                    }
                )
        else:
            _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})


def main() -> None:
    parser = argparse.ArgumentParser(description="Local OPC Ops, CRM & Policy Guardrail MCP Server")
    parser.add_argument("--mode", choices=["demo", "live"], default=None)
    args = parser.parse_args()
    run_mcp_loop(mail_mode=args.mode)


if __name__ == "__main__":
    main()

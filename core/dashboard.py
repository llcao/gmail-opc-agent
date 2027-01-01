"""Zero-backend static 3-Tab HTML OPC Command Center generator.

Combines daily inbox triage + service tickets/payouts/lotteries + 360-degree Customer CRM
into a single self-contained, HTML-escaped `dashboard/index.html` file.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from core.config import get_dashboard_dir, load_app_config, load_business_pack, now_iso
from core.crm import get_customer_360
from core.db import OPCDatabase
from core.mailbox import get_mailbox


def esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _badge(text: str, tone: str = "neutral") -> str:
    return f'<span class="badge badge-{esc(tone)}">{esc(text)}</span>'


def _tone_for_status(status: str) -> str:
    s = (status or "").lower()
    if s in ("escalated", "security_alert", "escalated_for_owner", "at-risk"):
        return "danger"
    if s in ("urgent", "high", "awaiting_approval", "staged", "refund_staged"):
        return "warn"
    if s in ("vip", "draft_ready", "committed", "resolved", "confirmed", "rescheduled"):
        return "ok"
    return "neutral"


def build_dashboard(
    *,
    db: OPCDatabase | None = None,
    business_cfg: dict[str, Any] | None = None,
    mail_mode: str | None = None,
    mailbox: Any | None = None,
    output_path: Path | None = None,
) -> Path:
    """Build the self-contained 3-tab static HTML OPC Command Center."""
    app_cfg = load_app_config()
    biz = business_cfg or load_business_pack()
    mode = (mail_mode or app_cfg.get("mode") or "demo").lower()
    database = db or OPCDatabase(mode=mode)

    mb = mailbox or get_mailbox(mode=mode, db=database, business_cfg=biz)
    triage: dict[str, Any]
    try:
        triage = mb.daily_triage_brief(days=int(app_cfg.get("lookback_days", 7)), max_threads=100)
    except Exception as exc:
        triage = {
            "mode": mode,
            "generated_at": now_iso(app_cfg),
            "account": biz.get("owner_email", ""),
            "counts": {},
            "priority_items": [],
            "all_items": [],
            "drafts": [],
            "error": str(exc),
        }

    ref_time = triage.get("generated_at") or biz.get("demo_reference_time") or now_iso(app_cfg)
    catalog = database.list_catalog_items(only_open=False)
    tickets = database.list_tickets()
    payouts = database.list_payouts()
    lotteries = database.list_lottery_runs()
    audit_rows = database.list_audit_log(limit=40)

    profiles = []
    for c in database.list_customers():
        p = get_customer_360(database, c["customer_id"], current_time_iso=ref_time)
        if p:
            profiles.append(p)
    profiles.sort(key=lambda p: (0 if p["tier"] == "VIP" else 1 if p["tier"] == "At-Risk" else 2, -p["metrics"]["ltv_usd"]))

    priority_items = triage.get("priority_items") or []
    drafts = triage.get("drafts") or []
    security_items = [x for x in priority_items if x.get("category") == "security_alert"]
    open_tickets = [t for t in tickets if t.get("status") != "resolved"]
    escalated_tickets = [t for t in tickets if t.get("status") == "escalated"]
    vip_count = sum(1 for p in profiles if p["tier"] == "VIP")
    total_ltv = sum(p["metrics"]["ltv_usd"] for p in profiles)
    staged_total = sum(float(p["amount"]) for p in payouts)

    # ---- Tab 1: Daily Briefing, Priority Inbox, Drafts & Availability ----
    sec_html = ""
    if security_items:
        sec_rows = "".join(
            f"<li><strong>{esc(x['subject'])}</strong> — {esc(x['from'])} "
            f"{_badge('Prompt Injection: ' + ', '.join(x.get('injection_signals') or []), 'danger')}"
            f"<div class='snippet'>{esc(x['snippet'])}</div></li>"
            for x in security_items
        )
        sec_html = (
            f'<div class="alert-box alert-danger">'
            f'<div class="alert-title">Security Quarantine ({len(security_items)}) — Untrusted Prompt-Injection Blocked</div>'
            f"<ul>{sec_rows}</ul></div>"
        )

    triage_cards = []
    for item in priority_items:
        if item.get("category") == "security_alert":
            continue
        cat_label = item["category"].replace("action_", "").replace("_", " ").upper()
        badges = [_badge(cat_label, _tone_for_status(item["category"]))]
        if item.get("is_vip"):
            badges.append(_badge(f"VIP · ${item['customer_ltv_usd']:.0f} LTV", "ok"))
        elif item.get("customer_name"):
            badges.append(_badge(f"{item['customer_tier']} · ${item['customer_ltv_usd']:.0f} LTV", "neutral"))
        if item.get("is_unread"):
            badges.append(_badge("UNREAD", "warn"))
        if item.get("existing_draft_id"):
            badges.append(_badge("DRAFT SAVED", "ok"))
        triage_cards.append(
            f'<div class="card" id="thread-{esc(item["thread_id"])}">'
            f'<div class="card-head"><div><div class="card-title">{esc(item["subject"])}</div>'
            f'<div class="card-meta">{esc(item["from"])} · {esc(item["date"][:16].replace("T", " "))} · <code>{esc(item["thread_id"])}</code></div></div>'
            f'<div class="badges">{"".join(badges)}</div></div>'
            f'<p class="snippet">{esc(item["snippet"])}</p></div>'
        )
    triage_html = "".join(triage_cards) or '<p class="muted">No open priority threads in the current window.</p>'

    draft_cards = []
    for d in drafts:
        draft_cards.append(
            f'<div class="card draft-card" id="draft-{esc(d["draft_id"])}">'
            f'<div class="card-head"><div><div class="card-title">{esc(d.get("subject", "(No Subject)"))}</div>'
            f'<div class="card-meta">To: <strong>{esc(d.get("to", ""))}</strong> · <code>{esc(d["draft_id"])}</code></div></div>'
            f'<div class="badges">{_badge("Draft Only · Review Before Sending", "ok")}</div></div>'
            f'<pre class="draft-body">{esc(d.get("body") or d.get("snippet") or "")}</pre></div>'
        )
    drafts_html = "".join(draft_cards) or '<p class="muted">No pending drafts.</p>'

    catalog_rows = []
    for c in catalog:
        pct = min(100, int(round((c["booked_count"] / max(1, c["capacity"])) * 100)))
        status_pill = _badge("FULL", "danger") if (c["status"] == "open" and c["spots_remaining"] == 0) else _badge(f"{c['spots_remaining']} left", "ok" if c["status"] == "open" else "neutral")
        catalog_rows.append(
            f"<tr><td><code>{esc(c['item_id'])}</code></td><td><strong>{esc(c['title'])}</strong></td>"
            f"<td>{esc(c['scheduled_date'][:16].replace('T', ' '))}</td>"
            f"<td>${c['price']:.0f}</td>"
            f"<td><div class='cap-bar'><div class='cap-fill' style='width:{pct}%'></div></div> {c['booked_count']}/{c['capacity']}</td>"
            f"<td>{status_pill}</td></tr>"
        )

    # ---- Tab 2: Tickets, Payouts, Lotteries, Audit Log ----
    ticket_rows = []
    for t in tickets:
        ticket_rows.append(
            f"<tr><td><code>{esc(t['ticket_id'])}</code></td>"
            f"<td>{_badge(t['category'], _tone_for_status(t['category']))}</td>"
            f"<td>{_badge(t['status'], _tone_for_status(t['status']))}</td>"
            f"<td><strong>{esc(t['subject'])}</strong><div class='card-meta'>{esc(t['summary'])}</div></td>"
            f"<td><code>{esc(t.get('order_id') or '-')}</code></td>"
            f"<td><code>{esc(t.get('draft_id') or '-')}</code></td></tr>"
        )

    payout_rows = []
    for p in payouts:
        payout_rows.append(
            f"<tr><td><code>{esc(p['payout_id'])}</code></td>"
            f"<td><code>{esc(p['order_id'])}</code></td>"
            f"<td><code>{esc(p['customer_id'])}</code></td>"
            f"<td><strong>${float(p['amount']):.2f} {esc(p['currency'])}</strong></td>"
            f"<td>{_badge(p['status'], _tone_for_status(p['status']))}</td>"
            f"<td>{esc(p['reason'])}</td></tr>"
        )
    payouts_table_html = (
        f"<table><thead><tr><th>Payout ID</th><th>Order</th><th>Customer</th><th>Amount</th><th>Status</th><th>Reason</th></tr></thead>"
        f"<tbody>{''.join(payout_rows)}</tbody></table>"
        if payout_rows
        else '<p class="muted">No reimbursements currently staged in payout_queue.</p>'
    )

    lottery_cards = []
    for lr in lotteries:
        winners = lr.get("winners") or []
        win_items = "".join(
            f"<li><strong>#{w.get('draw_rank')} {esc(w.get('name'))}</strong> ({esc(w.get('primary_email'))}) "
            f"{_badge(w.get('tier', ''), _tone_for_status(w.get('tier', '')))} · LTV ${float(w.get('ltv_usd', 0)):.0f} · Weight {w.get('weight', 1)}x</li>"
            for w in winners
        )
        lottery_cards.append(
            f'<div class="card">'
            f'<div class="card-head"><div><div class="card-title">{esc(lr["campaign_name"])} <code>{esc(lr["campaign_id"])}</code></div>'
            f'<div class="card-meta">Seed: <code>{esc(lr["seed"])}</code> · Pool: {lr["candidate_count"]} eligible · SHA-256: <code>{esc(lr["candidate_snapshot_sha256"][:16])}…</code></div></div>'
            f'<div class="badges">{_badge("Verifiable Draw Committed", "ok")}</div></div>'
            f"<ol class='winner-list'>{win_items}</ol></div>"
        )
    lotteries_html = "".join(lottery_cards) or '<p class="muted">No lottery draws committed yet. Run <code>python3 scripts/run_lottery.py --campaign-id LOT-2027-Q1 --confirm</code> to test multi-step local calling.</p>'

    audit_html_rows = "".join(
        f"<tr><td>{esc(a['timestamp'][:19].replace('T', ' '))}</td><td><code>{esc(a['action'])}</code></td>"
        f"<td><code>{esc(a['target_type'])}:{esc(a['target_id'])}</code></td>"
        f"<td>{_badge('confirmed' if a['confirmed'] else 'blocked', 'ok' if a['confirmed'] else 'danger')}</td></tr>"
        for a in audit_rows[:20]
    )

    # ---- Tab 3: Customer 360 CRM ----
    crm_cards = []
    for p in profiles:
        aliases_txt = ", ".join(p["aliases"]) if p["aliases"] else ""
        alias_pill = f' <span class="alias-note">Aliases: {esc(aliases_txt)}</span>' if aliases_txt else ""
        risk_pills = "".join(_badge(r, "danger") for r in p["risk_flags"])
        tag_pills = "".join(f'<span class="tag">{esc(t)}</span>' for t in p["tags"])
        note_block = (
            f'<div class="manual-note"><strong>Owner Note:</strong> {esc(p["manual_notes"])}</div>'
            if p["manual_notes"]
            else ""
        )
        orders_li = "".join(
            f"<li><code>{esc(o['order_id'])}</code> · {esc(o['item_id'])} ({esc(o['scheduled_date'][:10])}) — "
            f"<strong>${float(o['amount']):.0f}</strong> {_badge(o['status'], _tone_for_status(o['status']))}</li>"
            for o in p["orders"]
        )
        events_li = "".join(
            f"<li><span class='ev-date'>{esc(ev['created_at'][:10])}</span> {_badge(ev['event_type'], _tone_for_status(ev['event_type']))} {esc(ev['summary'])}</li>"
            for ev in p["service_timeline"][:8]
        )
        search_blob = " ".join(
            [p["customer_id"], p["name"], p["primary_email"], aliases_txt, p["company"], p["tier"], " ".join(p["tags"]), p["manual_notes"]]
        ).lower()
        ltv_label = f"${p['metrics']['ltv_usd']:.0f} LTV"
        crm_cards.append(
            f'<div class="card crm-card" data-tier="{esc(p["tier"])}" data-search="{esc(search_blob)}">'
            f'<div class="card-head"><div>'
            f'<div class="card-title">{esc(p["name"])} <span class="muted">· {esc(p["company"] or "Independent")}</span></div>'
            f'<div class="card-meta"><code>{esc(p["customer_id"])}</code> · {esc(p["primary_email"])}{alias_pill}</div>'
            f'</div><div class="badges">{_badge(p["tier"], _tone_for_status(p["tier"]))}{risk_pills}'
            f'{_badge(ltv_label, "neutral")}</div></div>'
            f'<div class="tag-row">{tag_pills}</div>'
            f"{note_block}"
            f'<div class="crm-grid"><div><h4>Orders ({p["metrics"]["order_count"]})</h4><ul class="mini-list">{orders_li or "<li class=muted>None</li>"}</ul></div>'
            f'<div><h4>Service Record Timeline ({len(p["service_timeline"])})</h4><ul class="mini-list">{events_li or "<li class=muted>No events yet</li>"}</ul></div></div>'
            f"</div>"
        )

    dash_title = biz.get("dashboard_title") or f"{biz.get('business_name', 'OPC')} Dashboard: CRM + Customer Service"
    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{esc(dash_title)}</title>
  <style>
    :root {{
      --bg: #FAF9F6; --card: #FFFFFF; --ink: #18181B; --muted: #64748B; --line: #E4E4E7;
      --accent: #4F46E5; --ok-bg: #ECFDF5; --ok-fg: #047857;
      --warn-bg: #FFFBEB; --warn-fg: #B45309; --danger-bg: #FEF2F2; --danger-fg: #B91C1C;
      --neutral-bg: #F1F5F9; --neutral-fg: #334155;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif; background: var(--bg); color: var(--ink); line-height: 1.5; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; padding: 24px 20px 64px; }}
    header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; padding-bottom: 18px; border-bottom: 1px solid var(--line); }}
    h1 {{ margin: 0; font-size: 22px; letter-spacing: -0.02em; }}
    .sub {{ color: var(--muted); font-size: 13px; margin-top: 2px; }}
    .pills {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .pill {{ font-size: 12px; font-weight: 600; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--line); background: #fff; }}
    .pill-guard {{ background: var(--danger-bg); color: var(--danger-fg); border-color: #FECACA; }}
    .pill-mode {{ background: #EEF2FF; color: var(--accent); border-color: #C7D2FE; }}
    .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin: 18px 0 22px; }}
    .kpi {{ background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 14px 16px; }}
    .kpi-label {{ font-size: 12px; color: var(--muted); font-weight: 500; }}
    .kpi-val {{ font-size: 24px; font-weight: 700; margin-top: 4px; letter-spacing: -0.02em; }}
    .kpi-sub {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
    .kpi-danger .kpi-val {{ color: var(--danger-fg); }}
    .tabs {{ display: flex; gap: 8px; border-bottom: 1px solid var(--line); margin-bottom: 20px; }}
    .tab-btn {{ background: none; border: none; padding: 10px 16px; font-size: 14px; font-weight: 600; color: var(--muted); cursor: pointer; border-bottom: 2px solid transparent; margin-bottom: -1px; }}
    .tab-btn.active {{ color: var(--accent); border-bottom-color: var(--accent); }}
    .panel {{ display: none; }}
    .panel.active {{ display: block; }}
    h2 {{ font-size: 16px; margin: 22px 0 10px; letter-spacing: -0.01em; }}
    h4 {{ font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); margin: 8px 0 6px; }}
    .card {{ background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; }}
    .draft-card {{ border-left: 4px solid #10B981; }}
    .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }}
    .card-title {{ font-weight: 600; font-size: 15px; }}
    .card-meta {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
    .snippet {{ font-size: 13.5px; color: #334155; margin: 8px 0 0; }}
    .draft-body {{ background: #F8FAFC; border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; font-size: 12.5px; white-space: pre-wrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; margin: 10px 0 0; }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .badge {{ display: inline-block; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px; }}
    .badge-ok {{ background: var(--ok-bg); color: var(--ok-fg); }}
    .badge-warn {{ background: var(--warn-bg); color: var(--warn-fg); }}
    .badge-danger {{ background: var(--danger-bg); color: var(--danger-fg); }}
    .badge-neutral {{ background: var(--neutral-bg); color: var(--neutral-fg); }}
    .alert-box {{ border-radius: 12px; padding: 14px 16px; margin-bottom: 16px; border: 1px solid #FECACA; background: var(--danger-bg); }}
    .alert-title {{ font-weight: 700; color: var(--danger-fg); font-size: 14px; margin-bottom: 6px; }}
    .alert-box ul {{ margin: 0; padding-left: 18px; font-size: 13px; }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--line); border-radius: 12px; overflow: hidden; font-size: 13px; margin-bottom: 16px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line); vertical-align: top; }}
    th {{ background: #F8FAFC; font-size: 12px; color: var(--muted); font-weight: 600; }}
    tr:last-child td {{ border-bottom: none; }}
    .cap-bar {{ display: inline-block; width: 64px; height: 7px; background: #E2E8F0; border-radius: 999px; vertical-align: middle; margin-right: 6px; overflow: hidden; }}
    .cap-fill {{ height: 100%; background: var(--accent); }}
    .crm-controls {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px; }}
    .crm-search {{ flex: 1; min-width: 240px; padding: 9px 12px; border: 1px solid var(--line); border-radius: 8px; font-size: 14px; background: #fff; }}
    .filter-btn {{ padding: 6px 12px; border: 1px solid var(--line); border-radius: 999px; background: #fff; font-size: 12px; font-weight: 600; cursor: pointer; color: var(--muted); }}
    .filter-btn.active {{ background: var(--ink); color: #fff; border-color: var(--ink); }}
    .crm-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--line); }}
    .mini-list {{ margin: 0; padding-left: 16px; font-size: 12.5px; }}
    .mini-list li {{ margin-bottom: 4px; }}
    .ev-date {{ color: var(--muted); font-family: ui-monospace, monospace; font-size: 11.5px; margin-right: 4px; }}
    .manual-note {{ margin-top: 8px; padding: 8px 10px; border-radius: 8px; background: #FEFCE8; border: 1px solid #FEF08A; font-size: 12.5px; color: #713F12; }}
    .tag-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }}
    .tag {{ font-size: 11px; color: var(--muted); background: #F8FAFC; border: 1px solid var(--line); padding: 1px 7px; border-radius: 6px; }}
    .alias-note {{ color: var(--accent); font-weight: 500; }}
    .winner-list {{ margin: 10px 0 0; padding-left: 20px; font-size: 13px; }}
    .winner-list li {{ margin-bottom: 5px; }}
    .muted {{ color: var(--muted); }}
    code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; background: #F1F5F9; padding: 1px 5px; border-radius: 4px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>{esc(dash_title)}</h1>
        <div class="sub">{esc(biz.get('business_name', ''))} · {esc(biz.get('tagline', ''))} · Owner: {esc(biz.get('owner_name', ''))} ({esc(biz.get('owner_email', ''))}) · Updated {esc(ref_time[:16].replace('T', ' '))}</div>
      </div>
      <div class="pills">
        <span class="pill pill-mode">Mode: {esc(mode.upper())}</span>
        <span class="pill">Pack: {esc(biz.get('pack_id', 'workshop'))}</span>
        <span class="pill pill-guard">Draft-Only · Never Auto-Send</span>
      </div>
    </header>

    <section class="kpis">
      <div class="kpi {'kpi-danger' if security_items else ''}">
        <div class="kpi-label">Security Quarantine</div>
        <div class="kpi-val">{len(security_items)}</div>
        <div class="kpi-sub">Prompt-injection attempts blocked</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Open / Escalated Tickets</div>
        <div class="kpi-val">{len(open_tickets)} <span class="muted" style="font-size:14px">/ {len(escalated_tickets)} esc.</span></div>
        <div class="kpi-sub">Tracked in SQLite opc.db</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Ready-to-Send Drafts</div>
        <div class="kpi-val">{len(drafts)}</div>
        <div class="kpi-sub">Awaiting manual owner review</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Staged Payouts</div>
        <div class="kpi-val">${staged_total:.0f}</div>
        <div class="kpi-sub">{len(payouts)} item(s) in payout_queue</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Customer CRM</div>
        <div class="kpi-val">{len(profiles)} <span class="muted" style="font-size:14px">({vip_count} VIP)</span></div>
        <div class="kpi-sub">Total LTV ${total_ltv:,.0f} · {len(lotteries)} lottery run(s)</div>
      </div>
    </section>

    <nav class="tabs">
      <button class="tab-btn active" onclick="showTab('briefing', this)">1. Daily Briefing &amp; Drafts ({len(priority_items)})</button>
      <button class="tab-btn" onclick="showTab('ops', this)">2. Tickets, Payouts &amp; Lotteries ({len(tickets)})</button>
      <button class="tab-btn" onclick="showTab('crm', this)">3. Customer 360° CRM ({len(profiles)})</button>
    </nav>

    <section id="tab-briefing" class="panel active">
      {sec_html}
      <h2>Priority Inbox Triage</h2>
      {triage_html}
      <h2>Pending Gmail Drafts (Review &amp; Send Manually)</h2>
      {drafts_html}
      <h2>Catalog &amp; Session Availability</h2>
      <table>
        <thead><tr><th>ID</th><th>Session / Slot</th><th>Scheduled Date</th><th>Price</th><th>Occupancy</th><th>Status</th></tr></thead>
        <tbody>{''.join(catalog_rows)}</tbody>
      </table>
    </section>

    <section id="tab-ops" class="panel">
      <h2>Service Tickets &amp; Escalations</h2>
      <table>
        <thead><tr><th>Ticket</th><th>Category</th><th>Status</th><th>Subject &amp; Context</th><th>Order</th><th>Draft</th></tr></thead>
        <tbody>{''.join(ticket_rows)}</tbody>
      </table>
      <h2>Staged Reimbursement Payout Queue (No Live Transfers)</h2>
      {payouts_table_html}
      <h2>Verifiable Local Customer Lotteries</h2>
      {lotteries_html}
      <h2>Append-Only Audit Log (Latest 20)</h2>
      <table>
        <thead><tr><th>Timestamp</th><th>Action</th><th>Target</th><th>Result</th></tr></thead>
        <tbody>{audit_html_rows or '<tr><td colspan="4" class="muted">No mutations committed yet.</td></tr>'}</tbody>
      </table>
    </section>

    <section id="tab-crm" class="panel">
      <div class="crm-controls">
        <input id="crm-q" class="crm-search" type="search" placeholder="Search by name, primary email, alias email, company, tag, or owner note..." oninput="filterCRM()" />
        <button class="filter-btn active" onclick="setTier('ALL', this)">All ({len(profiles)})</button>
        <button class="filter-btn" onclick="setTier('VIP', this)">VIP ({vip_count})</button>
        <button class="filter-btn" onclick="setTier('Regular', this)">Regular</button>
        <button class="filter-btn" onclick="setTier('At-Risk', this)">At-Risk</button>
      </div>
      <div id="crm-list">{''.join(crm_cards)}</div>
    </section>
  </div>

  <script>
    let activeTier = 'ALL';
    function showTab(id, btn) {{
      document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById('tab-' + id).classList.add('active');
      btn.classList.add('active');
    }}
    function setTier(tier, btn) {{
      activeTier = tier;
      document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      filterCRM();
    }}
    function filterCRM() {{
      const q = (document.getElementById('crm-q').value || '').trim().toLowerCase();
      document.querySelectorAll('.crm-card').forEach(card => {{
        const tierOk = activeTier === 'ALL' || card.dataset.tier === activeTier;
        const textOk = !q || (card.dataset.search || '').includes(q);
        card.style.display = (tierOk && textOk) ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>
"""
    out = output_path or (get_dashboard_dir(mode) / "index.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page_html, encoding="utf-8")
    return out

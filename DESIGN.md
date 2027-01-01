# Technical Design (`DESIGN.md`)

`gmail-opc-agent` is a **local-first, zero-backend** customer service and CRM engine built around a clean separation of concerns: **LLMs handle natural-language understanding and orchestration**, while **deterministic local Python enforces business policies, state transitions, cryptography, and safety guardrails**.

![gmail-opc-agent Architecture Overview](docs/images/architecture_overview.jpg)

---

## 1. Core Architectural Layers

| Layer | Modules | Responsibilities |
| --- | --- | --- |
| **1. Mailbox Transport (MCP)** | `core/mailbox.py`, `mcp_servers/gmail_mcp.py` | Dual-mode mailbox abstraction (`--mode live` using Gmail REST API with `gmail.readonly` + `gmail.compose`; `--mode demo` using local JSON). Zero send/delete methods exist in code. |
| **2. Agent Skills (SOPs)** | `skills/*/SKILL.md` | Portable operational playbooks (`setup-opc-agent`, `daily-inbox-triage`, `reschedule-booking`, `process-reimbursement`, `lucky-customer-lottery`) compatible with Antigravity, Claude Code, Cursor, and Claude Desktop. |
| **3. Local Ops & Policy Engine (MCP)** | `core/policy.py`, `mcp_servers/opc_ops_mcp.py` | Deterministic policy evaluation (capacity, windows, VIP waivers, financial caps, serial-refund thresholds, prompt-injection scanning) and two-step guarded mutations (`confirm=false -> true`). |
| **4. Ledger, CRM & Static Console** | `core/db.py`, `core/crm.py`, `core/dashboard.py` | Local SQLite ledger (`opc.db`), multi-email alias resolution, persistent `manual_notes.json` overlay, append-only `audit_log`, and a self-contained 3-tab HTML dashboard (`dashboard/index.html`). |

---

## 2. Domain-Agnostic Data Model (SQLite `opc.db`)

All business domains (Online Workshop, Indie SaaS, Solo Consulting, Boutique E-Commerce) map cleanly onto 8 canonical tables in `core/db.py`:

- **`customers`**: `customer_id`, `name`, `primary_email` (unique), `aliases_json` (work/personal emails merged to one profile), `tier` (`VIP | Regular | New | At-Risk`), `company`, `tags_json`, `manual_notes`.
- **`catalog_items`**: `item_id`, `title`, `item_type`, `scheduled_date`, `capacity`, `booked_count`, `price`, `currency`, `status`.
- **`orders`**: `order_id`, `customer_id`, `item_id`, `scheduled_date`, `amount`, `status`, `purchased_at`, `refund_eligible_until`.
- **`tickets`**: `ticket_id`, `thread_id` (unique), `customer_id`, `order_id`, `category`, `priority`, `status`, `subject`, `summary`, `draft_id`, `sla_due_at`.
- **`service_events`**: Chronological per-customer service timeline (`order_placed`, `rescheduled`, `refund_staged`, `lottery_won`, `manual_note`, `draft_created`, `prompt_injection_blocked`).
- **`payout_queue`**: Staged reimbursements (`order_id` unique for double-refund idempotency) exported to `payouts_export.csv` for manual owner settlement.
- **`lottery_runs`**: Verifiable local draws (`campaign_id` unique, `seed`, `candidate_count`, `candidate_snapshot_sha256`, `winners_json`).
- **`audit_log`**: Append-only mutation log capturing `timestamp`, `actor`, `action`, `target_type`, `target_id`, `before_json`, `after_json`, and `confirmed`.

### Business Pack Decoupling (`packs/<domain>/`)
Business-specific terminology, policy thresholds (`free_window_hours`, `late_fee`, `auto_approve_max_amount`, `serial_refund_threshold`, `vip_weight`), triage keywords, and reply templates live exclusively inside `packs/<domain>/business.json` and `packs/<domain>/templates/`. The Python engine under `core/` and `mcp_servers/` never hardcodes domain rules.

---

## 3. MCP Server Tool Specifications

### A. Personal Gmail MCP (`mcp_servers/gmail_mcp.py`)
Protocol: Stdio JSON-RPC 2.0 (`2024-11-05`).
- `list_labels(include_system=false)`
- `search_threads(query, max_results=20)`
- `get_thread(thread_id, max_chars_per_message=4000)`
- `daily_triage_brief(days=7, max_threads=100)` — combines Gmail triage with CRM VIP lookup and prompt-injection detection.
- `list_drafts(max_results=30)`
- `create_draft(to, body, subject="", cc="", thread_id="")` — automatically threads replies (`Re:`, `In-Reply-To`, `References`) and skips duplicates when a draft already exists for `thread_id`.
- `update_draft(draft_id, to, body, subject="", cc="")`

### B. Local OPC Ops & CRM MCP (`mcp_servers/opc_ops_mcp.py`)
Protocol: Stdio JSON-RPC 2.0 (`2024-11-05`).
- **Read & Policy Evaluation**:
  - `lookup_customer(identifier)` — resolves ID, primary email, alias email, or name into a 360° profile (LTV, orders, tickets, 90-day refund count, risk flags, timeline).
  - `list_catalog_availability(only_open=true)`
  - `list_tickets(status="")`
  - `evaluate_reschedule(order_id, target_item_id)` — returns deterministic decision (`eligible_free`, `eligible_vip_waived`, `eligible_with_fee`, `target_full` + open `alternatives`).
  - `evaluate_reimbursement(order_id, requested_amount, reason, email_text)` — returns deterministic decision (`eligible_auto_stage`, `escalate_over_cap`, `escalate_serial_refunder`, `escalate_vip_exception`, `decline_past_window`, `escalate_security`, `already_processed`).
- **Two-Step Guarded Writes (`confirm=false` preview → `confirm=true` commit)**:
  - `reschedule_order(order_id, target_item_id, ticket_id="", confirm=false)`
  - `stage_reimbursement(order_id, reason, requested_amount, email_text="", ticket_id="", owner_override=false, confirm=false)`
  - `run_lottery_draw(campaign_id, campaign_name, num_winners=3, seed="", prize_description, create_winner_drafts=true, confirm=false)`
  - `update_customer_crm(customer_id, manual_note="", add_alias_email="", confirm=false)` — persists `manual_notes` to `manual_notes.json` overlay so notes survive database rebuilds.
  - `rebuild_dashboard()` — regenerates the static 3-tab HTML console (`dashboard/index.html`).

---

## 4. Multi-Step Local Calling Pattern (Verifiable Lottery)

Rather than asking an LLM to hallucinate random winners, `lucky-customer-lottery` demonstrates multi-step local deterministic calling:

![Verifiable Multi-Step Lucky Customer Draw Pipeline](docs/images/lottery_multistep_flow.jpg)

1. **CRM Filter (`core/crm.py:query_lottery_candidates`)**: Deterministically computes eligible customers and exact exclusion reasons (`open_dispute_or_security_flag`, `pending_refund_payout`, `serial_refunder_90d`, `won_within_6_months`, `ltv_below_min`), then hashes the sorted candidate list (`candidate_snapshot_sha256`).
2. **Seeded Weighted Draw (`core/crm.py:draw_verifiable_winners`)**: Derives a PRNG seed via `SHA-256(seed)` and performs weighted sampling without replacement (`vip_weight = 2`). Identical seed + identical pool always reproduces identical winners.
3. **Human Approval Gate**: `confirm=false` prints the candidate hash, exclusions, and proposed winners.
4. **Commit + Batch Drafts**: `confirm=true` writes `lottery_runs/<campaign_id>.json`, records `lottery_won` events in CRM, logs to `audit_log`, and creates personalized Gmail Drafts for each winner.

---

## 5. Connecting MCP Clients

Add both local Stdio MCP servers to your coding agent configuration (Antigravity `~/.gemini/config/mcp_config.json`, Claude Code `.mcp.json`, Cursor, or Claude Desktop):

```json
{
  "mcpServers": {
    "gmail": {
      "command": "/ABSOLUTE/PATH/TO/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/TO/gmail-opc-agent/mcp_servers/gmail_mcp.py", "--mode", "live"]
    },
    "opc": {
      "command": "/ABSOLUTE/PATH/TO/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/TO/gmail-opc-agent/mcp_servers/opc_ops_mcp.py", "--mode", "live"]
    }
  }
}
```

> **Note on Local Simulated Sandboxes**: When running with `--mode demo`, `core/config.py` routes all runtime files (`data/`, `dashboard/`, `reports/`) into `simulated/` (git-ignored) so synthetic data never mixes with live production data or enters Git history.

---

## 6. Repository Layout

```text
gmail-opc-agent/
├── README.md                   # Non-technical overview, CraftLab example & simple quickstart
├── DESIGN.md                   # This document (technical architecture & MCP contracts)
├── PRODUCT.md                  # Product vision, OPC personas & roadmap
├── SECURITY.md                 # Threat model, guardrails & prompt-injection defense
├── core/                       # Domain-agnostic Python engine
├── mcp_servers/                # Local Stdio MCP servers (gmail_mcp.py & opc_ops_mcp.py)
├── skills/                     # Portable SKILL.md SOPs (setup, triage, reschedule, reimburse, lottery)
├── packs/                      # Reusable business pack configs & reply templates
│   ├── workshop/               # CraftLab Online Workshop config + templates
│   ├── saas_starter/           # Indie SaaS starter config
│   ├── consulting_starter/     # Solo Consulting starter config
│   └── ecommerce_starter/      # Boutique E-Commerce starter config
├── scripts/                    # CLI runners (run_daily_briefing.py, run_lottery.py)
└── docs/                       # Diagrams, adaptation cookbook & Gmail OAuth setup guide
```

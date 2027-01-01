---
name: lucky-customer-lottery
description: >-
  Execute a verifiable multi-step local customer lottery: (1) filter eligible
  customers from SQLite CRM + service records (excluding open disputes, pending
  refunds, serial refunders, and recent winners; applying VIP weight), (2) run
  a deterministic SHA-256 seeded draw locally (NEVER let the LLM guess random
  names), (3) preview winners at a human approval gate, and (4) commit the
  audit proof JSON, log CRM events, and batch-create personalized Gmail drafts.
---

# Skill: Verifiable Lucky Customer Lottery (Multi-Step Local Calling)

## Why Local Deterministic Calling (Not LLM Randomness)?
LLMs are biased and non-reproducible when asked to "pick 3 random customers." Instead, the coding agent orchestrates a **4-step deterministic local pipeline** where every candidate exclusion, weight, random seed, and winner is cryptographically auditable.

## Multi-Step Procedure
1. **Step 1 — Preview Candidate Pool & Seeded Draw (`confirm=false`)**:
   - Call `opc:run_lottery_draw(campaign_id="LOT-2027-Q1", campaign_name="Q1 2027 CraftLab Lucky Draw", num_winners=3, seed="craftlab-2027-q1-public-seed", prize_description="...", confirm=false)`.
   - Inspect the returned preview:
     - `eligible_count` & `candidate_snapshot_sha256` (proves the exact candidate snapshot).
     - `excluded_sample` (confirms why customers with recent wins, serial refunds, or security flags were excluded).
     - `winners` (ranked winners with tier, LTV, order count, and weight).
2. **Step 2 — Human Approval Gate**:
   - Show the owner the exact `seed`, `candidate_snapshot_sha256`, excluded reasons, and proposed winner cards.
   - Wait for explicit owner confirmation before committing!
3. **Step 3 — Commit Proof, CRM Events & Batch Winner Drafts (`confirm=true`)**:
   - Call `opc:run_lottery_draw(..., create_winner_drafts=true, confirm=true)`.
   - Locally this atomically:
     - Saves the immutable proof JSON to `data/lottery_runs/<campaign_id>.json`.
     - Inserts `lottery_runs` (idempotent by `campaign_id` — cannot double-draw!).
     - Appends a `lottery_won` event to each winner's CRM `service_timeline` (activating the 6-month cooldown automatically).
     - Creates personalized Gmail Drafts for each winner via `gmail_mcp` (draft-only — never auto-sent!).
4. **Step 4 — Refresh Console**:
   - Call `opc:rebuild_dashboard` so the committed draw, proof hash, winner CRM badges, and ready-to-send drafts appear in `dashboard/index.html`.

# Adapting `gmail-opc-agent` to Your One-Person Company

The entire core engine (`core/` + `mcp_servers/`) is domain-agnostic. You do **not** need to modify Python code to move from the default **Online Workshop** demo to **Indie SaaS**, **Solo Consulting**, or **Boutique E-Commerce**.

## 3-Step Adaptation Guide (10 Minutes)

### Step 1: Clone the closest starter pack
```bash
cp -r packs/saas_starter packs/my_opc          # or consulting_starter / ecommerce_starter
cp -r packs/workshop/templates packs/my_opc/templates
```

### Step 2: Edit `packs/my_opc/business.json`
Customize four clean blocks:
1. **Identity & Terminology**: `business_name`, `owner_name`, `owner_email`, and `terminology` (`customer`, `catalog_item`, `order`).
2. **`policies.reschedule`**: `free_window_hours`, `late_fee`, `vip_waives_late_fee`.
3. **`policies.reimbursement`**: `auto_approve_max_amount`, `serial_refund_window_days`, `serial_refund_threshold`, `vip_past_window_escalates`.
4. **`triage` keywords**: add your domain's refund/reschedule/urgent words and bulk sender filters.

### Step 3: Edit reply templates & activate your pack
1. Customize the 5 plain-text templates under `packs/my_opc/templates/`.
2. Copy `config.example.json` to `config.json` and set:
   ```json
   {
     "mode": "live",
     "active_pack": "my_opc",
     "owner_name": "Your Name",
     "owner_email": "support@yourdomain.com"
   }
   ```
3. Import your existing customers/orders into `data/opc.db`, keeping your personal notes in `data/manual_notes.json` so they persist across every database rebuild.

---

## Domain Mapping Cheat Sheet

| Business Type | `catalog_items` rows | `reschedule-booking` skill | `process-reimbursement` skill | `lucky-customer-lottery` skill |
| --- | --- | --- | --- | --- |
| **Online Workshop** (`packs/workshop`) | Upcoming cohort sessions with seat limits | Move participant to another cohort date | Refund cancelled seat / enterprise invoice adjustment | Draw alumni for a free future workshop seat |
| **Indie SaaS** (`packs/saas_starter`) | Plan tiers or onboarding call slots | Move billing renewal date or onboarding call | Prorated refund or duplicate charge reimbursement | Draw active Pro subscribers for annual credit or beta access |
| **Solo Consulting** (`packs/consulting_starter`) | Weekly advisory calendar slots | Reschedule 1:1 client session (>48h free, VIP waived) | Retainer adjustment or travel expense reimbursement | Draw past clients for a complimentary 60-min strategy session |
| **Boutique E-Commerce** (`packs/ecommerce_starter`) | Weekly roast/dispatch fulfillment batches | Hold/delay shipment or change delivery date | Damaged-item or return reimbursement (staged to CSV) | Draw repeat buyers for a limited-edition gift box |

## Adding a New Repetitive Skill
Create `skills/<your-skill>/SKILL.md` documenting:
1. Which read tools to call first (`gmail:get_thread`, `opc:lookup_customer`, `gmail:list_drafts`).
2. Which deterministic policy rule or local script checks eligibility.
3. The two-step `confirm=false` preview -> `confirm=true` commit guardrail (if mutating local state).
4. Which reply template to save via `gmail:create_draft` (never auto-send!).

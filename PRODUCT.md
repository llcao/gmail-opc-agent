# Product Vision & Roadmap (`PRODUCT.md`)

## 1. The Problem for One-Person Companies (OPCs)

Solo founders, indie makers, educators, consultants, and micro-brand owners all hit the same operational wall once they cross ~20–50 paying customers:

- **Inbox overload**: Customer reschedules, refund requests, invoice inquiries, and VIP follow-ups get buried in personal Gmail alongside newsletters and automated alerts.
- **Zero customer memory**: Without a CRM, you forget that the person emailing from a work address is actually a repeat VIP who bought three times from their personal Gmail — or that another requester already refunded twice last quarter.
- **SaaS tool bloat**: Traditional help desks + CRMs (Zendesk, Intercom, HubSpot) cost **$100–$300+/month**, lock your customer history in a vendor cloud, and take days to configure for a team of one.
- **Unsafe AI bots**: Turning on an autonomous "AI auto-reply" bot risks hallucinating policy promises, double-refunding orders, or falling for prompt-injection attacks.

## 2. Product Thesis

**Your personal Gmail + a coding agent + a local SQLite database is all an OPC needs to run a calm, $0/month Customer Service & CRM operation.**

`gmail-opc-agent` is designed around four core product principles:
1. **$0 Infrastructure & Zero Lock-In**: Runs locally on your own machine using free personal Gmail OAuth and plain SQLite + HTML files you own forever.
2. **Human-in-the-Loop by Default**: The agent does 90% of the tedious lookup, verification, and drafting work — **you** make the final click to send emails and execute staged payouts.
3. **CRM & Service Records as One Loop**: Every support email enriches the customer's 360° profile (LTV, refund risk, service timeline, owner notes), and every CRM insight immediately improves the next support reply (e.g., automatic VIP late-fee waivers).
4. **One Engine, Many OPC Businesses**: Start with a concrete reference business (**CraftLab Online Workshops**), then adapt to **Indie SaaS**, **Solo Consulting**, or **Boutique E-Commerce** by editing one business pack folder.

---

## 3. Target OPC Personas & Use Cases

| Persona | Typical Daily Pain | How `gmail-opc-agent` Helps |
| --- | --- | --- |
| **Online Workshop / Cohort Instructor** *(Flagship Example: CraftLab Online)* | Cohort date changes, seat limits, refund cutoffs, invoice requests, alumni rewards | Checks seat capacity + 48h/VIP rules, drafts replies, stages eligible refunds, runs fair alumni lucky draws |
| **Indie SaaS Founder** (`packs/saas_starter`) | Renewal date tweaks, prorated refunds, duplicate charges, Pro-user giveaways | Evaluates refund caps & serial-refund risk, drafts accurate billing replies, tracks enterprise VIP notes |
| **Solo Consultant / Advisor** (`packs/consulting_starter`) | Rescheduling client calls across time zones, retainer/travel reimbursements, VIP follow-ups | Enforces 48h notice with VIP courtesy waivers, logs client touchpoints in CRM, preserves private notes |
| **Boutique E-Commerce Owner** (`packs/ecommerce_starter`) | Delivery window changes, damaged-box claims, repeat-buyer loyalty campaigns | Stages verified claims to payout CSV, flags suspicious serial claims, runs verifiable repeat-buyer draws |

---

## 4. Product Roadmap

### Phase 1 — Core OPC Foundation *(Current Release)*
- [x] Draft-only Personal Gmail MCP (`--mode live` & `--mode demo`) with duplicate-draft protection
- [x] Domain-agnostic SQLite ledger (`customers`, `catalog_items`, `orders`, `tickets`, `service_events`, `payout_queue`, `lottery_runs`, `audit_log`)
- [x] Deterministic Policy-as-Code engine (reschedule windows, VIP waivers, reimbursement caps, serial-refund risk, prompt-injection defense)
- [x] 4 portable Agent Skills (`daily-inbox-triage`, `reschedule-booking`, `process-reimbursement`, `lucky-customer-lottery`)
- [x] Customer 360° CRM with multi-email alias merging & persistent `manual_notes.json` overlay
- [x] Zero-backend 3-tab static HTML Command Center (`dashboard/index.html`)
- [x] 4 Business Packs (`workshop` flagship + `saas_starter`, `consulting_starter`, `ecommerce_starter`)

### Phase 2 — Solo-Founder Ergonomics & Importers *(Next)*
- [ ] **CSV / Stripe / Gumroad / LemonSqueezy Importers**: One-command sync of historical customers and orders into `opc.db` without needing paid webhook servers.
- [ ] **Invoice & Receipt Skill (`generate-invoice`)**: Auto-generate clean PDF/HTML VAT invoices from order records and attach instructions to Gmail Drafts.
- [ ] **Scheduled Morning Digest (`launchd` / `cron`)**: Local 07:00 AM daily runner with macOS desktop notification banner and weekly 7-tab briefing archive.
- [ ] **Multi-Language Reply Packs**: Out-of-the-box bilingual (EN / ZH) templates and dashboard chrome toggle.

### Phase 3 — Ecosystem & Community Skills *(Future)*
- [ ] **Calendar Availability Adapter (Optional)**: Read-only Google Calendar / Cal.com connector for solo consultants.
- [ ] **Customer Health & Renewal Radar**: Proactive outreach drafts for VIP customers approaching renewal or 90-day inactivity.
- [ ] **Community Business Pack Registry**: Contributed packs for newsletters, design agencies, tutors, and micro-agencies.

---

## 5. Explicit Non-Goals

To keep the system trustworthy, lightweight, and $0/month, `gmail-opc-agent` intentionally avoids:
- **No autonomous email sending**: Sending external emails will always require human review in Gmail Drafts.
- **No live payment API execution**: Reimbursements are staged into local CSV/queues, never wired to live bank/Stripe transfer endpoints.
- **No hosted multi-tenant SaaS backend**: Everything stays local-first so solo founders own 100% of their customer data and pay zero recurring fees.

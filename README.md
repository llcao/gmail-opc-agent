English | [繁體中文（香港）](README.zh-HK.md)

# gmail-opc-agent

**Run your One-Person Company (OPC) CRM + Customer Service directly on your own Gmail — at $0/month.**

No Zendesk. No HubSpot. No monthly SaaS bills. No complicated web admin panels.
Just your personal **Gmail**, a **coding agent** (Antigravity, Claude Code, Cursor, or Claude Desktop), and a **local dashboard** on your own computer.

- **Zero SaaS cost ($0)** — runs locally on your Mac/PC using your free personal Gmail account.
- **CRM + Customer Service in one place** — remembers every customer, their past orders, VIP status, alternate work/personal emails, and your private notes.
- **You stay 100% in control** — the agent prepares replies in **Gmail Drafts** and queues refunds locally; it **never** sends an email or moves money without you.
- **Easy to use** — ask in plain language, review the drafts in Gmail, and click Send.

![gmail-opc-agent 30-Second Demo](docs/images/demo.gif)

---

## Why Gmail + a Coding Agent?

Most customer service tools force you to pay for yet another inbox and copy customer context across platforms. `gmail-opc-agent` is built directly on **Gmail** because:

- **Gmail's API is remarkably powerful (and free)** — Google provides structured access to search queries, full conversation threads, labels, and native **Gmail Drafts** on your existing personal account at $0 cost.
- **Coding Agent + Gmail API is extraordinarily powerful** — on its own, Gmail is just an inbox. Pair the Gmail API with a modern coding agent (Antigravity, Claude Code, ChatGPT, or Cursor), and plain-language instructions immediately turn into real workflows: reading threads, looking up your local CRM, checking refund/reschedule policies, running local scripts, and saving ready-to-send replies straight into your Gmail Drafts.
- **Zero lock-in, full control** — you keep using the Gmail interface you already know, all customer records stay in a local database on your own computer, and nothing is ever sent until you review and click Send.

---

## OPC Example: CraftLab Workshop

Imagine you run **CraftLab Online**, a one-person online workshop studio. Every morning, your inbox has reschedule requests, refund questions, VAT invoice emails, and newsletters mixed together.

Instead of spending an hour digging through old threads and spreadsheets, you simply say:
> *"Check my morning inbox and prepare today's customer replies."*

Here is what `gmail-opc-agent` handles for you automatically:

1. **Change a customer's date (with VIP care)**
   - A repeat VIP participant asks to move tomorrow's session to next week.
   - The agent looks up her **CRM profile** (even if she wrote from her work email instead of her personal Gmail), sees she is a VIP, checks seat availability, waives the late-reschedule fee per your policy, previews the update for your approval, and saves a warm reply in **Gmail Drafts**.
   - If the requested session is full, it automatically lists the closest open dates in the draft.

2. **Handle refunds & reimbursements safely**
   - Small, eligible refunds inside your 14-day window are staged into a local payout list (never auto-transferred) with a ready-to-send confirmation draft.
   - Large refunds, past-window VIP requests, or repeat refunders caught in your CRM are **flagged for your personal decision** instead of being auto-approved.

3. **Reward loyal customers with a fair Lucky Draw**
   - At the end of the quarter, ask: *"Pick 3 lucky past participants for a free workshop seat."*
   - Your local CRM filters out recent winners and open disputes, gives VIPs double weight, runs a fair verifiable draw on your machine, and drafts a personalized congratulation email for each winner.

4. **Check everything in one local Dashboard**
   - Open `dashboard/index.html` in your browser to see your **Daily Briefing & Drafts**, **Open Tickets & Payout Queue**, and a searchable **Customer 360° CRM** with full service history and your private owner notes.

![CraftLab Online Dashboard: CRM + Customer Service](docs/images/dashboard_preview.jpg)

> **Running a SaaS, Consulting Practice, or E-Commerce Store instead?**
> Swap one config folder under `packs/` (`saas_starter`, `consulting_starter`, or `ecommerce_starter`) — no core code changes needed. See [docs/adapt_your_business.md](docs/adapt_your_business.md).

---

## Easy Install & Use (Let Your Coding Agent Do the Setup!)

Just open **Antigravity, Claude Code, ChatGPT or Cursor** and paste this one sentence:

> **Copy & paste into your coding agent:**
> ```text
> Clone https://github.com/llcao/gmail-opc-agent and follow skills/setup-opc-agent/SKILL.md to install it for me, customize it for my business, connect my personal Gmail, and open my local CRM + Customer Service dashboard.
> ```

Your coding agent will automatically:
1. Clone the repo and install the local Python environment.
2. Ask you 3 plain-language questions about your business (name, type, and refund/reschedule rules) and create your custom config pack.
3. Wire up the `gmail` and `opc` MCP tools for you.
4. Walk you through the single free Google OAuth click in your browser (strictly **read + draft only** — see [docs/gmail_oauth_setup.md](docs/gmail_oauth_setup.md)).
5. Run your first morning check and open `dashboard/index.html`.

### Daily Use — Just Talk to Your Agent
Once installed, run your customer service in plain language:

- *"Check my morning inbox and prepare today's customer drafts."*
- *"Help me move this customer's booking date and preview the change first."*
- *"Check whether this refund request fits our policy and CRM history."*
- *"Preview a quarterly lucky draw for 3 loyal customers."*

Then open Gmail **Drafts** to review and click **Send**, or open `dashboard/index.html` to browse your CRM and open tickets.

<details>
<summary><strong>Prefer manual terminal installation? (Click to expand)</strong></summary>

```bash
git clone https://github.com/llcao/gmail-opc-agent.git
cd gmail-opc-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1. Save your free Google Desktop OAuth file as credentials.json (see docs/gmail_oauth_setup.md)
python3 mcp_servers/gmail_mcp.py auth

# 2. Copy config.example.json -> config.json (set "mode": "live") and customize packs/workshop/business.json
# 3. Register mcp_servers/gmail_mcp.py and mcp_servers/opc_ops_mcp.py in your coding agent (see DESIGN.md)

# 4. Run daily triage & open the local 3-tab dashboard
python3 scripts/run_daily_briefing.py --mode live
open dashboard/index.html
```

</details>

---

## Tested in Practice

> **Note:** This repository was developed and tested end-to-end with **Antigravity + Gemini Neon**. All CraftLab Workshop examples and dashboard previews shown here use **simulated data** (no real personal or customer data is included). The same architecture, draft-only Gmail MCP, skills, and local CRM workflows have been thoroughly tested on my own real-world email and operational problems and work reliably in daily use.

## Learn More

- **[DESIGN.md](DESIGN.md)** — System architecture, MCP tools, SQLite CRM schema, Agent Skills, and client setup snippets.
- **[PRODUCT.md](PRODUCT.md)** — Product philosophy, OPC personas, swappable business packs, and roadmap.
- **[SECURITY.md](SECURITY.md)** — Safety guardrails, draft-only Gmail guarantee, prompt-injection defense, and privacy model.
- **[docs/adapt_your_business.md](docs/adapt_your_business.md)** — 10-minute guide to adapting CraftLab Online to SaaS, Consulting, or E-Commerce.
- **[docs/gmail_oauth_setup.md](docs/gmail_oauth_setup.md)** — Step-by-step free personal Gmail OAuth setup.

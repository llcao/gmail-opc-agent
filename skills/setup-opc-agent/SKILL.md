---
name: setup-opc-agent
description: >-
  Guided zero-friction installation and onboarding for gmail-opc-agent: set up
  the local Python environment, interview the solo founder about their business
  (Workshop, SaaS, Consulting, or E-Commerce), create their customized business
  pack, configure the Gmail & OPC MCP servers in the user's coding agent, guide
  the one-time Google OAuth login, and verify the local 3-tab HTML dashboard.
---

# Skill: Install & Set Up `gmail-opc-agent`

Use this skill whenever a user asks you to install, configure, or onboard `gmail-opc-agent` on their computer. Handle all terminal, Python, config, and MCP wiring automatically so non-technical founders only need to answer a few plain-language questions and click **Allow** in their browser once for Gmail OAuth.

## What You Automate vs. What the Founder Does
- **You handle automatically**: Python venv setup, `pip install -r requirements.txt`, creating `config.json`, tailoring `packs/<their-business>/business.json` + templates, wiring `gmail` and `opc` MCP entries, running `gmail_mcp.py auth`, running the first triage, and opening `dashboard/index.html`.
- **Founder does manually (for security)**: Creating/downloading their personal Google OAuth `credentials.json` (guided step-by-step from `docs/gmail_oauth_setup.md`) and clicking **Allow** in the browser popup.

## Step-by-Step Onboarding Procedure

1. **Verify Environment & Install Dependencies**:
   - Confirm Python 3.10+ is installed (`python3 --version`).
   - Inside the repo root, create a virtual environment and install dependencies:
     ```bash
     python3 -m venv .venv
     ./.venv/bin/pip install -r requirements.txt
     ```

2. **Quick 3-Question Business Interview (Plain Language)**:
   Ask the user concisely (no jargon):
   - **Business name & type**: Online Workshop, Indie SaaS, Solo Consulting, Boutique E-Commerce, or other?
   - **Owner name & Gmail address** (the inbox they use for customer emails).
   - **Two simple rules**: (a) Refund auto-stage threshold (default `$100`) & refund window (default `14 days`); (b) Free reschedule notice window (default `48 hours`, VIPs waived?).

3. **Create Their Customized Business Pack & `config.json`**:
   - Clone the closest starter under `packs/` (`workshop`, `saas_starter`, `consulting_starter`, or `ecommerce_starter`) into `packs/<slug>/` (including `templates/` from `packs/workshop/templates/` if the starter pack does not have them yet).
   - Populate `packs/<slug>/business.json` with their answers and clean `dashboard_title` (e.g., `"<Business> Dashboard: CRM + Customer Service"`).
   - Copy `config.example.json` to `config.json`, setting `"active_pack": "<slug>"`, `"owner_name"`, `"owner_email"`, and `"mode": "live"`.

4. **Wire Up the Local MCP Servers**:
   - Detect which coding agent the user is running (Antigravity `~/.gemini/config/mcp_config.json`, Claude Code `.mcp.json`, Cursor `.cursor/mcp.json`, or Claude Desktop) and add/update the two `mcpServers` entries (`gmail` and `opc`) pointing to `<repo>/.venv/bin/python` and `<repo>/mcp_servers/gmail_mcp.py` / `opc_ops_mcp.py` with `"--mode", "live"`.
   - Always preview the exact config change before overwriting an existing global MCP config file.

5. **Guide the One-Time Personal Gmail OAuth Login**:
   - Check if `credentials.json` exists in the repo root.
   - If missing, walk the user through the 4 short steps in `docs/gmail_oauth_setup.md` and wait until they save `credentials.json` (then enforce `chmod 600 credentials.json`).
   - Run `./.venv/bin/python mcp_servers/gmail_mcp.py auth` so their browser opens for the one-time **draft-only** (`gmail.readonly` + `gmail.compose`) consent click.

6. **Verify & Launch Dashboard**:
   - Run `./.venv/bin/python scripts/run_daily_briefing.py --mode live --days 3`.
   - Verify `dashboard/index.html` is generated and open it (or share the clickable `file://` link).
   - Remind the user: restart their coding agent session if needed so the newly registered `gmail` and `opc` MCP tools appear, and reassure them that the agent **never auto-sends emails or moves real money**.

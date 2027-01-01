# Live Personal Gmail OAuth Setup (`--mode live`)

> **Skip this entirely if you only want to try the zero-GCP `--mode demo` sandbox.**

When you are ready to connect your real personal Gmail account, `gmail-opc-agent` uses a free Google Cloud Desktop OAuth app with strictly minimal scopes:
- `https://www.googleapis.com/auth/gmail.readonly` (search & read)
- `https://www.googleapis.com/auth/gmail.compose` (save drafts only — no send or delete methods exist in code)

## 1. Create a Free GCP OAuth Desktop Client
1. Open [Google Cloud Console](https://console.cloud.google.com/projectcreate) and create a project (e.g., `Gmail-OPC-Agent`).
2. Enable the **Gmail API** in [APIs & Services → Library](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
3. Configure **Google Auth Platform → Audience**:
   - Choose **External**.
   - Under **Test users**, add your own Gmail address (required to avoid `403 access_denied`).
4. Go to **Clients → Create Client → Desktop app**, download the JSON, and save it in the repository root as `credentials.json` with strict permissions:
   ```bash
   mv ~/Downloads/client_secret_*.json credentials.json
   chmod 600 credentials.json
   ```

## 2. Install Live Dependencies & Authorize Once
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 mcp_servers/gmail_mcp.py auth
```
- When Google shows *"Google hasn't verified this app"* (normal for personal test apps), click **Advanced → Continue**.
- A `token.json` (`chmod 600`) is saved locally and git-ignored. (Note: GCP apps in *Testing* status expire refresh tokens after ~7 days; delete `token.json` and re-run `auth` whenever prompted.)

## 3. Switch Config & MCP to `--mode live`
1. Copy `config.example.json` to `config.json` and set `"mode": "live"`.
2. Update your coding agent MCP config to pass `"--mode", "live"`.
3. Optionally schedule `scripts/run_daily_briefing.py --mode live` via cron or macOS `launchd` at 07:00 daily.

## Security Hygiene
- `credentials.json`, `token.json`, `config.json`, `data/`, and `dashboard/` are all excluded in `.gitignore`.
- Revoke access at any time from [Google Account Permissions](https://myaccount.google.com/permissions).

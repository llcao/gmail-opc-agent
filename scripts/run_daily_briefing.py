#!/usr/bin/env python3
"""Deterministic daily 07:00 briefing runner (for manual execution, cron, or macOS launchd)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config import get_reports_dir, load_app_config, load_business_pack
from core.dashboard import build_dashboard
from core.db import OPCDatabase
from core.mailbox import get_mailbox


def main() -> None:
    parser = argparse.ArgumentParser(description="Run daily OPC inbox triage & rebuild static HTML dashboard")
    parser.add_argument("--mode", choices=["demo", "live"], default=None, help="Override config mode")
    parser.add_argument("--days", type=int, default=None, help="Lookback window in days")
    args = parser.parse_args()

    app_cfg = load_app_config()
    biz = load_business_pack()
    mode = args.mode or app_cfg.get("mode", "demo")
    db = OPCDatabase(mode=mode)
    days = args.days or int(app_cfg.get("lookback_days", 7))

    mb = get_mailbox(mode=mode, db=db, business_cfg=biz)
    triage = mb.daily_triage_brief(days=days, max_threads=int(app_cfg.get("max_threads", 100)))

    reports_dir = get_reports_dir(mode)
    reports_dir.mkdir(parents=True, exist_ok=True)
    out_json = reports_dir / "latest_triage.json"
    out_json.write_text(json.dumps(triage, ensure_ascii=False, indent=2), encoding="utf-8")

    dash_path = build_dashboard(db=db, business_cfg=biz, mail_mode=mode)
    c = triage.get("counts", {})
    print(f"[{biz['business_name']}] Daily Triage Complete ({mode} mode)")
    print(
        f"  Security alerts: {c.get('security_alert', 0)} | "
        f"Reimbursements: {c.get('action_reimbursement', 0)} | "
        f"Reschedules: {c.get('action_reschedule', 0)} | "
        f"VIP/Urgent: {c.get('vip_urgent', 0)} | "
        f"Drafts ready: {c.get('drafts', 0)}"
    )
    print(f"  Triage JSON : {out_json}")
    print(f"  Dashboard   : {dash_path}")


if __name__ == "__main__":
    main()

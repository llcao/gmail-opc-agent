#!/usr/bin/env python3
"""Standalone verifiable multi-step local Lucky Customer Lottery runner.

Demonstrates why auditable random draws belong in local deterministic code rather than LLM guesses.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config import load_business_pack
from core.dashboard import build_dashboard
from core.db import OPCDatabase
from mcp_servers.opc_ops_mcp import op_run_lottery_draw


def main() -> None:
    parser = argparse.ArgumentParser(description="Run verifiable local lucky customer lottery")
    parser.add_argument("--campaign-id", required=True, help="Unique campaign ID (e.g., LOT-2027-Q1)")
    parser.add_argument("--name", default="Q1 2027 CraftLab Lucky Participant Draw")
    parser.add_argument("--winners", type=int, default=3)
    parser.add_argument("--seed", default="craftlab-2027-q1-public-seed")
    parser.add_argument("--prize", default="a complimentary seat at any upcoming CraftLab workshop")
    parser.add_argument("--no-drafts", action="store_true", help="Skip creating Gmail drafts for winners")
    parser.add_argument("--confirm", action="store_true", help="Commit draw, write proof JSON & create drafts (default: preview only)")
    parser.add_argument("--mode", choices=["demo", "live"], default=None)
    args = parser.parse_args()

    db = OPCDatabase(mode=args.mode)
    biz = load_business_pack()
    res = op_run_lottery_draw(
        db,
        biz,
        campaign_id=args.campaign_id,
        campaign_name=args.name,
        num_winners=args.winners,
        seed=args.seed,
        prize_description=args.prize,
        create_winner_drafts=not args.no_drafts,
        confirm=args.confirm,
        mail_mode=args.mode,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.confirm and res.get("status") == "committed":
        dash = build_dashboard(db=db, business_cfg=biz, mail_mode=args.mode)
        print(f"\nDashboard updated: {dash}")


if __name__ == "__main__":
    main()

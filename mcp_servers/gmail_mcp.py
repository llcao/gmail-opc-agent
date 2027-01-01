#!/usr/bin/env python3
"""Local Stdio MCP Server for Personal Gmail (Dual-Mode: --mode demo | live).

Strictly read-only + draft-only (`gmail.readonly` + `gmail.compose`):
- NEVER exposes send_email, trash, or delete endpoints in code.
- Works out of the box in `--mode demo` with zero GCP credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config import load_business_pack
from core.db import OPCDatabase
from core.mailbox import LiveGmailMailbox, get_mailbox

SERVER_INFO = {"name": "gmail-opc-mailbox-mcp", "version": "1.0.0"}
SUPPORTED_PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "list_labels",
        "description": "List Gmail labels (user labels and optionally system labels) with thread/unread counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_system": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "search_threads",
        "description": "Search Gmail threads using Gmail query syntax (e.g., 'is:unread', 'label:Reschedule', 'from:maya').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": "is:unread"},
                "max_results": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "get_thread",
        "description": "Read full plain-text bodies of every message in a Gmail thread by thread_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string"},
                "max_chars_per_message": {"type": "integer", "default": 4000},
            },
            "required": ["thread_id"],
        },
    },
    {
        "name": "daily_triage_brief",
        "description": "Run personalized daily OPC inbox triage cross-referenced with CRM VIP tiers, policies, and prompt-injection security alerts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "default": 7},
                "max_threads": {"type": "integer", "default": 100},
            },
        },
    },
    {
        "name": "list_drafts",
        "description": "List existing Gmail drafts (ALWAYS call before create_draft to avoid duplicates).",
        "inputSchema": {
            "type": "object",
            "properties": {"max_results": {"type": "integer", "default": 30}},
        },
    },
    {
        "name": "create_draft",
        "description": "Save a properly threaded reply draft in Gmail Drafts (NEVER auto-sends). Skips duplicates if a draft already exists for thread_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "cc": {"type": "string", "default": ""},
                "subject": {"type": "string", "default": ""},
                "body": {"type": "string"},
                "thread_id": {"type": "string", "default": ""},
            },
            "required": ["to", "body"],
        },
    },
    {
        "name": "update_draft",
        "description": "Update an existing Gmail draft in-place by draft_id (NEVER auto-sends).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "draft_id": {"type": "string"},
                "to": {"type": "string"},
                "cc": {"type": "string", "default": ""},
                "subject": {"type": "string", "default": ""},
                "body": {"type": "string"},
            },
            "required": ["draft_id", "to", "body"],
        },
    },
]


def dispatch_tool(tool_name: str, args: dict[str, Any], *, mode: str | None = None) -> dict[str, Any]:
    db = OPCDatabase(mode=mode)
    biz = load_business_pack()
    mb = get_mailbox(mode=mode, db=db, business_cfg=biz)

    if tool_name == "list_labels":
        return mb.list_labels(include_system=bool(args.get("include_system", False)))
    if tool_name == "search_threads":
        return mb.search_threads(
            query=str(args.get("query", "")),
            max_results=int(args.get("max_results", 20)),
        )
    if tool_name == "get_thread":
        return mb.get_thread(
            thread_id=str(args["thread_id"]),
            max_chars_per_message=int(args.get("max_chars_per_message", 4000)),
        )
    if tool_name == "daily_triage_brief":
        return mb.daily_triage_brief(
            days=int(args.get("days", 7)),
            max_threads=int(args.get("max_threads", 100)),
        )
    if tool_name == "list_drafts":
        return mb.list_drafts(max_results=int(args.get("max_results", 30)))
    if tool_name == "create_draft":
        return mb.create_draft(
            to=str(args["to"]),
            body=str(args["body"]),
            subject=str(args.get("subject", "")),
            cc=str(args.get("cc", "")),
            thread_id=str(args.get("thread_id", "")),
        )
    if tool_name == "update_draft":
        return mb.update_draft(
            draft_id=str(args["draft_id"]),
            to=str(args["to"]),
            body=str(args["body"]),
            subject=str(args.get("subject", "")),
            cc=str(args.get("cc", "")),
        )
    raise KeyError(f"Unknown tool: {tool_name}")


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run_mcp_loop(mode: str | None = None) -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
            continue

        req_id = req.get("id")
        if req_id is None:
            continue
        method = req.get("method")
        params = req.get("params") or {}

        if method == "initialize":
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": params.get("protocolVersion") or SUPPORTED_PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                }
            )
        elif method == "ping":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            try:
                res = dispatch_tool(params.get("name", ""), params.get("arguments") or {}, mode=mode)
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False},
                    }
                )
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                    }
                )
        else:
            _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})


def main() -> None:
    parser = argparse.ArgumentParser(description="Personal Gmail MCP server (demo or live mode)")
    parser.add_argument("--mode", choices=["demo", "live"], default=None, help="Override config mode (demo|live)")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("auth", help="Run interactive OAuth flow for --mode live (gmail.readonly + gmail.compose)")
    sub.add_parser("triage", help="Run daily_triage_brief and print JSON")
    sub.add_parser("drafts", help="List current drafts as JSON")

    args = parser.parse_args()
    if args.cmd == "auth":
        mb = LiveGmailMailbox()
        mb.authenticate(allow_interactive=True)
        print("Live Gmail OAuth authentication successful (draft-only scopes saved to token.json).")
        return
    if args.cmd == "triage":
        print(json.dumps(dispatch_tool("daily_triage_brief", {}, mode=args.mode), ensure_ascii=False, indent=2))
        return
    if args.cmd == "drafts":
        print(json.dumps(dispatch_tool("list_drafts", {}, mode=args.mode), ensure_ascii=False, indent=2))
        return

    run_mcp_loop(mode=args.mode)


if __name__ == "__main__":
    main()

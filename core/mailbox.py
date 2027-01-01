"""Dual-mode Mailbox engine: DemoMailbox (zero-GCP local JSON) & LiveGmailMailbox (OAuth readonly+compose).

Safety invariant: Neither backend exposes any `send` or `delete` operation.
"""

from __future__ import annotations

import base64
import email.utils
import json
import os
import re
import shlex
import stat
import sys
import time
import uuid
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.request import getproxies

from core.config import REPO_ROOT, get_data_dir, load_app_config, load_business_pack, now_iso, parse_iso_dt
from core.crm import get_customer_360, resolve_customer
from core.db import OPCDatabase
from core.policy import detect_prompt_injection

DEFAULT_MAILBOX_PATH = get_data_dir("demo") / "demo_mailbox.json"
DEFAULT_DRAFTS_PATH = get_data_dir("demo") / "demo_drafts.json"
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]


def extract_email_addr(raw: str) -> str:
    _, addr = email.utils.parseaddr(raw or "")
    return addr.lower().strip()


def _tokenize_query(query: str) -> list[str]:
    try:
        return shlex.split(query)
    except ValueError:
        return query.split()


def _match_thread_clause(thread: dict[str, Any], token: str, now_dt: Any) -> bool:
    negated = token.startswith("-") and len(token) > 1
    tok = token[1:] if negated else token
    low = tok.lower()

    msgs = thread.get("messages", [])
    last_msg = msgs[-1] if msgs else {}
    labels = [str(l).lower() for l in thread.get("labels", [])]
    subject = str(thread.get("subject", "")).lower()
    all_from = " ".join(str(m.get("from", "")) for m in msgs).lower()
    all_to = " ".join(str(m.get("to", "")) for m in msgs).lower()
    all_body = " ".join(str(m.get("body", "")) for m in msgs).lower()
    haystack = f"{subject}\n{all_from}\n{all_to}\n{all_body}"

    matched = False
    if low == "is:unread":
        matched = bool(thread.get("is_unread")) or ("unread" in labels)
    elif low == "is:starred":
        matched = bool(thread.get("is_starred")) or ("starred" in labels)
    elif low == "in:inbox":
        matched = "inbox" in labels
    elif low.startswith("label:"):
        target = low[6:].strip('"')
        matched = target in labels
    elif low.startswith("from:"):
        matched = low[5:].strip('"') in all_from
    elif low.startswith("to:"):
        matched = low[3:].strip('"') in all_to
    elif low.startswith("subject:"):
        matched = low[8:].strip('"') in subject
    elif low.startswith("newer_than:"):
        m = re.match(r"^(\d+)([dh])$", low[11:])
        if m and last_msg.get("date"):
            val, unit = int(m.group(1)), m.group(2)
            delta = timedelta(days=val) if unit == "d" else timedelta(hours=val)
            matched = parse_iso_dt(str(last_msg["date"])) >= (now_dt - delta)
        else:
            matched = True
    elif low.startswith("older_than:"):
        m = re.match(r"^(\d+)([dh])$", low[11:])
        if m and last_msg.get("date"):
            val, unit = int(m.group(1)), m.group(2)
            delta = timedelta(days=val) if unit == "d" else timedelta(hours=val)
            matched = parse_iso_dt(str(last_msg["date"])) < (now_dt - delta)
        else:
            matched = True
    else:
        matched = low.strip('"') in haystack

    return (not matched) if negated else matched


def match_gmail_query(thread: dict[str, Any], query: str, current_time_iso: str | None = None) -> bool:
    """Evaluate a lightweight subset of Gmail search query syntax against a local demo thread."""
    q = (query or "").strip()
    if not q:
        return True
    now_dt = parse_iso_dt(current_time_iso or now_iso())
    # Split top-level OR groups while preserving AND clauses inside each branch
    tokens = _tokenize_query(q)
    branches: list[list[str]] = [[]]
    for tok in tokens:
        if tok == "OR":
            branches.append([])
        else:
            branches[-1].append(tok)
    for branch in branches:
        if branch and all(_match_thread_clause(thread, tok, now_dt) for tok in branch):
            return True
    return False


def classify_thread(
    thread: dict[str, Any],
    *,
    db: OPCDatabase | None,
    business_cfg: dict[str, Any],
    owner_emails: set[str],
) -> dict[str, Any]:
    """Classify a thread using deterministic triage rules, CRM lookup & prompt-injection detection."""
    msgs = thread.get("messages", [])
    last_msg = msgs[-1] if msgs else {}
    sender_raw = str(last_msg.get("from", ""))
    sender_email = extract_email_addr(sender_raw)
    subject = str(thread.get("subject") or last_msg.get("subject") or "(No Subject)")
    body = str(last_msg.get("body") or last_msg.get("snippet") or "")
    snippet = re.sub(r"\s+", " ", body).strip()[:220]
    labels = list(thread.get("labels") or [])
    is_unread = bool(thread.get("is_unread")) or ("UNREAD" in labels)
    is_starred = bool(thread.get("is_starred")) or ("STARRED" in labels)
    is_from_me = sender_email in owner_emails

    triage_cfg = business_cfg.get("triage", {})
    bulk_patterns = [str(p).lower() for p in triage_cfg.get("deprioritize_senders", [])]
    reschedule_kws = [str(k).lower() for k in triage_cfg.get("reschedule_keywords", [])]
    reimburse_kws = [str(k).lower() for k in triage_cfg.get("reimbursement_keywords", [])]
    urgent_kws = [str(k).lower() for k in triage_cfg.get("urgent_keywords", [])]

    haystack = f"{subject}\n{body}".lower()
    is_bulk = any(p in sender_email or p in haystack for p in bulk_patterns)
    injection_signals = detect_prompt_injection(f"{subject}\n{body}")

    crm_customer = resolve_customer(db, sender_email) if db else None
    crm_profile = get_customer_360(db, crm_customer["customer_id"]) if (db and crm_customer) else None
    is_vip = bool(crm_profile and crm_profile["tier"].upper() == "VIP")

    matched_reschedule = [k for k in reschedule_kws if k in haystack]
    matched_reimburse = [k for k in reimburse_kws if k in haystack]
    matched_urgent = [k for k in urgent_kws if k in haystack]

    if injection_signals:
        category = "security_alert"
    elif is_from_me:
        category = "waiting_customer"
    elif is_bulk and not crm_customer and not is_starred:
        category = "noise_or_bulk"
    elif matched_reimburse:
        category = "action_reimbursement"
    elif matched_reschedule:
        category = "action_reschedule"
    elif is_vip or is_starred or matched_urgent:
        category = "vip_urgent"
    elif is_unread:
        category = "unread_customer"
    else:
        category = "other"

    return {
        "thread_id": thread["thread_id"],
        "message_count": len(msgs),
        "date": str(last_msg.get("date", "")),
        "from": sender_raw,
        "from_email": sender_email,
        "subject": subject,
        "snippet": snippet,
        "labels": labels,
        "is_unread": is_unread,
        "is_starred": is_starred,
        "is_from_me": is_from_me,
        "is_vip": is_vip,
        "customer_id": crm_profile["customer_id"] if crm_profile else "",
        "customer_name": crm_profile["name"] if crm_profile else "",
        "customer_tier": crm_profile["tier"] if crm_profile else "",
        "customer_ltv_usd": crm_profile["metrics"]["ltv_usd"] if crm_profile else 0.0,
        "injection_signals": injection_signals,
        "matched_keywords": {
            "reschedule": matched_reschedule,
            "reimbursement": matched_reimburse,
            "urgent": matched_urgent,
        },
        "category": category,
        "url": thread.get("url") or f"dashboard/index.html#thread-{thread['thread_id']}",
    }


class DemoMailbox:
    """Zero-GCP local JSON mailbox implementing the exact same contract as LiveGmailMailbox."""

    def __init__(
        self,
        mailbox_path: Path | str | None = None,
        drafts_path: Path | str | None = None,
        db: OPCDatabase | None = None,
        business_cfg: dict[str, Any] | None = None,
        owner_email: str | None = None,
    ) -> None:
        self.mailbox_path = Path(mailbox_path) if mailbox_path else DEFAULT_MAILBOX_PATH
        self.drafts_path = Path(drafts_path) if drafts_path else DEFAULT_DRAFTS_PATH
        self.db = db
        self.business_cfg = business_cfg or load_business_pack()
        app_cfg = load_app_config()
        self.owner_email = (owner_email or self.business_cfg.get("owner_email") or app_cfg.get("owner_email") or "hello@craftlab.example").lower()
        self.mode = "demo"

    def _load_mailbox(self) -> dict[str, Any]:
        if not self.mailbox_path.exists():
            raise FileNotFoundError(
                f"Demo mailbox not found at {self.mailbox_path}. Run `python3 simulated/seed_demo.py` first."
            )
        return json.loads(self.mailbox_path.read_text(encoding="utf-8"))

    def _load_drafts(self) -> list[dict[str, Any]]:
        if not self.drafts_path.exists():
            return []
        return json.loads(self.drafts_path.read_text(encoding="utf-8"))

    def _save_drafts(self, drafts: list[dict[str, Any]]) -> None:
        self.drafts_path.parent.mkdir(parents=True, exist_ok=True)
        self.drafts_path.write_text(json.dumps(drafts, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_labels(self, include_system: bool = False) -> dict[str, Any]:
        data = self._load_mailbox()
        counts: dict[str, dict[str, int]] = {}
        system_labels = {"INBOX", "UNREAD", "STARRED", "SENT", "IMPORTANT", "CATEGORY_PROMOTIONS", "CATEGORY_UPDATES"}
        for t in data.get("threads", []):
            is_unread = bool(t.get("is_unread")) or ("UNREAD" in t.get("labels", []))
            for lbl in t.get("labels", []):
                if not include_system and lbl in system_labels:
                    continue
                entry = counts.setdefault(lbl, {"threadsTotal": 0, "threadsUnread": 0})
                entry["threadsTotal"] += 1
                if is_unread:
                    entry["threadsUnread"] += 1
        labels = [
            {"id": name, "name": name, "type": "system" if name in system_labels else "user", **stats}
            for name, stats in sorted(counts.items())
        ]
        return {"mode": "demo", "count": len(labels), "labels": labels}

    def search_threads(
        self, query: str = "", max_results: int = 20, current_time_iso: str | None = None
    ) -> dict[str, Any]:
        data = self._load_mailbox()
        ref_time = current_time_iso or data.get("reference_time") or now_iso()
        matched = [t for t in data.get("threads", []) if match_gmail_query(t, query, current_time_iso=ref_time)]
        matched.sort(key=lambda t: str((t.get("messages") or [{}])[-1].get("date", "")), reverse=True)
        matched = matched[: max(1, min(100, int(max_results)))]
        results = []
        for t in matched:
            msgs = t.get("messages", [])
            last = msgs[-1] if msgs else {}
            results.append(
                {
                    "thread_id": t["thread_id"],
                    "message_count": len(msgs),
                    "date": str(last.get("date", "")),
                    "from": str(last.get("from", "")),
                    "to": str(last.get("to", "")),
                    "subject": str(t.get("subject", "(No Subject)")),
                    "snippet": re.sub(r"\s+", " ", str(last.get("body", ""))).strip()[:200],
                    "is_unread": bool(t.get("is_unread")),
                    "is_starred": bool(t.get("is_starred")),
                    "labels": list(t.get("labels", [])),
                    "url": f"dashboard/index.html#thread-{t['thread_id']}",
                }
            )
        return {"mode": "demo", "query": query, "count": len(results), "threads": results}

    def get_thread(self, thread_id: str, max_chars_per_message: int = 4000) -> dict[str, Any]:
        data = self._load_mailbox()
        for t in data.get("threads", []):
            if t["thread_id"] == thread_id:
                msgs = []
                for m in t.get("messages", []):
                    body = str(m.get("body", ""))[:max_chars_per_message]
                    msgs.append(
                        {
                            "message_id": m.get("message_id", ""),
                            "date": m.get("date", ""),
                            "from": m.get("from", ""),
                            "to": m.get("to", ""),
                            "cc": m.get("cc", ""),
                            "subject": m.get("subject", t.get("subject", "")),
                            "labels": t.get("labels", []),
                            "body": body,
                        }
                    )
                return {
                    "mode": "demo",
                    "thread_id": thread_id,
                    "subject": t.get("subject", ""),
                    "url": f"dashboard/index.html#thread-{thread_id}",
                    "message_count": len(msgs),
                    "messages": msgs,
                }
        raise KeyError(f"Thread '{thread_id}' not found in demo mailbox.")

    def list_drafts(self, max_results: int = 30) -> dict[str, Any]:
        drafts = self._load_drafts()[: max(1, min(100, int(max_results)))]
        return {"mode": "demo", "count": len(drafts), "drafts": drafts}

    def create_draft(
        self,
        *,
        to: str,
        body: str,
        subject: str = "",
        cc: str = "",
        thread_id: str = "",
        avoid_duplicate_for_thread: bool = True,
    ) -> dict[str, Any]:
        to_addr = (to or "").strip()
        if not to_addr:
            raise ValueError("'to' is required")
        if not (body or "").strip():
            raise ValueError("'body' is required")

        drafts = self._load_drafts()
        if avoid_duplicate_for_thread and thread_id:
            for existing in drafts:
                if existing.get("thread_id") == thread_id:
                    return {
                        "mode": "demo",
                        "status": "duplicate_skipped",
                        "reason": f"A draft already exists for thread '{thread_id}' ({existing['draft_id']}). Use update_draft to edit it.",
                        "existing_draft": existing,
                    }

        resolved_subject = (subject or "").strip()
        if not resolved_subject and thread_id:
            try:
                t = self.get_thread(thread_id)
                orig = str(t.get("subject", ""))
                resolved_subject = orig if orig.lower().startswith("re:") else f"Re: {orig}"
            except KeyError:
                resolved_subject = "(No Subject)"
        if not resolved_subject:
            resolved_subject = "(No Subject)"

        draft_id = f"draft-{uuid.uuid4().hex[:10]}"
        ts = now_iso()
        record = {
            "draft_id": draft_id,
            "thread_id": thread_id,
            "to": to_addr,
            "cc": (cc or "").strip(),
            "subject": resolved_subject,
            "body": body,
            "snippet": re.sub(r"\s+", " ", body).strip()[:200],
            "created_at": ts,
            "updated_at": ts,
            "url": f"dashboard/index.html#draft-{draft_id}",
        }
        drafts.insert(0, record)
        self._save_drafts(drafts)

        if self.db and thread_id:
            existing_ticket = self.db.get_ticket_by_thread(thread_id)
            if existing_ticket:
                existing_ticket["draft_id"] = draft_id
                if existing_ticket["status"] == "open":
                    existing_ticket["status"] = "draft_ready"
                existing_ticket["updated_at"] = ts
                self.db.upsert_ticket(existing_ticket)
                if existing_ticket.get("customer_id"):
                    self.db.add_service_event(
                        customer_id=existing_ticket["customer_id"],
                        ticket_id=existing_ticket["ticket_id"],
                        order_id=existing_ticket.get("order_id") or "",
                        event_type="draft_created",
                        summary=f"Created reply draft '{resolved_subject}' (NEVER auto-sent)",
                        details={"draft_id": draft_id, "to": to_addr},
                        created_at=ts,
                    )
            self.db.log_audit(
                actor="gmail_mcp",
                action="create_draft",
                target_type="draft",
                target_id=draft_id,
                after={"thread_id": thread_id, "to": to_addr, "subject": resolved_subject},
                confirmed=True,
                timestamp=ts,
            )

        return {"mode": "demo", "status": "draft_created", **record}

    def update_draft(
        self,
        *,
        draft_id: str,
        to: str,
        body: str,
        subject: str = "",
        cc: str = "",
    ) -> dict[str, Any]:
        drafts = self._load_drafts()
        for d in drafts:
            if d["draft_id"] == draft_id:
                d["to"] = to.strip()
                d["cc"] = cc.strip()
                if subject.strip():
                    d["subject"] = subject.strip()
                d["body"] = body
                d["snippet"] = re.sub(r"\s+", " ", body).strip()[:200]
                d["updated_at"] = now_iso()
                self._save_drafts(drafts)
                return {"mode": "demo", "status": "draft_updated", **d}
        raise KeyError(f"Draft '{draft_id}' not found.")

    def daily_triage_brief(self, days: int = 7, max_threads: int = 100) -> dict[str, Any]:
        data = self._load_mailbox()
        ref_time = data.get("reference_time") or now_iso()
        ref_dt = parse_iso_dt(ref_time)
        cutoff = ref_dt - timedelta(days=days)
        owner_emails = {self.owner_email}
        drafts = self._load_drafts()
        draft_by_thread = {d.get("thread_id", ""): d["draft_id"] for d in drafts if d.get("thread_id")}

        items: list[dict[str, Any]] = []
        counts: dict[str, int] = {
            "security_alert": 0,
            "vip_urgent": 0,
            "action_reimbursement": 0,
            "action_reschedule": 0,
            "unread_customer": 0,
            "waiting_customer": 0,
            "noise_or_bulk": 0,
            "other": 0,
            "drafts": len(drafts),
        }

        threads = sorted(
            data.get("threads", []),
            key=lambda t: str((t.get("messages") or [{}])[-1].get("date", "")),
            reverse=True,
        )[:max_threads]

        for t in threads:
            last_date = str((t.get("messages") or [{}])[-1].get("date", ""))
            if last_date and parse_iso_dt(last_date) < cutoff:
                continue
            item = classify_thread(t, db=self.db, business_cfg=self.business_cfg, owner_emails=owner_emails)
            item["existing_draft_id"] = draft_by_thread.get(t["thread_id"], "")
            cat = item["category"]
            counts[cat] = counts.get(cat, 0) + 1
            items.append(item)

        priority_cats = {"security_alert", "vip_urgent", "action_reimbursement", "action_reschedule", "unread_customer"}
        priority_items = [x for x in items if x["category"] in priority_cats]
        return {
            "mode": "demo",
            "generated_at": ref_time,
            "account": self.owner_email,
            "business_name": self.business_cfg.get("business_name", "OPC Demo"),
            "lookback_days": days,
            "total_threads_scanned": len(items),
            "counts": counts,
            "priority_items": priority_items,
            "all_items": items,
            "drafts": drafts,
        }


class LiveGmailMailbox:
    """Real Gmail API backend (strictly `gmail.readonly` + `gmail.compose`, zero send/delete)."""

    def __init__(
        self,
        credentials_path: Path | None = None,
        token_path: Path | None = None,
        db: OPCDatabase | None = None,
        business_cfg: dict[str, Any] | None = None,
    ) -> None:
        self.credentials_path = credentials_path or (REPO_ROOT / "credentials.json")
        self.token_path = token_path or (REPO_ROOT / "token.json")
        self.db = db
        self.business_cfg = business_cfg or load_business_pack()
        self.mode = "live"
        self._session: Any = None
        self._account_email: str = ""

    @staticmethod
    def _detect_proxy() -> str | None:
        for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
            val = os.environ.get(key)
            if val:
                return val
        proxies = getproxies()
        return proxies.get("https") or proxies.get("http")

    def _save_token(self, creds: Any) -> None:
        self.token_path.write_text(creds.to_json(), encoding="utf-8")
        os.chmod(self.token_path, stat.S_IRUSR | stat.S_IWUSR)

    def authenticate(self, allow_interactive: bool = False) -> Any:
        try:
            from google.auth.transport.requests import AuthorizedSession, Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError as exc:
            raise RuntimeError(
                "Live Gmail mode requires google-auth, google-auth-oauthlib, and requests. "
                "Install via: pip install -r requirements.txt (or run with --mode demo for zero-dependency sandbox)."
            ) from exc

        proxy = self._detect_proxy()
        if proxy:
            os.environ.setdefault("https_proxy", proxy)
            os.environ.setdefault("http_proxy", proxy)

        creds = None
        if self.token_path.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_path), GMAIL_SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                self._save_token(creds)
            elif allow_interactive:
                if not self.credentials_path.exists():
                    raise FileNotFoundError(f"Missing {self.credentials_path}. See docs/gmail_oauth_setup.md.")
                flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_path), GMAIL_SCOPES)
                creds = flow.run_local_server(port=0)
                self._save_token(creds)
            else:
                raise RuntimeError("Not authenticated for live Gmail. Run `python3 mcp_servers/gmail_mcp.py auth`.")

        session = AuthorizedSession(creds)
        if proxy:
            session.proxies.update({"http": proxy, "https": proxy})
        self._session = session
        return session

    def _request(self, method: str, path: str, params: Any = None, json_body: Any = None) -> dict[str, Any]:
        if self._session is None:
            self.authenticate(allow_interactive=False)
        url = f"{GMAIL_API_BASE}/{path.lstrip('/')}"
        for attempt in range(5):
            resp = self._session.request(method, url, params=params, json=json_body, timeout=30)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(min(20.0, 2.0 ** (attempt + 1)))
                continue
            resp.raise_for_status()
            return resp.json()
        raise RuntimeError(f"Gmail API {method} failed after retries: {url}")

    @staticmethod
    def _headers(hdr_list: list[dict[str, str]]) -> dict[str, str]:
        return {h["name"].lower(): h["value"] for h in hdr_list}

    @staticmethod
    def _extract_plain(payload: dict[str, Any], limit: int = 4000) -> str:
        def walk(part: dict[str, Any]) -> str | None:
            mime = part.get("mimeType", "")
            data = (part.get("body") or {}).get("data")
            if mime == "text/plain" and data:
                return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
            for sub in part.get("parts") or []:
                found = walk(sub)
                if found:
                    return found
            return None

        return (walk(payload) or "")[:limit].strip()

    def list_labels(self, include_system: bool = False) -> dict[str, Any]:
        raw = self._request("GET", "labels").get("labels", [])
        filtered = [l for l in raw if include_system or l.get("type") == "user"]
        return {"mode": "live", "count": len(filtered), "labels": filtered}

    def search_threads(self, query: str = "newer_than:7d -in:spam -in:trash", max_results: int = 20) -> dict[str, Any]:
        labels = {l["id"]: l["name"] for l in self._request("GET", "labels").get("labels", [])}
        refs = self._request("GET", "threads", {"q": query, "maxResults": max(1, min(50, max_results))}).get("threads", [])
        out = []
        meta = [("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "To"), ("metadataHeaders", "Subject"), ("metadataHeaders", "Date")]
        for ref in refs:
            td = self._request("GET", f"threads/{ref['id']}", meta)
            msgs = td.get("messages", [])
            if not msgs:
                continue
            last = msgs[-1]
            hdrs = self._headers(last.get("payload", {}).get("headers", []))
            lids = last.get("labelIds", [])
            out.append(
                {
                    "thread_id": ref["id"],
                    "message_count": len(msgs),
                    "date": hdrs.get("date", ""),
                    "from": hdrs.get("from", ""),
                    "to": hdrs.get("to", ""),
                    "subject": hdrs.get("subject", "(No Subject)"),
                    "snippet": last.get("snippet", ""),
                    "is_unread": "UNREAD" in lids,
                    "is_starred": "STARRED" in lids,
                    "labels": [labels.get(lid, lid) for lid in lids],
                    "url": f"https://mail.google.com/mail/u/0/#inbox/{ref['id']}",
                }
            )
        return {"mode": "live", "query": query, "count": len(out), "threads": out}

    def get_thread(self, thread_id: str, max_chars_per_message: int = 4000) -> dict[str, Any]:
        labels = {l["id"]: l["name"] for l in self._request("GET", "labels").get("labels", [])}
        td = self._request("GET", f"threads/{thread_id}", {"format": "full"})
        msgs = []
        for m in td.get("messages", []):
            hdrs = self._headers(m.get("payload", {}).get("headers", []))
            body = self._extract_plain(m.get("payload", {}), limit=max_chars_per_message) or m.get("snippet", "")
            msgs.append(
                {
                    "message_id": m.get("id", ""),
                    "date": hdrs.get("date", ""),
                    "from": hdrs.get("from", ""),
                    "to": hdrs.get("to", ""),
                    "cc": hdrs.get("cc", ""),
                    "subject": hdrs.get("subject", "(No Subject)"),
                    "labels": [labels.get(lid, lid) for lid in m.get("labelIds", [])],
                    "body": body,
                }
            )
        return {
            "mode": "live",
            "thread_id": thread_id,
            "subject": msgs[-1]["subject"] if msgs else "",
            "url": f"https://mail.google.com/mail/u/0/#inbox/{thread_id}",
            "message_count": len(msgs),
            "messages": msgs,
        }

    def list_drafts(self, max_results: int = 30) -> dict[str, Any]:
        refs = self._request("GET", "drafts", {"maxResults": max(1, min(30, max_results))}).get("drafts", [])
        drafts = []
        for d in refs:
            detail = self._request("GET", f"drafts/{d['id']}", {"format": "metadata"})
            msg = detail.get("message", {})
            hdrs = self._headers(msg.get("payload", {}).get("headers", []))
            tid = msg.get("threadId", "")
            drafts.append(
                {
                    "draft_id": d["id"],
                    "thread_id": tid,
                    "to": hdrs.get("to", ""),
                    "cc": hdrs.get("cc", ""),
                    "subject": hdrs.get("subject", "(No Subject)"),
                    "snippet": msg.get("snippet", ""),
                    "url": f"https://mail.google.com/mail/u/0/#drafts/{tid or d['id']}",
                }
            )
        return {"mode": "live", "count": len(drafts), "drafts": drafts}

    def create_draft(
        self,
        *,
        to: str,
        body: str,
        subject: str = "",
        cc: str = "",
        thread_id: str = "",
        avoid_duplicate_for_thread: bool = True,
    ) -> dict[str, Any]:
        if avoid_duplicate_for_thread and thread_id:
            for existing in self.list_drafts(max_results=30).get("drafts", []):
                if existing.get("thread_id") == thread_id:
                    return {
                        "mode": "live",
                        "status": "duplicate_skipped",
                        "reason": f"Draft already exists for thread '{thread_id}' ({existing['draft_id']}).",
                        "existing_draft": existing,
                    }

        in_reply_to = ""
        references = ""
        resolved_subject = subject.strip()
        if thread_id:
            td = self._request(
                "GET",
                f"threads/{thread_id}",
                [("format", "metadata"), ("metadataHeaders", "Subject"), ("metadataHeaders", "Message-ID"), ("metadataHeaders", "References")],
            )
            msgs = td.get("messages", [])
            if msgs:
                hdrs = self._headers(msgs[-1].get("payload", {}).get("headers", []))
                if not resolved_subject:
                    orig = hdrs.get("subject", "")
                    resolved_subject = orig if orig.lower().startswith("re:") else f"Re: {orig}"
                mid = hdrs.get("message-id", "")
                if mid:
                    in_reply_to = mid
                    references = f"{hdrs.get('references', '')} {mid}".strip()

        em = EmailMessage()
        em["To"] = to.strip()
        if cc.strip():
            em["Cc"] = cc.strip()
        em["Subject"] = resolved_subject or "(No Subject)"
        if in_reply_to:
            em["In-Reply-To"] = in_reply_to
            em["References"] = references
        em.set_content(body)

        payload: dict[str, Any] = {"message": {"raw": base64.urlsafe_b64encode(em.as_bytes()).decode("ascii")}}
        if thread_id:
            payload["message"]["threadId"] = thread_id
        created = self._request("POST", "drafts", json_body=payload)
        did = created.get("id", "")
        tid = created.get("message", {}).get("threadId", thread_id)
        return {
            "mode": "live",
            "status": "draft_created",
            "draft_id": did,
            "thread_id": tid,
            "to": to.strip(),
            "cc": cc.strip(),
            "subject": em["Subject"],
            "url": f"https://mail.google.com/mail/u/0/#drafts/{tid or did}",
        }

    def update_draft(self, *, draft_id: str, to: str, body: str, subject: str = "", cc: str = "") -> dict[str, Any]:
        em = EmailMessage()
        em["To"] = to.strip()
        if cc.strip():
            em["Cc"] = cc.strip()
        em["Subject"] = subject.strip() or "(No Subject)"
        em.set_content(body)
        payload = {"message": {"raw": base64.urlsafe_b64encode(em.as_bytes()).decode("ascii")}}
        updated = self._request("PUT", f"drafts/{draft_id}", json_body=payload)
        return {"mode": "live", "status": "draft_updated", "draft_id": updated.get("id", draft_id)}

    def daily_triage_brief(self, days: int = 3, max_threads: int = 50) -> dict[str, Any]:
        if not self._account_email:
            self._account_email = self._request("GET", "profile").get("emailAddress", "").lower()
        search_res = self.search_threads(query=f"newer_than:{days}d -in:spam -in:trash", max_results=max_threads)
        drafts = self.list_drafts(max_results=30).get("drafts", [])
        draft_by_thread = {d.get("thread_id", ""): d["draft_id"] for d in drafts if d.get("thread_id")}
        owner_emails = {self._account_email}

        items = []
        counts: dict[str, int] = {"drafts": len(drafts)}
        for summary in search_res["threads"]:
            full = self.get_thread(summary["thread_id"], max_chars_per_message=1200)
            full["labels"] = summary["labels"]
            full["is_unread"] = summary["is_unread"]
            full["is_starred"] = summary["is_starred"]
            item = classify_thread(full, db=self.db, business_cfg=self.business_cfg, owner_emails=owner_emails)
            item["existing_draft_id"] = draft_by_thread.get(summary["thread_id"], "")
            cat = item["category"]
            counts[cat] = counts.get(cat, 0) + 1
            items.append(item)

        priority_cats = {"security_alert", "vip_urgent", "action_reimbursement", "action_reschedule", "unread_customer"}
        return {
            "mode": "live",
            "generated_at": now_iso(),
            "account": self._account_email,
            "business_name": self.business_cfg.get("business_name", "Live OPC"),
            "lookback_days": days,
            "total_threads_scanned": len(items),
            "counts": counts,
            "priority_items": [x for x in items if x["category"] in priority_cats],
            "all_items": items,
            "drafts": drafts,
        }


def get_mailbox(
    mode: str | None = None,
    *,
    db: OPCDatabase | None = None,
    business_cfg: dict[str, Any] | None = None,
) -> DemoMailbox | LiveGmailMailbox:
    cfg = load_app_config()
    chosen = (mode or cfg.get("mode") or "demo").lower()
    if chosen == "live":
        return LiveGmailMailbox(db=db, business_cfg=business_cfg)
    return DemoMailbox(db=db, business_cfg=business_cfg)

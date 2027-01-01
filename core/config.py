"""Configuration & Business Pack loader for gmail-opc-agent."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKS_DIR = REPO_ROOT / "packs"
SIMULATED_DIR = REPO_ROOT / "simulated"
DATA_DIR = REPO_ROOT / "data"
DASHBOARD_DIR = REPO_ROOT / "dashboard"
REPORTS_DIR = REPO_ROOT / "reports"
CONFIG_PATH = REPO_ROOT / "config.json"
EXAMPLE_CONFIG_PATH = REPO_ROOT / "config.example.json"


def resolve_mode(mode: str | None = None) -> str:
    """Resolve effective runtime mode ('demo' or 'live')."""
    if mode and mode.strip().lower() in ("demo", "live"):
        return mode.strip().lower()
    return str(load_app_config().get("mode") or "demo").strip().lower()


def get_runtime_root(mode: str | None = None) -> Path:
    """Keep all demo/simulated outputs isolated under simulated/ (git-ignored)."""
    return SIMULATED_DIR if resolve_mode(mode) == "demo" else REPO_ROOT


def get_data_dir(mode: str | None = None) -> Path:
    return get_runtime_root(mode) / "data"


def get_dashboard_dir(mode: str | None = None) -> Path:
    return get_runtime_root(mode) / "dashboard"


def get_reports_dir(mode: str | None = None) -> Path:
    return get_runtime_root(mode) / "reports"


def load_app_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load runtime config from config.json, falling back to config.example.json."""
    path = config_path or (CONFIG_PATH if CONFIG_PATH.exists() else EXAMPLE_CONFIG_PATH)
    cfg = json.loads(path.read_text(encoding="utf-8"))
    env_mode = os.environ.get("OPC_MAIL_MODE", "").strip().lower()
    if env_mode in ("demo", "live"):
        cfg["mode"] = env_mode
    env_pack = os.environ.get("OPC_ACTIVE_PACK", "").strip()
    if env_pack:
        cfg["active_pack"] = env_pack
    return cfg


def get_pack_dir(pack_name: str | None = None) -> Path:
    """Resolve the directory of the active business pack."""
    if not pack_name:
        pack_name = str(load_app_config().get("active_pack") or "workshop")
    pack_dir = PACKS_DIR / pack_name
    if not pack_dir.is_dir():
        available = sorted(p.name for p in PACKS_DIR.iterdir() if p.is_dir()) if PACKS_DIR.exists() else []
        raise FileNotFoundError(
            f"Business pack '{pack_name}' not found under {PACKS_DIR}. Available packs: {available}"
        )
    return pack_dir


def load_business_pack(pack_name: str | None = None) -> dict[str, Any]:
    """Load business.json for a business pack."""
    pack_dir = get_pack_dir(pack_name)
    biz_file = pack_dir / "business.json"
    if not biz_file.exists():
        raise FileNotFoundError(f"Missing {biz_file}")
    data = json.loads(biz_file.read_text(encoding="utf-8"))
    data["_pack_dir"] = str(pack_dir)
    data["_pack_name"] = pack_dir.name
    return data


def load_template(template_name: str, pack_name: str | None = None) -> str:
    """Read a reply template text file from the active business pack."""
    pack_dir = get_pack_dir(pack_name)
    path = pack_dir / "templates" / template_name
    if not path.exists():
        raise FileNotFoundError(f"Template '{template_name}' not found in {pack_dir / 'templates'}")
    return path.read_text(encoding="utf-8")


def now_iso(cfg: dict[str, Any] | None = None, override_iso: str | None = None) -> str:
    """Return current ISO-8601 timestamp using configured timezone offset (or override for deterministic tests)."""
    if override_iso:
        return override_iso
    cfg = cfg or load_app_config()
    raw_offset = str(cfg.get("timezone_offset") or "+08:00").strip()
    sign = 1 if not raw_offset.startswith("-") else -1
    parts = raw_offset.lstrip("+-").split(":")
    hours = int(parts[0]) if parts and parts[0] else 0
    minutes = int(parts[1]) if len(parts) > 1 and parts[1] else 0
    tz = timezone(timedelta(hours=sign * hours, minutes=sign * minutes))
    return datetime.now(tz).isoformat(timespec="seconds")


def parse_iso_dt(value: str) -> datetime:
    """Parse ISO-8601 date or datetime string into an aware UTC datetime."""
    raw = value.strip()
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        return datetime.fromisoformat(raw + "T00:00:00+00:00")
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

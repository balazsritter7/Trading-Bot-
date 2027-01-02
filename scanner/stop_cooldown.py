#!/usr/bin/env python3
"""Per-symbol cooldown after a paper stop-loss.

A stop-out starts a default 4-hour block on new entries for that symbol
(any side). Target hits do not start the cooldown. Historical closed trades
are read only and never rewritten.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional

DEFAULT_STOP_COOLDOWN_HOURS = 4.0
SKIP_REASON = "cooldown_after_stop"
STOP_TRADE_REASONS = {"stop", "stop_and_target_same_bar"}
STOP_SETUP_STATUSES = {"STOPPED"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = datetime.strptime(value or "", "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def stop_cooldown_hours() -> float:
    value = _env_float("SCANNER_STOP_COOLDOWN_HOURS", DEFAULT_STOP_COOLDOWN_HOURS)
    return value if value >= 0 else DEFAULT_STOP_COOLDOWN_HOURS


def cooldown_any_side() -> bool:
    raw = str(os.environ.get("SCANNER_STOP_COOLDOWN_ANY_SIDE") or "1").strip().lower()
    return raw not in {"0", "false", "no", "off", "same", "same_side"}


def normalize_side(value: object) -> str:
    raw = str(value or "").upper()
    if raw in {"DOWN", "SHORT", "SELL"}:
        return "SHORT"
    return "LONG"


def remaining_minutes(until: datetime, now: datetime) -> int:
    seconds = (until - now).total_seconds()
    if seconds <= 0:
        return 0
    return max(1, int(math.ceil(seconds / 60.0)))


def skip_detail(minutes: int) -> str:
    return f"{SKIP_REASON}: {int(minutes)}m remaining"


def _remember(latest: Dict[str, dict], symbol: str, stopped_at: datetime, side: str, source: str) -> None:
    key = str(symbol or "").upper()
    if not key:
        return
    current = latest.get(key)
    if current is None or stopped_at >= current["stopped_at"]:
        latest[key] = {
            "symbol": key,
            "stopped_at": stopped_at,
            "side": normalize_side(side),
            "source": source,
        }


def latest_stops_from_closed_trades(closed_trades: Optional[Iterable[dict]]) -> Dict[str, dict]:
    latest: Dict[str, dict] = {}
    for trade in closed_trades or []:
        if not isinstance(trade, dict):
            continue
        reason = str(trade.get("reason") or "").strip().lower()
        if reason not in STOP_TRADE_REASONS:
            continue
        stopped_at = parse_iso(trade.get("closed_at_utc") or trade.get("updated_at_utc"))
        if stopped_at is None:
            continue
        _remember(latest, str(trade.get("symbol") or ""), stopped_at, trade.get("side") or trade.get("direction"), "closed_trade")
    return latest


def latest_stops_from_setups(setups: Optional[Iterable[dict]]) -> Dict[str, dict]:
    latest: Dict[str, dict] = {}
    for setup in setups or []:
        if not isinstance(setup, dict):
            continue
        status = str(setup.get("status") or "").upper()
        close_reason = str(setup.get("close_reason") or "").upper()
        if status not in STOP_SETUP_STATUSES and close_reason not in STOP_SETUP_STATUSES:
            continue
        stopped_at = parse_iso(setup.get("closed_at_utc") or setup.get("updated_at_utc"))
        if stopped_at is None:
            continue
        _remember(latest, str(setup.get("symbol") or ""), stopped_at, setup.get("direction") or setup.get("side"), "setup")
    return latest


def merge_latest_stops(*maps: Dict[str, dict]) -> Dict[str, dict]:
    latest: Dict[str, dict] = {}
    for mapping in maps:
        for symbol, row in (mapping or {}).items():
            stopped_at = row.get("stopped_at")
            if not isinstance(stopped_at, datetime):
                continue
            _remember(latest, symbol, stopped_at, row.get("side"), str(row.get("source") or "unknown"))
    return latest


def cooldown_for_symbol(
    symbol: str,
    now: datetime,
    latest_stops: Dict[str, dict],
    side: Optional[str] = None,
    hours: Optional[float] = None,
    any_side: Optional[bool] = None,
) -> Optional[dict]:
    window = stop_cooldown_hours() if hours is None else float(hours)
    if window <= 0:
        return None
    key = str(symbol or "").upper()
    row = (latest_stops or {}).get(key)
    if not row:
        return None
    stopped_at = row.get("stopped_at")
    if not isinstance(stopped_at, datetime):
        return None
    until = stopped_at + timedelta(hours=window)
    if now >= until:
        return None
    block_any_side = cooldown_any_side() if any_side is None else bool(any_side)
    if not block_any_side and side is not None and normalize_side(side) != normalize_side(row.get("side")):
        return None
    minutes = remaining_minutes(until, now)
    return {
        "symbol": key,
        "side": normalize_side(row.get("side")),
        "stopped_at_utc": iso(stopped_at),
        "until_utc": iso(until),
        "remaining_minutes": minutes,
        "cooldown_hours": window,
        "any_side": block_any_side,
        "skip_reason": SKIP_REASON,
        "skip_detail": skip_detail(minutes),
        "source": row.get("source"),
    }


def active_cooldowns(
    now: datetime,
    latest_stops: Dict[str, dict],
    hours: Optional[float] = None,
    any_side: Optional[bool] = None,
) -> List[dict]:
    rows = []
    for symbol in sorted((latest_stops or {}).keys()):
        status = cooldown_for_symbol(symbol, now, latest_stops, hours=hours, any_side=any_side)
        if status:
            rows.append(status)
    return rows

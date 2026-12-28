"""Durable scanner delivery queue. Never prints webhook secrets or URLs."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

MAX_ATTEMPTS = 3
EVENT_TTL_HOURS = 24


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_webhook_url(url: str) -> Tuple[bool, str]:
    raw = (url or "").strip()
    if not raw:
        return False, "missing_webhook_url"
    parsed = urlparse(raw)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        return False, "invalid_webhook_url"
    return True, "ok"


def event_id(payload: dict) -> str:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(body).hexdigest()[:20]


def enqueue(state: dict, payload: dict, now: Optional[datetime] = None) -> dict:
    now = now or utc_now()
    queue = list(state.get("delivery_queue") or [])
    eid = event_id(payload)
    if any(item.get("event_id") == eid for item in queue):
        return state
    queue.append(
        {
            "event_id": eid,
            "payload": payload,
            "status": "pending",
            "attempts": 0,
            "created_at_utc": iso(now),
            "expires_at_utc": iso(now + timedelta(hours=EVENT_TTL_HOURS)),
            "last_error": None,
        }
    )
    state["delivery_queue"] = queue
    return state


def _expired(item: dict, now: datetime) -> bool:
    try:
        exp = datetime.strptime(item["expires_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return False
    return now >= exp


def deliver_queue(
    state: dict,
    poster: Callable[[dict], Tuple[bool, str]],
    now: Optional[datetime] = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict:
    now = now or utc_now()
    delivered_ids = set(state.get("delivered_event_ids") or [])
    results = {
        "detected": 0,
        "held": 0,
        "sent": 0,
        "failed": 0,
        "parked": 0,
        "expired": 0,
        "last_error": state.get("last_delivery_error"),
    }
    queue = []
    for item in list(state.get("delivery_queue") or []):
        results["detected"] += 1
        if item.get("event_id") in delivered_ids:
            item["status"] = "duplicate_filtered"
            queue.append(item)
            continue
        if _expired(item, now):
            item["status"] = "expired"
            results["expired"] += 1
            queue.append(item)
            continue
        if item.get("status") == "sent":
            delivered_ids.add(item["event_id"])
            queue.append(item)
            continue
        # Events that already exhausted MAX_ATTEMPTS stay queued until TTL.
        # Retry them once per later run, but do not treat a leftover failure as
        # a current-run delivery error: that previously failed every empty scan.
        parked_before = item.get("status") == "failed" and int(item.get("attempts") or 0) >= MAX_ATTEMPTS
        ok = False
        info = item.get("last_error") or "not_attempted"
        if parked_before:
            item["attempts"] = int(item.get("attempts") or 0) + 1
            ok, info = poster(item["payload"])
        else:
            while item.get("attempts", 0) < MAX_ATTEMPTS:
                item["attempts"] = int(item.get("attempts") or 0) + 1
                ok, info = poster(item["payload"])
                if ok:
                    break
                if item["attempts"] < MAX_ATTEMPTS:
                    sleeper(0)
        if ok:
            item["status"] = "sent"
            item["last_error"] = None
            delivered_ids.add(item["event_id"])
            results["sent"] += 1
        else:
            item["status"] = "failed"
            item["last_error"] = info
            results["last_error"] = info
            if parked_before:
                results["parked"] += 1
            else:
                results["failed"] += 1
        queue.append(item)
    state["delivery_queue"] = queue[-100:]
    state["delivered_event_ids"] = sorted(delivered_ids)[-200:]
    if results["failed"] or results["parked"]:
        state["last_delivery_error"] = {
            "at_utc": iso(now),
            "error": results["last_error"],
        }
    elif results["sent"]:
        state["last_delivery_error"] = None
        state["last_delivery_ok_utc"] = iso(now)
    # Empty run must not clear a previous delivery error.
    state["last_delivery_result"] = results
    return state


def receiver_accept(seen: set, event_id_value: str) -> bool:
    if event_id_value in seen:
        return False
    seen.add(event_id_value)
    return True

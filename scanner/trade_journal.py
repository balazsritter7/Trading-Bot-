#!/usr/bin/env python3
"""Zero-token trade and skipped-setup learning journal.

Logs taken paper trades and skipped setups, then tracks hypothetical outcomes
with strictly causal subsequent candles. Stats and Hungarian insight cards are
computed from the journal rows only. No API keys and no AI tokens.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "state.json"
PORTFOLIO_PATH = BASE_DIR / "paper_portfolio.json"
SETUPS_PATH = BASE_DIR / "trade_setups.json"
JOURNAL_PATH = BASE_DIR / "trade_journal.json"

SETUP_TTL_HOURS = 48.0
MAX_ENTRIES = 400
HOUR_MS = 3600 * 1000
LOOKBACK_HOURS = 72

RESOLVED = {"TP1", "TP2", "SL", "EXPIRED", "TIME_STOP", "target", "stop", "stop_and_target_same_bar", "time_stop"}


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


def finite(value: object) -> Optional[float]:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def load_json(path: Path, default):
    try:
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def direction_side(value: object) -> str:
    raw = str(value or "").upper()
    if raw in {"DOWN", "SHORT", "SELL"}:
        return "SHORT"
    return "LONG"


def r_multiple(direction: str, entry: float, stop: float, price: float) -> Optional[float]:
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    if direction == "LONG":
        return (price - entry) / risk
    return (entry - price) / risk


def planned_levels(row: dict) -> dict:
    entry = finite(row.get("entry") or row.get("price") or row.get("planned_entry") or row.get("fill_price"))
    stop = finite(row.get("stop") or row.get("stop_loss"))
    tp1 = finite(row.get("tp1") or row.get("target") or row.get("target_2r"))
    tp2 = finite(row.get("tp2") or row.get("target_3r"))
    direction = direction_side(row.get("direction") or row.get("side"))
    if entry and stop and tp2 is None:
        risk = abs(entry - stop)
        tp2 = entry + 3.0 * risk if direction == "LONG" else entry - 3.0 * risk
    if entry and stop and tp1 is None:
        risk = abs(entry - stop)
        tp1 = entry + 2.0 * risk if direction == "LONG" else entry - 2.0 * risk
    return {"entry": entry, "stop": stop, "tp1": tp1, "tp2": tp2, "direction": direction}


def entry_id(symbol: str, stamp: Optional[str], status: str) -> str:
    return f"{symbol}-{stamp or 'na'}-{status}"


def bars_after(bars: Sequence[dict], signal_time: Optional[datetime]) -> List[dict]:
    """Strictly causal: keep bars whose start is AFTER the signal timestamp."""
    if signal_time is None:
        return []
    signal_ms = int(signal_time.timestamp() * 1000)
    out = []
    for raw in bars or []:
        try:
            t_ms = int(raw.get("t"))
        except (TypeError, ValueError):
            stamp = parse_iso(str(raw.get("timestamp_utc") or raw.get("bar_time_utc") or ""))
            if stamp is None:
                continue
            t_ms = int(stamp.timestamp() * 1000)
        if t_ms > signal_ms:
            high = finite(raw.get("h") if raw.get("h") is not None else raw.get("high"))
            low = finite(raw.get("l") if raw.get("l") is not None else raw.get("low"))
            close = finite(raw.get("c") if raw.get("c") is not None else raw.get("close"))
            if high is None or low is None:
                continue
            out.append({"t": t_ms, "h": high, "l": low, "c": close if close is not None else (high + low) / 2.0})
    out.sort(key=lambda row: row["t"])
    return out


def track_hypothetical(
    setup: dict,
    bars: Sequence[dict],
    now: Optional[datetime] = None,
    ttl_hours: float = SETUP_TTL_HOURS,
) -> dict:
    """Resolve TP1/TP2/SL using only candles after the signal time."""
    now = now or utc_now()
    levels = planned_levels(setup)
    entry = levels["entry"]
    stop = levels["stop"]
    tp1 = levels["tp1"]
    tp2 = levels["tp2"]
    direction = levels["direction"]
    signal_time = parse_iso(setup.get("bar_time_utc") or setup.get("timestamp_utc") or setup.get("signal_time_utc"))
    result = {
        "outcome": setup.get("outcome") or "OPEN",
        "hypothetical_r": setup.get("hypothetical_r"),
        "resolved_at_utc": setup.get("resolved_at_utc"),
        "bars_used": 0,
    }
    if entry is None or stop is None or entry <= 0 or stop <= 0:
        result["outcome"] = "UNSCORED"
        return result
    future = bars_after(bars, signal_time)
    result["bars_used"] = len(future)
    expires = (signal_time or now) + timedelta(hours=ttl_hours)
    last_close = None
    for bar in future:
        last_close = bar["c"]
        high, low = bar["h"], bar["l"]
        if direction == "LONG":
            hit_stop = low <= stop
            hit_tp2 = tp2 is not None and high >= tp2
            hit_tp1 = tp1 is not None and high >= tp1
        else:
            hit_stop = high >= stop
            hit_tp2 = tp2 is not None and low <= tp2
            hit_tp1 = tp1 is not None and low <= tp1
        stamp = datetime.fromtimestamp(bar["t"] / 1000.0, tz=timezone.utc)
        if hit_stop and (hit_tp1 or hit_tp2):
            result.update({"outcome": "SL", "hypothetical_r": -1.0, "resolved_at_utc": iso(stamp)})
            return result
        if hit_stop:
            result.update({"outcome": "SL", "hypothetical_r": -1.0, "resolved_at_utc": iso(stamp)})
            return result
        if hit_tp2:
            result.update({"outcome": "TP2", "hypothetical_r": 3.0, "resolved_at_utc": iso(stamp)})
            return result
        if hit_tp1:
            result.update({"outcome": "TP1", "hypothetical_r": 2.0, "resolved_at_utc": iso(stamp)})
            return result
        if stamp >= expires:
            marked = r_multiple(direction, entry, stop, last_close) if last_close else 0.0
            result.update(
                {
                    "outcome": "EXPIRED",
                    "hypothetical_r": None if marked is None else round(marked, 3),
                    "resolved_at_utc": iso(stamp),
                }
            )
            return result
    if now >= expires and last_close is not None:
        marked = r_multiple(direction, entry, stop, last_close)
        result.update(
            {
                "outcome": "EXPIRED",
                "hypothetical_r": None if marked is None else round(marked, 3),
                "resolved_at_utc": iso(now),
            }
        )
        return result
    if last_close is not None:
        marked = r_multiple(direction, entry, stop, last_close)
        result["hypothetical_r"] = None if marked is None else round(marked, 3)
        result["outcome"] = "OPEN"
    return result


def _row_r(row: dict) -> Optional[float]:
    for key in ("r_multiple", "hypothetical_r"):
        value = finite(row.get(key))
        if value is not None:
            return value
    return None


def _bucket_stats(rows: List[dict], r_key: str = "r_multiple") -> dict:
    resolved = []
    for row in rows:
        if row.get("outcome") in {None, "OPEN", "UNSCORED"}:
            continue
        value = finite(row.get(r_key))
        if value is None:
            value = _row_r(row)
        if value is None:
            continue
        resolved.append((row, value))
    wins = [item for item in resolved if item[1] > 0]
    total_r = sum(item[1] for item in resolved)
    return {
        "count": len(rows),
        "resolved": len(resolved),
        "wins": len(wins),
        "win_rate_pct": None if not resolved else round(len(wins) / len(resolved) * 100.0, 1),
        "avg_r": None if not resolved else round(total_r / len(resolved), 3),
        "total_r": round(total_r, 3),
    }


def _group(rows: Iterable[dict], key: str) -> Dict[str, List[dict]]:
    grouped: Dict[str, List[dict]] = {}
    for row in rows:
        label = str(row.get(key) if row.get(key) not in {None, ""} else "UNKNOWN")
        grouped.setdefault(label, []).append(row)
    return grouped


def compute_stats(entries: List[dict]) -> dict:
    taken = [row for row in entries if row.get("status") == "TAKEN"]
    skipped = [row for row in entries if row.get("status") == "SKIPPED"]
    by_status = {
        "TAKEN": _bucket_stats(taken),
        "SKIPPED": _bucket_stats(skipped, r_key="hypothetical_r"),
    }
    by_grade = {grade: _bucket_stats(rows) for grade, rows in _group(entries, "grade").items()}
    by_skip = {reason: _bucket_stats(rows, r_key="hypothetical_r") for reason, rows in _group(skipped, "skip_reason").items()}
    by_regime = {regime: _bucket_stats(rows) for regime, rows in _group(entries, "regime").items()}
    mid = [row for row in entries if row.get("in_mid_range") is True]
    clean = [row for row in entries if row.get("in_mid_range") is False]
    skipped_resolved = [row for row in skipped if finite(row.get("hypothetical_r")) is not None and row.get("outcome") not in {None, "OPEN", "UNSCORED"}]
    saved_r = sum(-float(row["hypothetical_r"]) for row in skipped_resolved if float(row["hypothetical_r"]) < 0)
    missed_r = sum(float(row["hypothetical_r"]) for row in skipped_resolved if float(row["hypothetical_r"]) > 0)
    return {
        "by_status": by_status,
        "by_grade": by_grade,
        "by_skip_reason": by_skip,
        "by_regime": by_regime,
        "by_mid_range": {
            "mid_range": _bucket_stats(mid),
            "clean": _bucket_stats(clean),
        },
        "filter_saved_r": round(saved_r, 3),
        "missed_opportunity_r": round(missed_r, 3),
        "taken_count": len(taken),
        "skipped_count": len(skipped),
        "resolved_count": by_status["TAKEN"]["resolved"] + by_status["SKIPPED"]["resolved"],
    }


def learning_cards(stats: dict) -> dict:
    resolved = int(stats.get("resolved_count") or 0)
    taken = stats.get("by_status", {}).get("TAKEN") or {}
    skipped = stats.get("by_status", {}).get("SKIPPED") or {}
    pass_bucket = (stats.get("by_grade") or {}).get("PASS") or {}
    fail_bucket = (stats.get("by_grade") or {}).get("FAIL") or {}
    wait_bucket = (stats.get("by_grade") or {}).get("WAIT") or {}
    mid = (stats.get("by_mid_range") or {}).get("mid_range") or {}
    sample = f"Eddig {resolved} lezárt / feloldott setup gyűlt össze."
    if resolved < 5:
        return {
            "helps_hu": f"Még kevés a minta a szabályok ítéletéhez. {sample}",
            "hurts_hu": f"A kihagyott és megkötött setupok eredménye még nem elég a tanulsághoz. {sample}",
            "next_hu": f"Gyűjts tovább PASS / WAIT / FAIL naplósort, és csak utána szigoríts vagy lazíts a szűrőn. {sample}",
            "sample_note_hu": sample,
            "resolved_count": resolved,
        }

    helps_bits = []
    hurts_bits = []
    if pass_bucket.get("resolved") and (pass_bucket.get("avg_r") or 0) > 0:
        helps_bits.append(
            f"A PASS setupok átlaga {pass_bucket['avg_r']} R {pass_bucket['resolved']} feloldott jelzésen."
        )
    if (stats.get("filter_saved_r") or 0) > 0:
        helps_bits.append(
            f"A szűrő {stats['filter_saved_r']} R veszteséget fogott meg a kihagyott, később vesztes setupokon."
        )
    if taken.get("resolved") and (taken.get("win_rate_pct") or 0) >= 50:
        helps_bits.append(f"A megkötött ügyletek találati aránya {taken['win_rate_pct']}%.")
    if fail_bucket.get("resolved") and (fail_bucket.get("avg_r") or 0) < 0:
        hurts_bits.append(
            f"A FAIL setupok átlaga {fail_bucket['avg_r']} R {fail_bucket['resolved']} feloldott jelzésen."
        )
    if mid.get("resolved") and (mid.get("avg_r") or 0) < 0:
        hurts_bits.append(f"A sávközép / chop setupok átlaga {mid['avg_r']} R.")
    if (stats.get("missed_opportunity_r") or 0) > (stats.get("filter_saved_r") or 0) and (stats.get("missed_opportunity_r") or 0) > 0:
        hurts_bits.append(
            f"A kihagyott nyertesek {stats['missed_opportunity_r']} R lehetőséget hagytak az asztalon."
        )
    if wait_bucket.get("resolved") and (wait_bucket.get("avg_r") or 0) > 0.4:
        hurts_bits.append(
            f"A WAIT setupok átlaga {wait_bucket['avg_r']} R, ezért a várakozás néha nyerőt hagy ki."
        )

    helps = " ".join(helps_bits) if helps_bits else f"Még nincs egyértelműen segítő szabály a naplóban. {sample}"
    hurts = " ".join(hurts_bits) if hurts_bits else f"Még nincs egyértelműen ártó szabály a naplóban. {sample}"
    if (stats.get("filter_saved_r") or 0) >= (stats.get("missed_opportunity_r") or 0):
        nxt = (
            "Tartsd a PASS-only papírbelépést, és figyeld tovább a WAIT kihagyásokat. "
            f"{sample}"
        )
    else:
        nxt = (
            "Nézd meg a WAIT kihagyásokat: ha tartósan nyerők, a következő körben érdemes külön mérni őket. "
            f"{sample}"
        )
    return {
        "helps_hu": helps,
        "hurts_hu": hurts,
        "next_hu": nxt,
        "sample_note_hu": sample,
        "resolved_count": resolved,
        "skipped_resolved": skipped.get("resolved") or 0,
    }


def _base_entry(row: dict, status: str, now: datetime) -> dict:
    levels = planned_levels(row)
    stamp = row.get("bar_time_utc") or row.get("timestamp_utc") or row.get("queued_at_utc") or iso(now)
    symbol = str(row.get("symbol") or "").upper()
    return {
        "id": entry_id(symbol, stamp, status),
        "timestamp_utc": row.get("timestamp_utc") or row.get("queued_at_utc") or iso(now),
        "signal_time_utc": stamp,
        "bar_time_utc": row.get("bar_time_utc") or stamp,
        "symbol": symbol,
        "asset_class": row.get("asset_class") or "crypto",
        "direction": levels["direction"],
        "grade": row.get("grade"),
        "daily_trend": row.get("daily_trend"),
        "h4_trend": row.get("h4_trend"),
        "in_mid_range": row.get("in_mid_range"),
        "regime": row.get("regime") or "MIXED",
        "skip_reason": row.get("skip_reason"),
        "skip_detail": row.get("skip_detail"),
        "cooldown_remaining_minutes": row.get("cooldown_remaining_minutes"),
        "entry": levels["entry"],
        "stop": levels["stop"],
        "tp1": levels["tp1"],
        "tp2": levels["tp2"],
        "status": status,
        "outcome": row.get("outcome") or "OPEN",
        "r_multiple": row.get("r_multiple"),
        "hypothetical_r": row.get("hypothetical_r"),
        "paper_trading_only": True,
    }


def ingest_cycle(
    journal: dict,
    state: dict,
    portfolio: dict,
    setups: Optional[dict] = None,
    now: Optional[datetime] = None,
) -> dict:
    now = now or utc_now()
    entries = [dict(row) for row in (journal.get("entries") or []) if isinstance(row, dict)]
    by_id = {row.get("id"): row for row in entries if row.get("id")}
    last_cycle = portfolio.get("last_cycle") or {}
    taken_symbols = {str(item.get("symbol") or "").upper() for item in (last_cycle.get("taken") or [])}
    skipped_rows = list(last_cycle.get("skipped") or [])
    skipped_by_symbol = {str(item.get("symbol") or "").upper(): item for item in skipped_rows}

    spikes = list(((state.get("last_scan") or {}).get("spikes") or []))
    held = {str(sym).upper() for sym in ((state.get("last_scan") or {}).get("held") or [])}

    for spike in spikes:
        symbol = str(spike.get("symbol") or "").upper()
        if not symbol:
            continue
        if symbol in taken_symbols or any(
            str(pos.get("symbol") or "").upper() == symbol for pos in (portfolio.get("open_positions") or [])
        ):
            row = _base_entry({**spike, "timestamp_utc": iso(now)}, "TAKEN", now)
            row["skip_reason"] = None
        elif symbol in skipped_by_symbol:
            src = {**spike, **skipped_by_symbol[symbol]}
            row = _base_entry(src, "SKIPPED", now)
        elif symbol in held:
            row = _base_entry({**spike, "skip_reason": "COOLDOWN", "timestamp_utc": iso(now)}, "SKIPPED", now)
        else:
            grade = str(spike.get("grade") or "").upper()
            if grade in {"WAIT", "FAIL"}:
                row = _base_entry({**spike, "skip_reason": grade, "timestamp_utc": iso(now)}, "SKIPPED", now)
            else:
                continue
        existing = by_id.get(row["id"])
        if existing:
            for key in (
                "grade",
                "daily_trend",
                "h4_trend",
                "in_mid_range",
                "regime",
                "skip_reason",
                "skip_detail",
                "cooldown_remaining_minutes",
            ):
                if row.get(key) is not None:
                    existing[key] = row.get(key)
            continue
        entries.append(row)
        by_id[row["id"]] = row

    for skipped in skipped_rows:
        symbol = str(skipped.get("symbol") or "").upper()
        row = _base_entry(skipped, "SKIPPED", now)
        if row["id"] in by_id:
            continue
        entries.append(row)
        by_id[row["id"]] = row

    for skipped in (setups or {}).get("skipped") or []:
        if not isinstance(skipped, dict):
            continue
        row = _base_entry(skipped, "SKIPPED", now)
        if row["id"] in by_id:
            existing = by_id[row["id"]]
            if row.get("skip_reason") and not existing.get("skip_reason"):
                existing["skip_reason"] = row.get("skip_reason")
            if row.get("skip_detail"):
                existing["skip_detail"] = row.get("skip_detail")
            if row.get("cooldown_remaining_minutes") is not None:
                existing["cooldown_remaining_minutes"] = row.get("cooldown_remaining_minutes")
            continue
        entries.append(row)
        by_id[row["id"]] = row

    for trade in portfolio.get("closed_trades") or []:
        symbol = str(trade.get("symbol") or "").upper()
        stamp = trade.get("queued_at_utc") or trade.get("opened_at_utc")
        row_id = entry_id(symbol, trade.get("bar_time_utc") or stamp, "TAKEN")
        target = by_id.get(row_id)
        if target is None:
            # Match any open TAKEN row for this symbol.
            for item in entries:
                if item.get("status") == "TAKEN" and item.get("symbol") == symbol and item.get("outcome") in {None, "OPEN"}:
                    target = item
                    break
        if target is None:
            target = _base_entry({**trade, "direction": trade.get("side"), "entry": trade.get("entry"), "stop": trade.get("stop"), "tp1": trade.get("target")}, "TAKEN", now)
            entries.append(target)
            by_id[target["id"]] = target
        reason = str(trade.get("reason") or "")
        target["status"] = "TAKEN"
        target["closed_at_utc"] = trade.get("closed_at_utc")
        target["exit"] = trade.get("exit")
        if reason in {"target"}:
            target["outcome"] = "TP1"
            target["r_multiple"] = finite(trade.get("actual_r")) or 2.0
        elif reason in {"stop", "stop_and_target_same_bar"}:
            target["outcome"] = "SL"
            target["r_multiple"] = -1.0
        elif reason == "time_stop":
            px = finite(trade.get("exit"))
            entry = finite(trade.get("entry"))
            stop = finite(trade.get("stop"))
            marked = r_multiple(direction_side(trade.get("side")), entry or 0.0, stop or 0.0, px or 0.0) if entry and stop and px else None
            target["outcome"] = "TIME_STOP"
            target["r_multiple"] = None if marked is None else round(marked, 3)
        target["hypothetical_r"] = target.get("r_multiple")

    # Keep setup grades on matching journal rows when the scanner spike missed them.
    for setup in (setups or {}).get("setups") or []:
        symbol = str(setup.get("symbol") or "").upper()
        for item in entries:
            if item.get("symbol") != symbol:
                continue
            if item.get("grade") is None and setup.get("grade") is not None:
                item["grade"] = setup.get("grade")
                item["daily_trend"] = setup.get("daily_trend")
                item["h4_trend"] = setup.get("h4_trend")
                item["in_mid_range"] = setup.get("in_mid_range")
                item["regime"] = setup.get("regime") or item.get("regime")

    entries.sort(key=lambda row: row.get("timestamp_utc") or "", reverse=True)
    journal["entries"] = entries[:MAX_ENTRIES]
    journal["updated_at_utc"] = iso(now)
    return journal


def update_outcomes(
    journal: dict,
    bars_by_symbol: Dict[str, Sequence[dict]],
    now: Optional[datetime] = None,
) -> dict:
    now = now or utc_now()
    for row in journal.get("entries") or []:
        if row.get("status") == "TAKEN" and row.get("outcome") not in {None, "OPEN"}:
            if row.get("r_multiple") is None and row.get("hypothetical_r") is not None:
                row["r_multiple"] = row.get("hypothetical_r")
            continue
        if row.get("outcome") not in {None, "OPEN"}:
            if row.get("status") == "SKIPPED" and row.get("r_multiple") is None:
                row["r_multiple"] = row.get("hypothetical_r")
            continue
        bars = bars_by_symbol.get(str(row.get("symbol") or "").upper()) or bars_by_symbol.get(row.get("symbol")) or []
        tracked = track_hypothetical(row, bars, now=now)
        row["outcome"] = tracked["outcome"]
        row["hypothetical_r"] = tracked["hypothetical_r"]
        row["resolved_at_utc"] = tracked.get("resolved_at_utc")
        row["bars_used"] = tracked.get("bars_used")
        if row.get("status") == "TAKEN" and tracked["outcome"] not in {None, "OPEN"}:
            row["r_multiple"] = tracked["hypothetical_r"]
        elif row.get("status") == "SKIPPED":
            row["r_multiple"] = tracked["hypothetical_r"]
    journal["updated_at_utc"] = iso(now)
    return journal


def empty_journal(now: Optional[datetime] = None) -> dict:
    now = now or utc_now()
    stats = compute_stats([])
    return {
        "updated_at_utc": iso(now),
        "paper_trading_only": True,
        "source": "0-token Trade & Skipped-Setup Learning Journal",
        "entries": [],
        "stats": stats,
        "learning": learning_cards(stats),
        "errors": [],
    }


def fetch_follow_bars(symbols: Iterable[tuple], now: Optional[datetime] = None) -> Dict[str, List[dict]]:
    """Best-effort 1h candles for unresolved journal rows. Failures stay empty."""
    now = now or utc_now()
    now_ms = int(now.timestamp() * 1000)
    out: Dict[str, List[dict]] = {}
    try:
        from regime_filter import fetch_hl_candles, fetch_yahoo_chart
    except ImportError:
        from scanner.regime_filter import fetch_hl_candles, fetch_yahoo_chart
    for symbol, asset_class in symbols:
        key = str(symbol).upper()
        if not key or key in out:
            continue
        try:
            if (asset_class or "crypto") == "crypto":
                out[key] = fetch_hl_candles(key, "1h", now_ms - LOOKBACK_HOURS * HOUR_MS, now_ms)
            else:
                out[key] = fetch_yahoo_chart(key, "1h", "5d")
        except Exception:
            out[key] = []
    return out


def build_journal(
    previous: Optional[dict] = None,
    state: Optional[dict] = None,
    portfolio: Optional[dict] = None,
    setups: Optional[dict] = None,
    bars_by_symbol: Optional[Dict[str, Sequence[dict]]] = None,
    now: Optional[datetime] = None,
    fetch_bars: bool = False,
) -> dict:
    now = now or utc_now()
    journal = dict(previous) if isinstance(previous, dict) else empty_journal(now)
    journal.setdefault("entries", [])
    journal["paper_trading_only"] = True
    journal["source"] = "0-token Trade & Skipped-Setup Learning Journal"
    errors: List[str] = []
    try:
        ingest_cycle(journal, state or {}, portfolio or {}, setups or {}, now=now)
    except Exception as exc:
        errors.append(f"ingest failed: {exc}")
    bars = dict(bars_by_symbol or {})
    if fetch_bars:
        needed = []
        for row in journal.get("entries") or []:
            if row.get("outcome") in {None, "OPEN"}:
                needed.append((row.get("symbol"), row.get("asset_class") or "crypto"))
        try:
            fetched = fetch_follow_bars(needed, now=now)
            for symbol, series in fetched.items():
                bars.setdefault(symbol, series)
        except Exception as exc:
            errors.append(f"follow-up candles failed: {exc}")
    try:
        update_outcomes(journal, bars, now=now)
    except Exception as exc:
        errors.append(f"outcome update failed: {exc}")
    stats = compute_stats(journal.get("entries") or [])
    journal["stats"] = stats
    journal["learning"] = learning_cards(stats)
    journal["errors"] = errors[:20]
    journal["updated_at_utc"] = iso(now)
    journal["daily_risk"] = (portfolio or {}).get("daily_risk")
    return journal


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="0-token trade and skipped-setup journal")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-fetch", action="store_true")
    parser.add_argument("--state", default=str(STATE_PATH))
    parser.add_argument("--portfolio", default=str(PORTFOLIO_PATH))
    parser.add_argument("--setups", default=str(SETUPS_PATH))
    parser.add_argument("--out", default=str(JOURNAL_PATH))
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    now = utc_now()
    try:
        previous = load_json(Path(args.out), {})
        state = load_json(Path(args.state), {})
        portfolio = load_json(Path(args.portfolio), {})
        setups = load_json(Path(args.setups), {})
        journal = build_journal(
            previous=previous if isinstance(previous, dict) else {},
            state=state if isinstance(state, dict) else {},
            portfolio=portfolio if isinstance(portfolio, dict) else {},
            setups=setups if isinstance(setups, dict) else {},
            now=now,
            fetch_bars=not args.no_fetch,
        )
        stats = journal["stats"]
        print(
            f"Trade journal: {stats['taken_count']} taken, {stats['skipped_count']} skipped, "
            f"{stats['resolved_count']} resolved, filter saved {stats['filter_saved_r']} R"
        )
        if args.dry_run:
            return 0
        dump_json(Path(args.out), journal)
        return 0
    except Exception as exc:
        print(f"Trade journal failed softly: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())

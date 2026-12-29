#!/usr/bin/env python3
"""Strategy #3 paper book for the volume-spike scanner.

PAPER ONLY. New spikes enter immediately at the signal bar close / executable
price at detection time, with the existing slippage and fee model. Legacy
pending pullback signals already in the journal still wait for their planned
limit. Corrupt journals halt writes and keep the original file. Observation,
signal, and simulated fill stay separate events. Newly opened positions are
not scored against the same signal bar (no lookahead).
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
PORTFOLIO_PATH = BASE_DIR / "paper_portfolio.json"

STARTING_EQUITY_USD = 10_000.0
RISK_PER_TRADE = 0.01
MAX_POSITION_FRACTION = 0.25
MAX_OPEN_POSITIONS = 4
FEE_BPS = 5.0
SLIPPAGE_BPS = 5.0
TIME_STOP_HOURS = 48.0
FEE_RATE = FEE_BPS / 10_000.0
SLIPPAGE_RATE = SLIPPAGE_BPS / 10_000.0
STRATEGY_NAME = "volume_spike_scanner_strategy_3"
MODE = "paper"


class CorruptPortfolioError(RuntimeError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def account_id(venue: str, asset_class: str, symbol: str) -> str:
    return f"{venue}:{asset_class}:{symbol}"


def new_portfolio(now: Optional[datetime] = None) -> dict:
    now = now or utc_now()
    ts = iso(now)
    return {
        "mode": MODE,
        "strategy": STRATEGY_NAME,
        "paper_trading_only": True,
        "account_id": "paper:multi:strategy3",
        "created_at_utc": ts,
        "updated_at_utc": ts,
        "starting_equity_usd": STARTING_EQUITY_USD,
        "cash_usd": STARTING_EQUITY_USD,
        "equity_usd": STARTING_EQUITY_USD,
        "peak_equity_usd": STARTING_EQUITY_USD,
        "open_positions": [],
        "pending_signals": [],
        "closed_trades": [],
        "events": [],
        "equity_history": [{"timestamp_utc": ts, "equity_usd": STARTING_EQUITY_USD, "event": "init"}],
    }


def load_portfolio(path: Optional[Path] = None, now: Optional[datetime] = None, allow_init: bool = False) -> dict:
    path = path or PORTFOLIO_PATH
    if not path.exists():
        if allow_init:
            return new_portfolio(now)
        raise CorruptPortfolioError(f"missing portfolio {path}")
    raw = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("portfolio root is not an object")
        if "cash_usd" not in data or "open_positions" not in data:
            raise ValueError("portfolio missing required fields")
    except Exception as exc:
        raise CorruptPortfolioError(f"corrupt portfolio kept unchanged: {exc}") from exc
    data.setdefault("pending_signals", [])
    data.setdefault("events", [])
    data.setdefault("closed_trades", [])
    data["paper_trading_only"] = True
    return data


def save_portfolio(portfolio: dict, path: Optional[Path] = None) -> None:
    path = path or PORTFOLIO_PATH
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(portfolio, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def apply_slippage(px: float, side: str, is_entry: bool) -> float:
    buying = (side == "LONG" and is_entry) or (side == "SHORT" and not is_entry)
    return px * (1.0 + SLIPPAGE_RATE) if buying else px * (1.0 - SLIPPAGE_RATE)


def fee_usd(qty: float, fill_px: float) -> float:
    return abs(qty) * abs(fill_px) * FEE_RATE


def planned_r(entry: float, stop: float, target: float) -> Optional[float]:
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    return abs(target - entry) / risk


def size_qty(equity: float, entry: float, stop: float) -> float:
    risk_budget = equity * RISK_PER_TRADE
    per_unit = abs(entry - stop) + entry * (FEE_RATE + SLIPPAGE_RATE) * 2.0
    if per_unit <= 0:
        return 0.0
    qty = risk_budget / per_unit
    max_qty = (equity * MAX_POSITION_FRACTION) / max(entry, 1e-12)
    return max(0.0, min(qty, max_qty))


def _finite_px(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def executable_signal_px(spike: dict, bar: Optional[dict] = None) -> Optional[float]:
    """Causal executable price: signal close first, then the detection bar close."""
    for key in ("entry", "price"):
        px = _finite_px(spike.get(key))
        if px is not None:
            return px
    if bar:
        return _finite_px(bar.get("c") or bar.get("close"))
    return None


def _signal_record(spike: dict, now: datetime, planned_entry: float, stop: float, target: float) -> dict:
    direction = str(spike.get("direction") or "")
    side = "LONG" if direction in {"UP", "LONG"} else "SHORT"
    signal_px = _finite_px(spike.get("price")) or planned_entry
    return {
        "account_id": account_id("paper", spike.get("asset_class") or "crypto", spike["symbol"]),
        "symbol": spike["symbol"],
        "asset_class": spike.get("asset_class") or "crypto",
        "side": side,
        "signal_px": float(signal_px),
        "planned_entry": float(planned_entry),
        "stop": float(stop),
        "target": float(target),
        "planned_r": planned_r(float(planned_entry), float(stop), float(target)),
        "queued_at_utc": iso(now),
        "expires_at_utc": iso(now + timedelta(hours=TIME_STOP_HOURS)),
        "status": "pending",
        "bar_status": spike.get("bar_status"),
    }


def queue_signal(portfolio: dict, spike: dict, now: datetime) -> dict:
    """Queue a legacy pullback limit. New execute-cycle signals fill immediately instead."""
    planned = _finite_px(spike.get("pullback_entry")) or executable_signal_px(spike)
    stop = _finite_px(spike.get("stop_loss"))
    target = _finite_px(spike.get("target_2r"))
    if planned is None or stop is None or target is None:
        return portfolio
    signal = _signal_record(spike, now, planned, stop, target)
    portfolio.setdefault("events", []).append({"type": "signal", **signal})
    portfolio.setdefault("pending_signals", []).append(signal)
    return portfolio


def enter_signal_now(
    portfolio: dict,
    spike: dict,
    now: datetime,
    bar: Optional[dict] = None,
) -> bool:
    """Fill a new spike immediately at the detection-time executable price."""
    planned_entry = executable_signal_px(spike, bar)
    stop = _finite_px(spike.get("stop_loss"))
    target = _finite_px(spike.get("target_2r"))
    if planned_entry is None or stop is None or target is None:
        return False
    signal = _signal_record(spike, now, planned_entry, stop, target)
    portfolio.setdefault("events", []).append({"type": "signal", **signal})
    if len(portfolio.get("open_positions") or []) >= MAX_OPEN_POSITIONS:
        portfolio.setdefault("events", []).append(
            {"type": "signal_skipped", "symbol": signal["symbol"], "reason": "max_positions"}
        )
        signal["status"] = "skipped"
        return False
    fill_px = apply_slippage(planned_entry, signal["side"], True)
    qty = size_qty(float(portfolio["equity_usd"]), fill_px, stop)
    if qty <= 0:
        portfolio.setdefault("events", []).append(
            {"type": "signal_skipped", "symbol": signal["symbol"], "reason": "qty"}
        )
        signal["status"] = "skipped"
        return False
    fee = fee_usd(qty, fill_px)
    portfolio["cash_usd"] = float(portfolio["cash_usd"]) - fee
    pos = {
        **signal,
        "qty": qty,
        "entry": fill_px,
        "actual_r": planned_r(fill_px, stop, target),
        "opened_at_utc": iso(now),
        "status": "open",
        "entry_rule": "immediate_close",
    }
    portfolio.setdefault("open_positions", []).append(pos)
    portfolio.setdefault("events", []).append(
        {"type": "simulated_fill", "symbol": signal["symbol"], "fill_px": fill_px, "entry_rule": "immediate_close"}
    )
    signal["status"] = "filled"
    return True


def _executable_hit(side: str, planned: float, bar: dict) -> bool:
    high = float(bar.get("h") or bar.get("high") or 0.0)
    low = float(bar.get("l") or bar.get("low") or 0.0)
    if side == "LONG":
        return low <= planned
    return high >= planned


def try_fill_pending(portfolio: dict, bars_by_symbol: Dict[str, dict], now: datetime) -> dict:
    still = []
    for signal in portfolio.get("pending_signals") or []:
        if parse_iso(signal["expires_at_utc"]) <= now:
            signal["status"] = "expired"
            portfolio.setdefault("events", []).append({"type": "signal_expired", "symbol": signal["symbol"]})
            continue
        bar = bars_by_symbol.get(signal["symbol"])
        if not bar:
            still.append(signal)
            continue
        bar_time = bar.get("t") or bar.get("timestamp_utc")
        if isinstance(bar_time, str) and bar_time < signal["queued_at_utc"]:
            still.append(signal)
            continue
        if not _executable_hit(signal["side"], signal["planned_entry"], bar):
            still.append(signal)
            continue
        if len(portfolio.get("open_positions") or []) >= MAX_OPEN_POSITIONS:
            still.append(signal)
            continue
        fill_px = apply_slippage(signal["planned_entry"], signal["side"], True)
        qty = size_qty(float(portfolio["equity_usd"]), fill_px, signal["stop"])
        if qty <= 0:
            still.append(signal)
            continue
        fee = fee_usd(qty, fill_px)
        portfolio["cash_usd"] = float(portfolio["cash_usd"]) - fee
        pos = {
            **signal,
            "qty": qty,
            "entry": fill_px,
            "actual_r": planned_r(fill_px, signal["stop"], signal["target"]),
            "opened_at_utc": iso(now),
            "status": "open",
        }
        portfolio.setdefault("open_positions", []).append(pos)
        portfolio.setdefault("events", []).append({"type": "simulated_fill", "symbol": signal["symbol"], "fill_px": fill_px})
        signal["status"] = "filled"
    portfolio["pending_signals"] = still
    return portfolio


def evaluate_open_positions(portfolio: dict, bars_by_symbol: Dict[str, dict], now: datetime) -> dict:
    remaining = []
    for pos in portfolio.get("open_positions") or []:
        bar = bars_by_symbol.get(pos["symbol"]) or {}
        high = float(bar.get("h") or bar.get("high") or pos["entry"])
        low = float(bar.get("l") or bar.get("low") or pos["entry"])
        stop_hit = low <= pos["stop"] if pos["side"] == "LONG" else high >= pos["stop"]
        target_hit = high >= pos["target"] if pos["side"] == "LONG" else low <= pos["target"]
        timed_out = parse_iso(pos["opened_at_utc"]) + timedelta(hours=TIME_STOP_HOURS) <= now
        exit_reason = None
        exit_px = None
        uncertain = False
        if stop_hit and target_hit:
            uncertain = True
            exit_reason = "stop_and_target_same_bar"
            exit_px = pos["stop"]
        elif stop_hit:
            exit_reason = "stop"
            exit_px = pos["stop"]
        elif target_hit:
            exit_reason = "target"
            exit_px = pos["target"]
        elif timed_out:
            exit_reason = "time_stop"
            exit_px = float(bar.get("c") or bar.get("close") or pos["entry"])
        if exit_reason is None:
            remaining.append(pos)
            continue
        fill = apply_slippage(float(exit_px), pos["side"], False)
        fee = fee_usd(pos["qty"], fill)
        if pos["side"] == "LONG":
            gross = pos["qty"] * (fill - pos["entry"])
        else:
            gross = pos["qty"] * (pos["entry"] - fill)
        net = gross - fee
        portfolio["cash_usd"] = float(portfolio["cash_usd"]) + gross - fee
        portfolio.setdefault("closed_trades", []).append(
            {
                **pos,
                "exit": fill,
                "gross_pnl_usd": gross,
                "net_pnl_usd": net,
                "reason": exit_reason,
                "uncertain": uncertain,
                "closed_at_utc": iso(now),
            }
        )
        portfolio.setdefault("events", []).append({"type": "simulated_exit", "symbol": pos["symbol"], "reason": exit_reason})
    portfolio["open_positions"] = remaining
    portfolio["updated_at_utc"] = iso(now)
    return portfolio


def bars_from_rows(rows: List[dict], bars_by_sym: Optional[Dict[str, List[dict]]] = None) -> Dict[str, dict]:
    bars: Dict[str, dict] = {}
    for symbol, series in (bars_by_sym or {}).items():
        if series:
            bars[symbol] = series[-1]
    for row in rows:
        symbol = row.get("symbol")
        if not symbol or symbol in bars:
            continue
        if row.get("bar_high") is None and row.get("h") is None:
            continue
        bars[str(symbol)] = {
            "h": row.get("bar_high", row.get("h")),
            "l": row.get("bar_low", row.get("l")),
            "c": row.get("price", row.get("c")),
            "t": row.get("bar_time_utc"),
        }
    return bars


def run_execute_cycle(
    spikes: List[dict],
    bars_by_symbol: Dict[str, dict],
    now: Optional[datetime] = None,
    path: Optional[Path] = None,
) -> dict:
    """Update the independent $10k paper book. Never places a live order."""
    now = now or utc_now()
    portfolio = load_portfolio(path, now=now, allow_init=True)
    # Score positions opened on earlier cycles only. New fills wait until the next bar.
    evaluate_open_positions(portfolio, bars_by_symbol, now)
    try_fill_pending(portfolio, bars_by_symbol, now)
    open_symbols = {pos.get("symbol") for pos in portfolio.get("open_positions") or []}
    pending_symbols = {sig.get("symbol") for sig in portfolio.get("pending_signals") or []}
    for spike in spikes:
        symbol = spike.get("symbol")
        if not symbol or symbol in open_symbols or symbol in pending_symbols:
            continue
        if executable_signal_px(spike, bars_by_symbol.get(symbol)) is None:
            continue
        if spike.get("stop_loss") is None or spike.get("target_2r") is None:
            continue
        if enter_signal_now(portfolio, spike, now, bars_by_symbol.get(symbol)):
            open_symbols.add(symbol)
    save_portfolio(portfolio, path)
    return portfolio

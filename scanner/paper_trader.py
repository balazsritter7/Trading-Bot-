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
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

try:
    import stop_cooldown as stop_cd
except ImportError:
    from scanner import stop_cooldown as stop_cd

try:
    import crowded_bet as crowded
except ImportError:
    from scanner import crowded_bet as crowded

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
PORTFOLIO_PATH = BASE_DIR / "paper_portfolio.json"

STARTING_EQUITY_USD = 10_000.0
# HyroTrader Two-Step defaults: 0.5% risk, 0.055% Bybit taker fee per side.
DEFAULT_RISK_PER_TRADE_PCT = 0.5
DEFAULT_FEE_PCT_PER_SIDE = 0.055
DEFAULT_MAX_TOTAL_NOTIONAL_MULTIPLIER = 2.0
RISK_PER_TRADE = DEFAULT_RISK_PER_TRADE_PCT / 100.0
MAX_POSITION_FRACTION = 0.25
MAX_OPEN_POSITIONS = 4
FEE_BPS = DEFAULT_FEE_PCT_PER_SIDE * 100.0
SLIPPAGE_BPS = 5.0
TIME_STOP_HOURS = 48.0
FEE_RATE = DEFAULT_FEE_PCT_PER_SIDE / 100.0
SLIPPAGE_RATE = SLIPPAGE_BPS / 10_000.0
STRATEGY_NAME = "volume_spike_scanner_strategy_3"
MODE = "paper"
DEFAULT_DAILY_STOP_PCT = -2.0
DEFAULT_ALLOWED_GRADES = ("PASS",)
HYRO_PHASE1_TARGET_PCT = 10.0
HYRO_PHASE2_TARGET_PCT = 5.0
HYRO_DAILY_DD_LIMIT_PCT = 5.0
HYRO_CORE_DAILY_DD_LIMIT_PCT = 3.0
HYRO_STATIC_DD_LIMIT_PCT = 10.0
HYRO_MIN_TRADING_DAYS = 4


class CorruptPortfolioError(RuntimeError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def kill_switch_active(path: Optional[Path] = None) -> bool:
    """Hard KILL: repo-root KILL, scanner/KILL, or TRADING_BOT_KILL=1."""
    raw = str(os.environ.get("TRADING_BOT_KILL") or "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    portfolio = Path(path) if path is not None else PORTFOLIO_PATH
    scanner_dir = portfolio.resolve().parent
    repo_root = scanner_dir.parent
    return (repo_root / "KILL").is_file() or (scanner_dir / "KILL").is_file()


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
        "daily_risk": empty_daily_risk(now, STARTING_EQUITY_USD),
        "last_cycle": {"taken": [], "skipped": []},
        "stop_cooldowns": [],
        "hyrotrader_profile": hyrotrader_profile(),
        "hyrotrader_readiness": empty_hyrotrader_readiness(STARTING_EQUITY_USD),
        "kill_switch_active": False,
    }


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def risk_per_trade_pct() -> float:
    value = _env_float("SCANNER_RISK_PER_TRADE_PCT", DEFAULT_RISK_PER_TRADE_PCT)
    return value if value > 0 else DEFAULT_RISK_PER_TRADE_PCT


def fee_pct_per_side() -> float:
    value = _env_float("SCANNER_FEE_PCT_PER_SIDE", DEFAULT_FEE_PCT_PER_SIDE)
    return value if value >= 0 else DEFAULT_FEE_PCT_PER_SIDE


def fee_rate() -> float:
    return fee_pct_per_side() / 100.0


def max_total_notional_multiplier() -> float:
    value = _env_float("SCANNER_MAX_TOTAL_NOTIONAL_MULTIPLIER", DEFAULT_MAX_TOTAL_NOTIONAL_MULTIPLIER)
    return value if value > 0 else DEFAULT_MAX_TOTAL_NOTIONAL_MULTIPLIER


def hyrotrader_profile() -> dict:
    return {
        "name": "HyroTrader Two-Step",
        "venue": "Bybit USDT Perpetual",
        "risk_per_trade_pct": risk_per_trade_pct(),
        "fee_pct_per_side": fee_pct_per_side(),
        "daily_stop_pct": daily_stop_pct(),
        "max_total_notional_multiplier": max_total_notional_multiplier(),
        "max_same_dir_crypto": crowded.max_same_dir_crypto(),
        "phase1_target_pct": HYRO_PHASE1_TARGET_PCT,
        "phase2_target_pct": HYRO_PHASE2_TARGET_PCT,
        "daily_dd_limit_pct": HYRO_DAILY_DD_LIMIT_PCT,
        "core_daily_dd_limit_pct": HYRO_CORE_DAILY_DD_LIMIT_PCT,
        "static_dd_limit_pct": HYRO_STATIC_DD_LIMIT_PCT,
        "min_trading_days": HYRO_MIN_TRADING_DAYS,
    }


def daily_stop_pct() -> float:
    raw = os.environ.get("SCANNER_DAILY_STOP_PCT")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_DAILY_STOP_PCT
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_DAILY_STOP_PCT
    return value if value < 0 else DEFAULT_DAILY_STOP_PCT


def allowed_grades() -> Set[str]:
    raw = os.environ.get("SCANNER_ALLOWED_GRADES", ",".join(DEFAULT_ALLOWED_GRADES))
    grades = {part.strip().upper() for part in str(raw).split(",") if part.strip()}
    return grades or set(DEFAULT_ALLOWED_GRADES)


def utc_day(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y-%m-%d")


def empty_daily_risk(now: datetime, equity: float, stop_pct: Optional[float] = None) -> dict:
    stop = DEFAULT_DAILY_STOP_PCT if stop_pct is None else float(stop_pct)
    return {
        "day_utc": utc_day(now),
        "day_start_equity": float(equity),
        "daily_pnl_usd": 0.0,
        "daily_pnl_pct": 0.0,
        "daily_stop_pct": stop,
        "daily_stop_triggered": False,
        "blocked_today_count": 0,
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
    data.setdefault("last_cycle", {"taken": [], "skipped": []})
    data.setdefault("stop_cooldowns", [])
    data.setdefault("hyrotrader_profile", hyrotrader_profile())
    data.setdefault("kill_switch_active", False)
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
    return abs(qty) * abs(fill_px) * fee_rate()


def planned_r(entry: float, stop: float, target: float) -> Optional[float]:
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    return abs(target - entry) / risk


def size_qty(equity: float, entry: float, stop: float) -> float:
    risk_budget = equity * (risk_per_trade_pct() / 100.0)
    per_unit = abs(entry - stop) + entry * (fee_rate() + SLIPPAGE_RATE) * 2.0
    if per_unit <= 0:
        return 0.0
    qty = risk_budget / per_unit
    max_qty = (equity * MAX_POSITION_FRACTION) / max(entry, 1e-12)
    return max(0.0, min(qty, max_qty))


def position_notional(pos: dict) -> float:
    qty = abs(float(pos.get("qty") or 0.0))
    px = _finite_px(pos.get("mark_px") or pos.get("entry") or pos.get("planned_entry")) or 0.0
    return qty * px


def open_notional_usd(portfolio: dict) -> float:
    return sum(position_notional(pos) for pos in portfolio.get("open_positions") or [])


def notional_cap_usd(portfolio: dict) -> float:
    start = float(portfolio.get("starting_equity_usd") or STARTING_EQUITY_USD)
    return start * max_total_notional_multiplier()


def apply_notional_cap(portfolio: dict, qty: float, fill_px: float) -> tuple:
    """Return (qty, breached). Size down to remaining 2x room; 0 means skip."""
    if qty <= 0 or fill_px <= 0:
        return 0.0, False
    remaining = notional_cap_usd(portfolio) - open_notional_usd(portfolio)
    if remaining <= 1e-9:
        return 0.0, True
    max_qty = remaining / fill_px
    if qty > max_qty:
        return max(0.0, max_qty), True
    return qty, False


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
        "grade": spike.get("grade"),
        "daily_trend": spike.get("daily_trend"),
        "h4_trend": spike.get("h4_trend"),
        "in_mid_range": spike.get("in_mid_range"),
        "grade_reasons": spike.get("grade_reasons"),
        "regime": spike.get("regime"),
        "tp1": _finite_px(spike.get("tp1") or spike.get("target_2r")),
        "tp2": _finite_px(spike.get("tp2") or spike.get("target_3r")),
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


def latest_stop_map(portfolio: dict) -> Dict[str, dict]:
    return stop_cd.latest_stops_from_closed_trades(portfolio.get("closed_trades") or [])


def refresh_stop_cooldowns(portfolio: dict, now: datetime) -> List[dict]:
    rows = stop_cd.active_cooldowns(now, latest_stop_map(portfolio))
    portfolio["stop_cooldowns"] = rows
    return rows


def stop_cooldown_block(portfolio: dict, symbol: object, side: object, now: datetime) -> Optional[dict]:
    return stop_cd.cooldown_for_symbol(str(symbol or ""), now, latest_stop_map(portfolio), side=str(side or "") or None)


def crowded_skip_reason(
    portfolio: dict,
    symbol: object,
    side: object,
    asset_class: object = "crypto",
    hl_bets: Optional[List[dict]] = None,
) -> Optional[str]:
    scanner_bets = crowded.scanner_open_bets(portfolio)
    cross_hl = hl_bets if hl_bets is not None else crowded.hl_open_bets()
    return crowded.crowded_bet_reason(
        str(symbol or ""),
        str(side or ""),
        asset_class,
        scanner_bets=scanner_bets,
        hl_bets=cross_hl,
        max_same_dir=crowded.max_same_dir_crypto(),
    )


def enter_signal_now(
    portfolio: dict,
    spike: dict,
    now: datetime,
    bar: Optional[dict] = None,
    hl_bets: Optional[List[dict]] = None,
) -> bool:
    """Fill a new spike immediately at the detection-time executable price."""
    if portfolio.get("kill_switch_active") or kill_switch_active():
        portfolio["last_skip_reason"] = "KILL_SWITCH"
        portfolio.setdefault("events", []).append(
            {"type": "signal_skipped", "symbol": spike.get("symbol"), "reason": "KILL_SWITCH"}
        )
        return False
    direction = str(spike.get("direction") or "")
    side = "LONG" if direction in {"UP", "LONG"} else "SHORT"
    crowded_reason = crowded_skip_reason(
        portfolio,
        spike.get("symbol"),
        side,
        spike.get("asset_class") or "crypto",
        hl_bets=hl_bets,
    )
    if crowded_reason:
        portfolio["last_skip_reason"] = crowded_reason
        portfolio.setdefault("events", []).append(
            {"type": "signal_skipped", "symbol": spike.get("symbol"), "reason": crowded_reason}
        )
        return False
    cooldown = stop_cooldown_block(portfolio, spike.get("symbol"), side, now)
    if cooldown:
        portfolio["last_skip_reason"] = stop_cd.SKIP_REASON
        portfolio.setdefault("events", []).append(
            {
                "type": "signal_skipped",
                "symbol": spike.get("symbol"),
                "reason": stop_cd.SKIP_REASON,
                "remaining_minutes": cooldown["remaining_minutes"],
                "skip_detail": cooldown["skip_detail"],
            }
        )
        return False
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
    qty, capped = apply_notional_cap(portfolio, qty, fill_px)
    if qty <= 0:
        reason = "MAX_EXPOSURE_2X" if capped else "qty"
        portfolio.setdefault("events", []).append(
            {"type": "signal_skipped", "symbol": signal["symbol"], "reason": reason}
        )
        signal["status"] = "skipped"
        portfolio["last_skip_reason"] = reason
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


def try_fill_pending(
    portfolio: dict,
    bars_by_symbol: Dict[str, dict],
    now: datetime,
    hl_bets: Optional[List[dict]] = None,
) -> dict:
    still = []
    blocked = bool(portfolio.get("kill_switch_active")) or kill_switch_active()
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
        if blocked:
            still.append(signal)
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": signal["symbol"], "reason": "KILL_SWITCH"}
            )
            continue
        cooldown = stop_cooldown_block(portfolio, signal.get("symbol"), signal.get("side"), now)
        if cooldown:
            still.append(signal)
            portfolio.setdefault("events", []).append(
                {
                    "type": "signal_skipped",
                    "symbol": signal["symbol"],
                    "reason": stop_cd.SKIP_REASON,
                    "remaining_minutes": cooldown["remaining_minutes"],
                    "skip_detail": cooldown["skip_detail"],
                }
            )
            continue
        crowded_reason = crowded_skip_reason(
            portfolio,
            signal.get("symbol"),
            signal.get("side"),
            signal.get("asset_class") or "crypto",
            hl_bets=hl_bets,
        )
        if crowded_reason:
            still.append(signal)
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": signal["symbol"], "reason": crowded_reason}
            )
            continue
        if len(portfolio.get("open_positions") or []) >= MAX_OPEN_POSITIONS:
            still.append(signal)
            continue
        fill_px = apply_slippage(signal["planned_entry"], signal["side"], True)
        qty = size_qty(float(portfolio["equity_usd"]), fill_px, signal["stop"])
        qty, capped = apply_notional_cap(portfolio, qty, fill_px)
        if qty <= 0:
            if capped:
                portfolio.setdefault("events", []).append(
                    {"type": "signal_skipped", "symbol": signal["symbol"], "reason": "MAX_EXPOSURE_2X"}
                )
                continue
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


def mark_to_market(portfolio: dict, bars_by_symbol: Dict[str, dict]) -> float:
    unrealized = 0.0
    for pos in portfolio.get("open_positions") or []:
        bar = bars_by_symbol.get(pos.get("symbol")) or {}
        mark = _finite_px(bar.get("c") or bar.get("close") or pos.get("mark_px") or pos.get("entry"))
        if mark is None:
            continue
        qty = float(pos.get("qty") or 0.0)
        entry = float(pos.get("entry") or 0.0)
        if pos.get("side") == "SHORT":
            pnl = qty * (entry - mark)
        else:
            pnl = qty * (mark - entry)
        pos["mark_px"] = mark
        pos["unrealized_pnl_usd"] = pnl
        unrealized += pnl
    equity = float(portfolio.get("cash_usd") or 0.0) + unrealized
    portfolio["equity_usd"] = equity
    peak = float(portfolio.get("peak_equity_usd") or equity)
    portfolio["peak_equity_usd"] = max(peak, equity)
    return equity


def update_daily_risk(portfolio: dict, now: datetime, equity: float, stop_pct: Optional[float] = None) -> dict:
    stop = daily_stop_pct() if stop_pct is None else float(stop_pct)
    day = utc_day(now)
    risk = dict(portfolio.get("daily_risk") or {})
    if risk.get("day_utc") != day or not risk.get("day_start_equity"):
        risk = empty_daily_risk(now, equity, stop)
    start = float(risk.get("day_start_equity") or equity or STARTING_EQUITY_USD)
    pnl_usd = float(equity) - start
    pnl_pct = (pnl_usd / start * 100.0) if start else 0.0
    triggered = bool(risk.get("daily_stop_triggered")) or pnl_pct <= stop
    risk.update(
        {
            "day_utc": day,
            "day_start_equity": start,
            "daily_pnl_usd": round(pnl_usd, 6),
            "daily_pnl_pct": round(pnl_pct, 6),
            "daily_stop_pct": stop,
            "daily_stop_triggered": triggered,
            "blocked_today_count": int(risk.get("blocked_today_count") or 0),
        }
    )
    portfolio["daily_risk"] = risk
    return risk


def empty_hyrotrader_readiness(equity: float = STARTING_EQUITY_USD) -> dict:
    start = float(equity or STARTING_EQUITY_USD)
    return {
        "status": "FIGYELEM",
        "profile": "HyroTrader Two-Step",
        "starting_equity_usd": start,
        "equity_usd": start,
        "cumulative_return_pct": 0.0,
        "phase1_target_pct": HYRO_PHASE1_TARGET_PCT,
        "phase2_target_pct": HYRO_PHASE2_TARGET_PCT,
        "phase1_progress_pct": 0.0,
        "phase2_progress_pct": 0.0,
        "worst_daily_dd_pct": 0.0,
        "daily_dd_limit_pct": HYRO_DAILY_DD_LIMIT_PCT,
        "core_daily_dd_limit_pct": HYRO_CORE_DAILY_DD_LIMIT_PCT,
        "worst_static_dd_pct": 0.0,
        "static_dd_limit_pct": HYRO_STATIC_DD_LIMIT_PCT,
        "trading_days": 0,
        "min_trading_days": HYRO_MIN_TRADING_DAYS,
        "open_notional_usd": 0.0,
        "notional_cap_usd": start * DEFAULT_MAX_TOTAL_NOTIONAL_MULTIPLIER,
        "notional_multiplier": 0.0,
        "notes": ["Nincs még elég megfigyelt papírmetrika."],
    }


def _utc_day_from_stamp(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        return parse_iso(str(value)).strftime("%Y-%m-%d")
    except Exception:
        text = str(value)
        return text[:10] if len(text) >= 10 else None


def compute_hyrotrader_readiness(portfolio: dict) -> dict:
    start = float(portfolio.get("starting_equity_usd") or STARTING_EQUITY_USD)
    equity = float(portfolio.get("equity_usd") or start)
    history = []
    for row in portfolio.get("equity_history") or []:
        px = row.get("equity_usd")
        try:
            value = float(px)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            history.append({"timestamp_utc": row.get("timestamp_utc"), "equity_usd": value})
    if not history or abs(history[-1]["equity_usd"] - equity) > 1e-9:
        history.append({"timestamp_utc": portfolio.get("updated_at_utc"), "equity_usd": equity})

    start_by_day: Dict[str, float] = {}
    worst_daily = 0.0
    min_equity = start
    for row in history:
        value = float(row["equity_usd"])
        min_equity = min(min_equity, value)
        day = _utc_day_from_stamp(row.get("timestamp_utc")) or "unknown"
        day_start = start_by_day.get(day)
        if day_start is None:
            start_by_day[day] = value
            day_start = value
        if day_start > 0:
            dd = (value - day_start) / day_start * 100.0
            worst_daily = min(worst_daily, dd)

    static_dd = ((min_equity - start) / start * 100.0) if start else 0.0
    ret = ((equity - start) / start * 100.0) if start else 0.0
    days = set()
    for pos in list(portfolio.get("open_positions") or []) + list(portfolio.get("closed_trades") or []):
        day = _utc_day_from_stamp(pos.get("opened_at_utc") or pos.get("queued_at_utc"))
        if day:
            days.add(day)
    notional = open_notional_usd(portfolio)
    cap = notional_cap_usd(portfolio)
    multiplier = (notional / start) if start else 0.0

    notes: List[str] = []
    status = "PASS"
    if worst_daily <= -HYRO_DAILY_DD_LIMIT_PCT or static_dd <= -HYRO_STATIC_DD_LIMIT_PCT or multiplier > max_total_notional_multiplier() + 1e-9:
        status = "BREACH"
        if worst_daily <= -HYRO_DAILY_DD_LIMIT_PCT:
            notes.append(f"Napi DD {worst_daily:.2f}% elérte a Two-Step {HYRO_DAILY_DD_LIMIT_PCT:.1f}% limitet.")
        if static_dd <= -HYRO_STATIC_DD_LIMIT_PCT:
            notes.append(f"Statikus DD {static_dd:.2f}% elérte a {HYRO_STATIC_DD_LIMIT_PCT:.1f}% max loss limitet.")
        if multiplier > max_total_notional_multiplier() + 1e-9:
            notes.append("A nyitott notional átlépte a 2,0× kitettségi plafont.")
    else:
        if worst_daily <= -HYRO_CORE_DAILY_DD_LIMIT_PCT:
            status = "FIGYELEM"
            notes.append(f"Napi DD {worst_daily:.2f}% a Core {HYRO_CORE_DAILY_DD_LIMIT_PCT:.1f}% szint közelében/alatt van.")
        if len(days) < HYRO_MIN_TRADING_DAYS:
            status = "FIGYELEM"
            notes.append(f"Aktív kereskedési napok: {len(days)} / {HYRO_MIN_TRADING_DAYS}.")
        if ret < HYRO_PHASE1_TARGET_PCT:
            status = "FIGYELEM"
            notes.append(f"Kumulált hozam {ret:.2f}% a Phase 1 +{HYRO_PHASE1_TARGET_PCT:.0f}% cél alatt.")
        if multiplier >= 0.9 * max_total_notional_multiplier():
            status = "FIGYELEM"
            notes.append("A nyitott notional a 2,0× plafon 90%-a fölött van.")
        daily_risk = portfolio.get("daily_risk") or {}
        if daily_risk.get("daily_stop_triggered"):
            status = "FIGYELEM"
            notes.append("A belső -2% napi stop ma aktív.")
    if status == "PASS" and not notes:
        notes.append("A megfigyelt papírmetrikák a Two-Step limiteken belül vannak.")

    return {
        "status": status,
        "profile": "HyroTrader Two-Step",
        "starting_equity_usd": start,
        "equity_usd": round(equity, 6),
        "cumulative_return_pct": round(ret, 4),
        "phase1_target_pct": HYRO_PHASE1_TARGET_PCT,
        "phase2_target_pct": HYRO_PHASE2_TARGET_PCT,
        "phase1_progress_pct": round(min(100.0, max(0.0, ret / HYRO_PHASE1_TARGET_PCT * 100.0)), 2),
        "phase2_progress_pct": round(min(100.0, max(0.0, ret / HYRO_PHASE2_TARGET_PCT * 100.0)), 2),
        "worst_daily_dd_pct": round(worst_daily, 4),
        "daily_dd_limit_pct": HYRO_DAILY_DD_LIMIT_PCT,
        "core_daily_dd_limit_pct": HYRO_CORE_DAILY_DD_LIMIT_PCT,
        "worst_static_dd_pct": round(static_dd, 4),
        "static_dd_limit_pct": HYRO_STATIC_DD_LIMIT_PCT,
        "trading_days": len(days),
        "min_trading_days": HYRO_MIN_TRADING_DAYS,
        "open_notional_usd": round(notional, 4),
        "notional_cap_usd": round(cap, 4),
        "notional_multiplier": round(multiplier, 4),
        "notes": notes[:8],
    }


def grade_allows_entry(spike: dict, grades: Optional[Iterable[str]] = None) -> bool:
    grade = spike.get("grade")
    if grade is None or str(grade).strip() == "":
        return True
    allowed = {str(item).upper() for item in (grades if grades is not None else allowed_grades())}
    return str(grade).upper() in allowed


def skip_record(spike: dict, reason: str, now: datetime) -> dict:
    direction = str(spike.get("direction") or "")
    side = "LONG" if direction in {"UP", "LONG"} else "SHORT"
    entry = _finite_px(spike.get("entry") or spike.get("price") or spike.get("pullback_entry"))
    stop = _finite_px(spike.get("stop_loss"))
    tp1 = _finite_px(spike.get("tp1") or spike.get("target_2r"))
    tp2 = _finite_px(spike.get("tp2") or spike.get("target_3r"))
    return {
        "timestamp_utc": iso(now),
        "symbol": spike.get("symbol"),
        "asset_class": spike.get("asset_class") or "crypto",
        "direction": side,
        "grade": spike.get("grade"),
        "daily_trend": spike.get("daily_trend"),
        "h4_trend": spike.get("h4_trend"),
        "in_mid_range": spike.get("in_mid_range"),
        "regime": spike.get("regime"),
        "skip_reason": reason,
        "entry": entry,
        "stop": stop,
        "tp1": tp1,
        "tp2": tp2,
        "bar_time_utc": spike.get("bar_time_utc"),
        "status": "SKIPPED",
    }


def cooldown_skip_record(spike: dict, cooldown: dict, now: datetime) -> dict:
    row = skip_record(spike, stop_cd.SKIP_REASON, now)
    row["cooldown_remaining_minutes"] = cooldown.get("remaining_minutes")
    row["skip_detail"] = cooldown.get("skip_detail")
    row["cooldown_until_utc"] = cooldown.get("until_utc")
    row["stopped_at_utc"] = cooldown.get("stopped_at_utc")
    return row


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
    skip_reasons: Optional[Dict[str, str]] = None,
    allowed: Optional[Iterable[str]] = None,
    stop_pct: Optional[float] = None,
    hl_path: Optional[Path] = None,
) -> dict:
    """Update the independent $10k paper book. Never places a live order."""
    now = now or utc_now()
    portfolio = load_portfolio(path, now=now, allow_init=True)
    skip_reasons = skip_reasons or {}
    allowed_set = allowed_grades() if allowed is None else {str(item).upper() for item in allowed}
    killed = kill_switch_active(path)
    portfolio["kill_switch_active"] = killed
    hl_bets = crowded.hl_open_bets(hl_path)
    # Score positions opened on earlier cycles only. New fills wait until the next bar.
    evaluate_open_positions(portfolio, bars_by_symbol, now)
    refresh_stop_cooldowns(portfolio, now)
    equity = mark_to_market(portfolio, bars_by_symbol)
    risk = update_daily_risk(portfolio, now, equity, stop_pct=stop_pct)
    if not risk.get("daily_stop_triggered") and not killed:
        try_fill_pending(portfolio, bars_by_symbol, now, hl_bets=hl_bets)
        equity = mark_to_market(portfolio, bars_by_symbol)
        risk = update_daily_risk(portfolio, now, equity, stop_pct=stop_pct)
    elif killed:
        # Keep pending limits queued; do not open them while KILL is active.
        try_fill_pending(portfolio, bars_by_symbol, now, hl_bets=hl_bets)
    open_symbols = {pos.get("symbol") for pos in portfolio.get("open_positions") or []}
    pending_symbols = {sig.get("symbol") for sig in portfolio.get("pending_signals") or []}
    taken: List[dict] = []
    skipped: List[dict] = []
    for spike in spikes:
        symbol = spike.get("symbol")
        if not symbol or symbol in pending_symbols:
            continue
        side_preview = "LONG" if str(spike.get("direction") or "") in {"UP", "LONG"} else "SHORT"
        if symbol in open_symbols:
            open_pos = next(
                (pos for pos in portfolio.get("open_positions") or [] if pos.get("symbol") == symbol),
                None,
            )
            if open_pos and crowded.normalize_side(open_pos.get("side")) == side_preview:
                skipped.append(skip_record(spike, crowded.REASON_SAME_SYMBOL, now))
                portfolio.setdefault("events", []).append(
                    {"type": "signal_skipped", "symbol": symbol, "reason": crowded.REASON_SAME_SYMBOL}
                )
            continue
        if executable_signal_px(spike, bars_by_symbol.get(symbol)) is None:
            continue
        if spike.get("stop_loss") is None or spike.get("target_2r") is None:
            continue
        preset_skip = skip_reasons.get(str(symbol))
        if preset_skip:
            skipped.append(skip_record(spike, preset_skip, now))
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": symbol, "reason": preset_skip}
            )
            continue
        if not grade_allows_entry(spike, allowed_set):
            reason = str(spike.get("grade") or "WAIT").upper()
            skipped.append(skip_record(spike, reason, now))
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": symbol, "reason": reason, "grade": spike.get("grade")}
            )
            continue
        if killed:
            skipped.append(skip_record(spike, "KILL_SWITCH", now))
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": symbol, "reason": "KILL_SWITCH"}
            )
            continue
        if risk.get("daily_stop_triggered"):
            skipped.append(skip_record(spike, "DAILY_STOP", now))
            risk["blocked_today_count"] = int(risk.get("blocked_today_count") or 0) + 1
            portfolio["daily_risk"] = risk
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": symbol, "reason": "DAILY_STOP"}
            )
            continue
        side = "LONG" if str(spike.get("direction") or "") in {"UP", "LONG"} else "SHORT"
        cooldown = stop_cooldown_block(portfolio, symbol, side, now)
        if cooldown:
            skipped.append(cooldown_skip_record(spike, cooldown, now))
            portfolio.setdefault("events", []).append(
                {
                    "type": "signal_skipped",
                    "symbol": symbol,
                    "reason": stop_cd.SKIP_REASON,
                    "remaining_minutes": cooldown["remaining_minutes"],
                    "skip_detail": cooldown["skip_detail"],
                }
            )
            continue
        crowded_reason = crowded_skip_reason(
            portfolio,
            symbol,
            side,
            spike.get("asset_class") or "crypto",
            hl_bets=hl_bets,
        )
        if crowded_reason:
            skipped.append(skip_record(spike, crowded_reason, now))
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": symbol, "reason": crowded_reason}
            )
            continue
        if len(portfolio.get("open_positions") or []) >= MAX_OPEN_POSITIONS:
            skipped.append(skip_record(spike, "MAX_POSITIONS", now))
            portfolio.setdefault("events", []).append(
                {"type": "signal_skipped", "symbol": symbol, "reason": "MAX_POSITIONS"}
            )
            continue
        if enter_signal_now(portfolio, spike, now, bars_by_symbol.get(symbol), hl_bets=hl_bets):
            open_symbols.add(symbol)
            taken.append(
                {
                    "timestamp_utc": iso(now),
                    "symbol": symbol,
                    "direction": "LONG" if str(spike.get("direction") or "") in {"UP", "LONG"} else "SHORT",
                    "grade": spike.get("grade"),
                    "status": "TAKEN",
                }
            )
        else:
            reason = str(portfolio.pop("last_skip_reason", None) or "MAX_POSITIONS")
            skipped.append(skip_record(spike, reason, now))
    equity = mark_to_market(portfolio, bars_by_symbol)
    update_daily_risk(portfolio, now, equity, stop_pct=stop_pct)
    refresh_stop_cooldowns(portfolio, now)
    portfolio["hyrotrader_profile"] = hyrotrader_profile()
    portfolio["hyrotrader_readiness"] = compute_hyrotrader_readiness(portfolio)
    portfolio["kill_switch_active"] = killed
    portfolio["last_cycle"] = {"taken": taken, "skipped": skipped, "at_utc": iso(now)}
    portfolio.setdefault("equity_history", []).append(
        {"timestamp_utc": iso(now), "equity_usd": float(portfolio["equity_usd"]), "event": "mark"}
    )
    if len(portfolio["equity_history"]) > 2000:
        portfolio["equity_history"] = portfolio["equity_history"][-2000:]
    save_portfolio(portfolio, path)
    return portfolio

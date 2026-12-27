#!/usr/bin/env python3
"""Independent $10,000 paper portfolio for Volume Spike Scanner Strategy #3.

PAPER TRADING ONLY. This module never places real or live orders. It keeps a
local ledger in scanner/paper_portfolio.json, marks positions to live
Hyperliquid mid prices (crypto) or the latest 1h bar close (stocks), and
simulates fills with 5 bps fee + 5 bps slippage per side.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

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


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def hour_key(ts: str) -> str:
    return ts[:13]


def _round_money(x: float) -> float:
    return round(float(x), 6)


def _round_qty(x: float) -> float:
    return round(float(x), 8)


def _round_px(x: float) -> float:
    if x <= 0:
        return round(float(x), 8)
    digits = max(2, 5 - int(math.floor(math.log10(x))))
    return round(float(x), min(digits, 10))


def default_config() -> dict:
    return {
        "starting_equity_usd": STARTING_EQUITY_USD,
        "risk_per_trade_pct": RISK_PER_TRADE * 100.0,
        "max_position_pct": MAX_POSITION_FRACTION * 100.0,
        "max_open_positions": MAX_OPEN_POSITIONS,
        "fee_bps": FEE_BPS,
        "slippage_bps": SLIPPAGE_BPS,
        "time_stop_hours": TIME_STOP_HOURS,
        "paper_trading_only": True,
    }


def empty_metrics() -> dict:
    return {
        "equity": STARTING_EQUITY_USD,
        "total_return_pct": 0.0,
        "win_rate_pct": 0.0,
        "profit_factor": None,
        "max_drawdown_pct": 0.0,
        "total_trades": 0,
    }


def new_portfolio(now: Optional[datetime] = None) -> dict:
    now = now or utc_now()
    ts = iso(now)
    portfolio = {
        "mode": MODE,
        "strategy": STRATEGY_NAME,
        "paper_trading_only": True,
        "created_at_utc": ts,
        "updated_at_utc": ts,
        "starting_equity_usd": STARTING_EQUITY_USD,
        "cash_usd": STARTING_EQUITY_USD,
        "equity_usd": STARTING_EQUITY_USD,
        "peak_equity_usd": STARTING_EQUITY_USD,
        "config": default_config(),
        "open_positions": [],
        "closed_trades": [],
        "equity_history": [
            {
                "timestamp_utc": ts,
                "equity_usd": STARTING_EQUITY_USD,
                "cash_usd": STARTING_EQUITY_USD,
                "open_positions": 0,
                "event": "init",
            }
        ],
        "metrics": empty_metrics(),
    }
    return portfolio


def load_portfolio(path: Optional[Path] = None, now: Optional[datetime] = None) -> dict:
    path = path or PORTFOLIO_PATH
    if not path.exists():
        return new_portfolio(now)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("portfolio root is not an object")
    except Exception:
        return new_portfolio(now)
    data.setdefault("mode", MODE)
    data.setdefault("strategy", STRATEGY_NAME)
    data["paper_trading_only"] = True
    data.setdefault("starting_equity_usd", STARTING_EQUITY_USD)
    data.setdefault("cash_usd", float(data.get("starting_equity_usd") or STARTING_EQUITY_USD))
    data.setdefault("equity_usd", float(data.get("cash_usd") or STARTING_EQUITY_USD))
    data.setdefault("peak_equity_usd", float(data.get("equity_usd") or STARTING_EQUITY_USD))
    data.setdefault("config", default_config())
    data.setdefault("open_positions", [])
    data.setdefault("closed_trades", [])
    data.setdefault("equity_history", [])
    data.setdefault("metrics", empty_metrics())
    if not isinstance(data["open_positions"], list):
        data["open_positions"] = []
    if not isinstance(data["closed_trades"], list):
        data["closed_trades"] = []
    if not isinstance(data["equity_history"], list):
        data["equity_history"] = []
    return data


def save_portfolio(portfolio: dict, path: Optional[Path] = None) -> None:
    path = path or PORTFOLIO_PATH
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(portfolio, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def apply_slippage(mid: float, side: str, is_entry: bool) -> float:
    """Adverse slippage: buy higher, sell lower."""
    buying = (side == "LONG" and is_entry) or (side == "SHORT" and not is_entry)
    fill = mid * (1.0 + SLIPPAGE_RATE) if buying else mid * (1.0 - SLIPPAGE_RATE)
    return fill


def fee_usd(qty: float, fill_px: float) -> float:
    return abs(qty) * abs(fill_px) * FEE_RATE


def side_from_direction(direction: str) -> Optional[str]:
    d = str(direction or "").strip().upper()
    if d in ("UP", "LONG", "BUY"):
        return "LONG"
    if d in ("DOWN", "SHORT", "SELL"):
        return "SHORT"
    return None


def position_market_value(pos: dict, mark: float) -> float:
    qty = float(pos["qty"])
    if pos["side"] == "LONG":
        return qty * mark
    return -qty * mark


def unrealized_pnl(pos: dict, mark: float) -> float:
    qty = float(pos["qty"])
    entry = float(pos["entry"])
    if pos["side"] == "LONG":
        return qty * (mark - entry)
    return qty * (entry - mark)


def mark_equity(portfolio: dict, prices: Dict[str, float]) -> float:
    cash = float(portfolio["cash_usd"])
    equity = cash
    for pos in portfolio.get("open_positions") or []:
        mark = prices.get(pos["symbol"])
        if mark is None or mark <= 0:
            mark = float(pos.get("mark_px") or pos["entry"])
        pos["mark_px"] = _round_px(mark)
        pos["unrealized_pnl_usd"] = _round_money(unrealized_pnl(pos, mark))
        equity += position_market_value(pos, mark)
    return equity


def size_position(equity: float, cash: float, side: str, fill_px: float,
                  stop: float) -> Optional[dict]:
    """Risk 1% of equity to the stop, then cap notional at 25% of equity."""
    if equity <= 0 or fill_px <= 0 or stop <= 0:
        return None
    stop_dist = abs(fill_px - stop)
    if stop_dist <= 1e-12:
        return None
    if side == "LONG" and not (stop < fill_px):
        return None
    if side == "SHORT" and not (stop > fill_px):
        return None

    risk_usd = equity * RISK_PER_TRADE
    qty = risk_usd / stop_dist
    notional = qty * fill_px
    max_notional = equity * MAX_POSITION_FRACTION
    capped = False
    if notional > max_notional:
        qty = max_notional / fill_px
        notional = qty * fill_px
        capped = True

    fee = fee_usd(qty, fill_px)
    if side == "LONG":
        affordable = cash / (fill_px * (1.0 + FEE_RATE)) if fill_px > 0 else 0.0
        if qty > affordable:
            qty = max(0.0, affordable)
            notional = qty * fill_px
            fee = fee_usd(qty, fill_px)
            capped = True
    if qty <= 1e-12 or notional <= 1e-8:
        return None
    return {
        "qty": _round_qty(qty),
        "notional_usd": _round_money(notional),
        "fee_usd": _round_money(fee),
        "risk_usd": _round_money(qty * stop_dist),
        "capped": capped,
        "stop_distance": stop_dist,
    }


def _open_symbols(portfolio: dict) -> set:
    return {p["symbol"] for p in portfolio.get("open_positions") or []}


def _already_traded_bar(portfolio: dict, symbol: str, bar_time_utc: Optional[str]) -> bool:
    if not bar_time_utc:
        return False
    for pos in portfolio.get("open_positions") or []:
        if pos.get("symbol") == symbol and pos.get("bar_time_utc") == bar_time_utc:
            return True
    for trade in portfolio.get("closed_trades") or []:
        if trade.get("symbol") == symbol and trade.get("bar_time_utc") == bar_time_utc:
            return True
    return False


def snapshot_equity(portfolio: dict, now: datetime, event: str, force: bool = False) -> None:
    ts = iso(now)
    history = portfolio.setdefault("equity_history", [])
    point = {
        "timestamp_utc": ts,
        "equity_usd": _round_money(portfolio["equity_usd"]),
        "cash_usd": _round_money(portfolio["cash_usd"]),
        "open_positions": len(portfolio.get("open_positions") or []),
        "event": event,
    }
    if history and not force and event == "hourly":
        last = history[-1]
        same_hour = hour_key(str(last.get("timestamp_utc") or "")) == hour_key(ts)
        if same_hour:
            if last.get("event") == "hourly":
                history[-1] = point
            return
    history.append(point)


def compute_metrics(portfolio: dict) -> dict:
    start = float(portfolio.get("starting_equity_usd") or STARTING_EQUITY_USD)
    equity = float(portfolio.get("equity_usd") or start)
    trades = portfolio.get("closed_trades") or []
    wins = [t for t in trades if float(t.get("pnl_usd") or 0.0) > 0]
    gross_profit = sum(float(t["pnl_usd"]) for t in trades if float(t.get("pnl_usd") or 0.0) > 0)
    gross_loss = abs(sum(float(t["pnl_usd"]) for t in trades if float(t.get("pnl_usd") or 0.0) < 0))
    if gross_loss > 0:
        profit_factor = round(gross_profit / gross_loss, 4)
    else:
        profit_factor = None
    win_rate = (len(wins) / len(trades) * 100.0) if trades else 0.0

    peak = start
    max_dd = 0.0
    for pt in portfolio.get("equity_history") or []:
        eq = float(pt.get("equity_usd") or start)
        if eq > peak:
            peak = eq
        if peak > 0:
            dd = (eq / peak - 1.0) * 100.0
            if dd < max_dd:
                max_dd = dd
    if equity > peak:
        peak = equity
    if peak > 0:
        dd_now = (equity / peak - 1.0) * 100.0
        if dd_now < max_dd:
            max_dd = dd_now

    return {
        "equity": _round_money(equity),
        "total_return_pct": round((equity / start - 1.0) * 100.0, 4) if start else 0.0,
        "win_rate_pct": round(win_rate, 4),
        "profit_factor": profit_factor,
        "max_drawdown_pct": round(max_dd, 4),
        "total_trades": len(trades),
    }


def refresh_portfolio_totals(portfolio: dict, prices: Dict[str, float], now: datetime) -> None:
    equity = mark_equity(portfolio, prices)
    portfolio["equity_usd"] = _round_money(equity)
    peak = float(portfolio.get("peak_equity_usd") or equity)
    if equity > peak:
        peak = equity
    portfolio["peak_equity_usd"] = _round_money(peak)
    portfolio["updated_at_utc"] = iso(now)
    portfolio["metrics"] = compute_metrics(portfolio)


def exit_reason(pos: dict, mark: float, now: datetime) -> Optional[str]:
    side = pos["side"]
    stop = float(pos["stop"])
    target = float(pos["target"])
    if side == "LONG":
        if mark <= stop:
            return "stop"
        if mark >= target:
            return "target2R"
    else:
        if mark >= stop:
            return "stop"
        if mark <= target:
            return "target2R"
    try:
        opened = parse_iso(pos["opened_at"])
        age_h = (now - opened).total_seconds() / 3600.0
        if age_h >= TIME_STOP_HOURS:
            return "time"
    except Exception:
        return None
    return None


def close_position(portfolio: dict, pos: dict, mid: float, reason: str,
                   now: datetime) -> dict:
    side = pos["side"]
    qty = float(pos["qty"])
    fill = apply_slippage(mid, side, is_entry=False)
    exit_fee = fee_usd(qty, fill)
    entry = float(pos["entry"])
    entry_fee = float(pos.get("entry_fee_usd") or 0.0)
    if side == "LONG":
        portfolio["cash_usd"] = _round_money(float(portfolio["cash_usd"]) + qty * fill - exit_fee)
        gross = qty * (fill - entry)
    else:
        portfolio["cash_usd"] = _round_money(float(portfolio["cash_usd"]) - qty * fill - exit_fee)
        gross = qty * (entry - fill)
    pnl = gross - entry_fee - exit_fee
    notional = qty * entry
    risk = float(pos.get("risk_usd") or 0.0)
    trade = {
        "symbol": pos["symbol"],
        "asset_class": pos.get("asset_class"),
        "side": side,
        "qty": qty,
        "entry": _round_px(entry),
        "exit": _round_px(fill),
        "stop": pos.get("stop"),
        "target": pos.get("target"),
        "reason": reason,
        "pnl_usd": _round_money(pnl),
        "pnl_pct": round((pnl / notional) * 100.0, 4) if notional else 0.0,
        "r_multiple": round(pnl / risk, 4) if risk > 1e-12 else None,
        "entry_fee_usd": _round_money(entry_fee),
        "exit_fee_usd": _round_money(exit_fee),
        "opened_at": pos["opened_at"],
        "closed_at": iso(now),
        "bar_time_utc": pos.get("bar_time_utc"),
        "mid_exit": _round_px(mid),
    }
    portfolio["closed_trades"].append(trade)
    portfolio["open_positions"] = [p for p in portfolio["open_positions"] if p is not pos]
    return trade


def manage_open_positions(portfolio: dict, prices: Dict[str, float],
                          now: datetime) -> List[dict]:
    closed: List[dict] = []
    for pos in list(portfolio.get("open_positions") or []):
        mark = prices.get(pos["symbol"])
        if mark is None or mark <= 0:
            mark = float(pos.get("mark_px") or 0.0)
        if mark <= 0:
            continue
        pos["mark_px"] = _round_px(mark)
        reason = exit_reason(pos, mark, now)
        if reason is None:
            continue
        # Time-stop may fire on a stale last mark when a fresh quote is missing.
        trade = close_position(portfolio, pos, mark, reason, now)
        closed.append(trade)
        refresh_portfolio_totals(portfolio, prices, now)
        snapshot_equity(portfolio, now, "close", force=True)
    return closed


def _levels_ok(side: str, fill: float, stop: float, target: float) -> bool:
    if min(fill, stop, target) <= 0:
        return False
    if side == "LONG":
        return stop < fill < target
    return target < fill < stop


def open_from_spike(portfolio: dict, spike: dict, mid: float, now: datetime) -> Optional[dict]:
    symbol = str(spike.get("symbol") or "")
    if not symbol or mid <= 0:
        return None
    if len(portfolio.get("open_positions") or []) >= MAX_OPEN_POSITIONS:
        return None
    if symbol in _open_symbols(portfolio):
        return None
    if _already_traded_bar(portfolio, symbol, spike.get("bar_time_utc")):
        return None

    side = side_from_direction(spike.get("direction") or "")
    if side is None:
        ret = spike.get("bar_return_pct")
        if ret is None:
            return None
        side = "LONG" if float(ret) >= 0 else "SHORT"

    stop = spike.get("stop_loss")
    target = spike.get("target_2r")
    try:
        stop_f = float(stop)
        target_f = float(target)
    except (TypeError, ValueError):
        return None

    fill = apply_slippage(mid, side, is_entry=True)
    if not _levels_ok(side, fill, stop_f, target_f):
        return None

    equity = float(portfolio.get("equity_usd") or portfolio.get("cash_usd") or STARTING_EQUITY_USD)
    sized = size_position(equity, float(portfolio["cash_usd"]), side, fill, stop_f)
    if not sized:
        return None

    qty = float(sized["qty"])
    fee = float(sized["fee_usd"])
    if side == "LONG":
        portfolio["cash_usd"] = _round_money(float(portfolio["cash_usd"]) - qty * fill - fee)
    else:
        portfolio["cash_usd"] = _round_money(float(portfolio["cash_usd"]) + qty * fill - fee)

    pos = {
        "symbol": symbol,
        "asset_class": spike.get("asset_class"),
        "side": side,
        "qty": qty,
        "entry": _round_px(fill),
        "mid_entry": _round_px(mid),
        "stop": _round_px(stop_f),
        "target": _round_px(target_f),
        "planned_entry": spike.get("pullback_entry"),
        "mark_px": _round_px(mid),
        "notional_usd": sized["notional_usd"],
        "risk_usd": sized["risk_usd"],
        "entry_fee_usd": fee,
        "unrealized_pnl_usd": 0.0,
        "opened_at": iso(now),
        "bar_time_utc": spike.get("bar_time_utc"),
        "vol_ratio": spike.get("vol_ratio"),
        "direction": spike.get("direction"),
    }
    portfolio.setdefault("open_positions", []).append(pos)
    return pos


def open_new_spikes(portfolio: dict, spikes: Iterable[dict], prices: Dict[str, float],
                    now: datetime) -> List[dict]:
    opened: List[dict] = []
    for spike in spikes:
        if len(portfolio.get("open_positions") or []) >= MAX_OPEN_POSITIONS:
            break
        symbol = spike.get("symbol")
        mid = prices.get(symbol) if symbol else None
        if mid is None:
            try:
                mid = float(spike.get("price") or 0.0)
            except (TypeError, ValueError):
                mid = 0.0
        if not mid or mid <= 0:
            continue
        pos = open_from_spike(portfolio, spike, float(mid), now)
        if pos:
            opened.append(pos)
            refresh_portfolio_totals(portfolio, prices, now)
            snapshot_equity(portfolio, now, "open", force=True)
    return opened


def prices_from_scan(ctxs: Optional[dict] = None, stock_rows: Optional[List[dict]] = None,
                     crypto_rows: Optional[List[dict]] = None) -> Dict[str, float]:
    """Live HL mids for crypto; latest scanned 1h close for stocks."""
    prices: Dict[str, float] = {}
    for symbol, ctx in (ctxs or {}).items():
        mid = None
        if isinstance(ctx, dict):
            mid = ctx.get("midPx")
            if mid is None:
                mid = ctx.get("markPx")
        try:
            px = float(mid)
        except (TypeError, ValueError):
            continue
        if px > 0:
            prices[str(symbol)] = px
    for row in crypto_rows or []:
        symbol = row.get("symbol")
        if symbol and symbol not in prices:
            try:
                px = float(row.get("price") or 0.0)
            except (TypeError, ValueError):
                continue
            if px > 0:
                prices[str(symbol)] = px
    for row in stock_rows or []:
        symbol = row.get("symbol")
        try:
            px = float(row.get("price") or 0.0)
        except (TypeError, ValueError):
            continue
        if symbol and px > 0:
            prices[str(symbol)] = px
    return prices


def run_cycle(portfolio: dict, spikes: List[dict], prices: Dict[str, float],
              now: Optional[datetime] = None) -> Tuple[dict, dict]:
    """Mark/close existing positions, then open new spike entries. Paper only."""
    now = now or utc_now()
    refresh_portfolio_totals(portfolio, prices, now)
    closed = manage_open_positions(portfolio, prices, now)
    opened = open_new_spikes(portfolio, spikes, prices, now)
    refresh_portfolio_totals(portfolio, prices, now)
    snapshot_equity(portfolio, now, "hourly", force=False)
    portfolio["metrics"] = compute_metrics(portfolio)
    summary = {
        "closed": closed,
        "opened": opened,
        "equity_usd": portfolio["equity_usd"],
        "open_positions": len(portfolio.get("open_positions") or []),
        "metrics": portfolio["metrics"],
    }
    return portfolio, summary


def run_execute_cycle(spikes: List[dict], prices: Dict[str, float],
                      now: Optional[datetime] = None,
                      path: Optional[Path] = None) -> Tuple[dict, dict]:
    path = path or PORTFOLIO_PATH
    now = now or utc_now()
    portfolio = load_portfolio(path, now=now)
    portfolio, summary = run_cycle(portfolio, spikes, prices, now=now)
    save_portfolio(portfolio, path)
    return portfolio, summary

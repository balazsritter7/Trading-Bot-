#!/usr/bin/env python3
"""
Hyperliquid 26-coin Risk-Adjusted RS Long/Short — Paper / Shadow & Testnet Bot.

SAFETY GUARANTEE:
  - Mainnet (https://api.hyperliquid.xyz/info) is strictly READ-ONLY market data.
  - ZERO real-money orders can ever be sent by this script.
  - Optional Testnet execution (https://api.hyperliquid-testnet.xyz) activates ONLY
    when BOTH --testnet is passed AND HL_TESTNET_PRIVATE_KEY env var is set.

Calibrated Live Strategy (26-coin Risk-Adjusted RS Long/Short):
  - Universe: BTC, ETH, SOL, HYPE, VVV, SUI, XRP, DOGE, AVAX, LINK, AAVE, TAO,
              ZEC, NEAR, PUMP, STRK, XMR, ENA, UNI, BNB, PAXG,
              kPEPE, FARTCOIN, WIF, SPX, kBONK
  - Signal:   14-day return / 20-day annualized volatility (strictly completed UTC 1d bars)
  - Weights:  Long Top 3 (+60% -> +20% each) | Short Bottom 3 (-40% -> -13.33% each)
  - Regime:   Active ONLY when BTC completed 1d close > SMA20 (else 100% Cash)
  - Sizing:   VT35 / 1.00x leverage (calibrated R1 daily rebalance; hard cap 3.0x gross)
              Inverse-vol weights with a tighter cap on high-vol / memecoin perps.
  - Turnover: Rebalance deadband (3% of equity or $150) plus rank hysteresis (keep K if still in K+2).
  - Risk:     Per-position stop (-6% or 2.5x ATR14); DD brake halves gross at -4% and goes CASH at -6.5%.
  - Costs:    Live HL L2 top-of-book bid/ask + 1.5 bps extra slippage + 3.5 bps HL taker fee
              + exact real Hyperliquid hourly funding accrual via /info fundingHistory.
"""
import argparse
import csv
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import requests

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from accounting.funding import FEE_PROFILE, accrue_from_history
from macro.macro_regime import compute_macro_regime, snapshot_for_state

HL_MAINNET_INFO_URL = "https://api.hyperliquid.xyz/info"
HL_TESTNET_BASE_URL = "https://api.hyperliquid-testnet.xyz"

# Original 12-coin universe kept as a backwards-compatible alias.
CORE12 = [
    "BTC", "ETH", "SOL", "HYPE", "VVV", "SUI",
    "XRP", "DOGE", "AVAX", "LINK", "AAVE", "TAO",
]
UNIVERSE = CORE12 + [
    "ZEC", "NEAR", "PUMP", "STRK", "XMR", "ENA", "UNI", "BNB", "PAXG",
    "kPEPE", "FARTCOIN", "WIF", "SPX", "kBONK",
]
MIN_DAILY_BARS_FOR_SCORE = 21  # r14 needs t and t-14; vol20 needs a 20-day window

DEFAULT_STATE_DIR = str(Path(__file__).resolve().parent / "state")
DEFAULT_START_CAPITAL = 10000.0
ALLOCATION_SCALE = 0.35          # Equivalent 35% ($3,500 on $10k) portfolio slice readout
DEFAULT_VT = 0.35                # 35% annualized vol target
DEFAULT_LEV = 1.00               # 1.00x base leverage multiplier
MAX_GROSS_LEV = 3.00             # Hard gross leverage cap
TOP_K = 3
LONG_WEIGHT = 0.60
SHORT_WEIGHT = 0.40
HL_TAKER_FEE = 0.00035           # 3.5 bps HL perp taker fee
EXTRA_SLIPPAGE_BPS = 1.5         # Conservative extra slippage beyond live top-of-book


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return float(default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return float(default)


# Turnover controls (override with HL_* env vars).
REBALANCE_DEADBAND_FRAC = _env_float("HL_REBALANCE_DEADBAND_FRAC", 0.03)
MIN_TRADE_NOTIONAL_USD = _env_float("HL_MIN_TRADE_NOTIONAL_USD", 150.0)
RANK_HYSTERESIS = int(_env_float("HL_RANK_HYSTERESIS", 2))

# HyroTrader-safe drawdown / stop controls.
DD_BRAKE_HALF_PCT = _env_float("HL_DD_BRAKE_HALF_PCT", -4.0)
DD_BRAKE_CASH_PCT = _env_float("HL_DD_BRAKE_CASH_PCT", -6.5)
DD_BRAKE_RECOVER_PCT = _env_float("HL_DD_BRAKE_RECOVER_PCT", -3.0)
POSITION_STOP_PCT = _env_float("HL_POSITION_STOP_PCT", -6.0)
POSITION_STOP_ATR_MULT = _env_float("HL_POSITION_STOP_ATR_MULT", 2.5)
MAX_ABS_WEIGHT = _env_float("HL_MAX_ABS_WEIGHT", 0.20)
MAX_ABS_WEIGHT_HIGH_VOL = _env_float("HL_MAX_ABS_WEIGHT_HIGH_VOL", 0.10)
MAX_FINAL_WEIGHT = _env_float("HL_MAX_FINAL_WEIGHT", 0.28)
MAX_FINAL_WEIGHT_HIGH_VOL = _env_float("HL_MAX_FINAL_WEIGHT_HIGH_VOL", 0.12)
ATR_PERIOD = 14
HIGH_VOL_COINS = frozenset({"FARTCOIN", "kPEPE", "SPX", "kBONK", "WIF", "ZEC"})


class HyperliquidInfoClient:
    def __init__(self, url: str = HL_MAINNET_INFO_URL):
        self.url = url
        self.session = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "User-Agent": "HL-RS-PaperBot/1.0",
        })

    def post(self, payload: dict, retries: int = 8):
        for attempt in range(retries):
            try:
                r = self.session.post(self.url, json=payload, timeout=20)
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(min(10.0, 1.0 * (1.6 ** attempt)))
                    continue
                r.raise_for_status()
                return r.json()
            except Exception as exc:
                if attempt == retries - 1:
                    raise RuntimeError(f"HL API failed ({payload.get('type')}): {exc}") from exc
                time.sleep(min(8.0, 0.8 + attempt * 1.2))
        raise RuntimeError(f"HL API exhausted retries ({payload.get('type')})")

    def get_meta_and_ctxs(self, extra_coins: Optional[List[str]] = None) -> Dict[str, dict]:
        meta, ctxs = self.post({"type": "metaAndAssetCtxs"})
        wanted = set(UNIVERSE)
        if extra_coins:
            wanted.update(extra_coins)
        out = {}
        for u, ctx in zip(meta["universe"], ctxs):
            name = u["name"]
            if name in wanted:
                out[name] = {
                    "szDecimals": int(u.get("szDecimals", 4)),
                    "maxLeverage": float(u.get("maxLeverage", 10)),
                    "markPx": float(ctx["markPx"]),
                    "oraclePx": float(ctx["oraclePx"]),
                    "midPx": float(ctx["midPx"]) if ctx.get("midPx") is not None else float(ctx["markPx"]),
                    "funding1h": float(ctx.get("funding", 0.0)),
                    "openInterest": float(ctx.get("openInterest", 0.0)),
                    "dayNtlVlm": float(ctx.get("dayNtlVlm", 0.0)),
                }
        if "BTC" not in out:
            raise RuntimeError("Missing BTC in HL metaAndAssetCtxs")
        missing = [c for c in UNIVERSE if c not in out]
        if missing:
            print(f"[WARN] Skipping coins missing from HL metaAndAssetCtxs: {missing}")
        loaded = [c for c in UNIVERSE if c in out]
        if len(loaded) < 2 * TOP_K:
            raise RuntimeError(
                f"Need at least {2 * TOP_K} universe coins in HL metaAndAssetCtxs, got {loaded}"
            )
        return out

    def get_top_of_book(self, coin: str) -> Tuple[float, float, float]:
        book = self.post({"type": "l2Book", "coin": coin})
        bids, asks = book["levels"]
        best_bid = float(bids[0]["px"])
        best_ask = float(asks[0]["px"])
        mid = 0.5 * (best_bid + best_ask)
        spread_bps = ((best_ask - best_bid) / mid * 10000.0) if mid > 0 else 0.0
        return best_bid, best_ask, spread_bps

    def get_completed_daily_ohlc(self, coin: str, days_back: int = 230) -> Dict[str, dict]:
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - days_back * 86400 * 1000
        candles = self.post({
            "type": "candleSnapshot",
            "req": {"coin": coin, "interval": "1d", "startTime": start_ms, "endTime": now_ms},
        })
        completed = {}
        for c in candles:
            if int(c["T"]) < now_ms:
                dt = datetime.fromtimestamp(int(c["t"]) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
                completed[dt] = {
                    "o": float(c["o"]),
                    "h": float(c["h"]),
                    "l": float(c["l"]),
                    "c": float(c["c"]),
                }
        return completed

    def get_completed_daily_candles(self, coin: str, days_back: int = 230) -> Dict[str, float]:
        ohlc = self.get_completed_daily_ohlc(coin, days_back=days_back)
        return {dt: float(bar["c"]) for dt, bar in ohlc.items()}

    def get_funding_history(self, coin: str, start_ms: int, end_ms: int) -> List[dict]:
        rows = []
        cursor = start_ms
        while cursor < end_ms:
            batch = self.post({
                "type": "fundingHistory",
                "coin": coin,
                "startTime": cursor,
                "endTime": end_ms,
            })
            if not batch:
                break
            rows.extend(batch)
            last_t = int(batch[-1]["time"])
            if len(batch) < 500 or last_t <= cursor:
                break
            cursor = last_t + 1
            time.sleep(0.05)
        return rows


class TestnetExecutor:
    """Optional mirror executor for Hyperliquid TESTNET ONLY (never mainnet)."""
    def __init__(self, private_key: str):
        try:
            from eth_account import Account
            from hyperliquid.exchange import Exchange
        except ImportError as exc:
            raise RuntimeError(
                "Testnet execution requires hyperliquid-python-sdk and eth-account. "
                "Install in venv: pip install hyperliquid-python-sdk eth-account"
            ) from exc
        self.wallet = Account.from_key(private_key)
        self.exchange = Exchange(self.wallet, base_url=HL_TESTNET_BASE_URL)
        self.address = self.wallet.address

    def market_order(self, coin: str, is_buy: bool, sz: float) -> dict:
        return self.exchange.market_open(coin, is_buy, sz, slippage=0.01)


def current_book_sides(positions: Optional[Dict[str, dict]]) -> Tuple[List[str], List[str]]:
    longs: List[str] = []
    shorts: List[str] = []
    for coin, pos in (positions or {}).items():
        qty = float((pos or {}).get("qty") or 0.0)
        if qty > 1e-12:
            longs.append(coin)
        elif qty < -1e-12:
            shorts.append(coin)
    return longs, shorts


def select_long_short_books(
    ranked_scores: List[Tuple[str, float]],
    current_positions: Optional[Dict[str, dict]] = None,
    top_k: int = TOP_K,
    hysteresis: int = RANK_HYSTERESIS,
) -> Tuple[List[str], List[str]]:
    """Keep incumbent longs/shorts while they remain inside K+hysteresis ranks."""
    ranked = [coin for coin, _ in ranked_scores]
    n = len(ranked)
    if n < 2 * top_k:
        return [], []
    rank = {coin: i + 1 for i, coin in enumerate(ranked)}
    held_longs, held_shorts = current_book_sides(current_positions)
    band = max(0, int(hysteresis))

    longs: List[str] = []
    for coin in sorted(held_longs, key=lambda c: rank.get(c, n + 1)):
        if coin in rank and rank[coin] <= top_k + band and coin not in longs:
            longs.append(coin)
        if len(longs) >= top_k:
            break
    for coin in ranked:
        if len(longs) >= top_k:
            break
        if coin not in longs and coin not in held_shorts:
            longs.append(coin)
    longs = longs[:top_k]

    shorts: List[str] = []
    worst_keep = n - (top_k + band) + 1
    for coin in sorted(held_shorts, key=lambda c: rank.get(c, 0), reverse=True):
        if coin in rank and rank[coin] >= worst_keep and coin not in longs and coin not in shorts:
            shorts.append(coin)
        if len(shorts) >= top_k:
            break
    for coin in reversed(ranked):
        if len(shorts) >= top_k:
            break
        if coin not in shorts and coin not in longs:
            shorts.append(coin)
    return longs, shorts[:top_k]


def _coin_vol(vol_by_coin: Dict[str, float], coin: str) -> float:
    return max(float(vol_by_coin.get(coin, 0.50) or 0.50), 0.05)


def inverse_vol_capped_weights(
    longs: List[str],
    shorts: List[str],
    vol_by_coin: Dict[str, float],
) -> Dict[str, float]:
    """Split 60/40 by inverse vol, then cap high-vol names and redistribute leftover."""

    def _book(coins: List[str], budget: float, sign: float) -> Dict[str, float]:
        if not coins or budget <= 0:
            return {}
        inv = {coin: 1.0 / _coin_vol(vol_by_coin, coin) for coin in coins}
        total = sum(inv.values())
        weights = {coin: (inv[coin] / total) * budget for coin in coins}
        for _ in range(len(coins) + 2):
            overflow = 0.0
            free: List[str] = []
            for coin in coins:
                cap = MAX_ABS_WEIGHT_HIGH_VOL if coin in HIGH_VOL_COINS else MAX_ABS_WEIGHT
                if weights[coin] > cap + 1e-12:
                    overflow += weights[coin] - cap
                    weights[coin] = cap
                elif weights[coin] < cap - 1e-12:
                    free.append(coin)
            if overflow <= 1e-12 or not free:
                break
            free_inv = sum(inv[coin] for coin in free)
            if free_inv <= 1e-12:
                break
            for coin in free:
                weights[coin] += overflow * inv[coin] / free_inv
        return {coin: sign * weights[coin] for coin in coins}

    out = {}
    out.update(_book(longs, LONG_WEIGHT, 1.0))
    out.update(_book(shorts, SHORT_WEIGHT, -1.0))
    return out


def clip_final_target_weights(weights: Dict[str, float]) -> Dict[str, float]:
    clipped = {}
    for coin, weight in (weights or {}).items():
        cap = MAX_FINAL_WEIGHT_HIGH_VOL if coin in HIGH_VOL_COINS else MAX_FINAL_WEIGHT
        clipped[coin] = float(max(-cap, min(cap, float(weight))))
    return {coin: wt for coin, wt in clipped.items() if abs(wt) > 1e-6}


def compute_atr14(ohlc: Dict[str, dict], period: int = ATR_PERIOD) -> Optional[float]:
    dates = sorted(ohlc or {})
    if len(dates) < period + 1:
        return None
    trs: List[float] = []
    prev_close: Optional[float] = None
    for dt in dates:
        bar = ohlc[dt]
        high = float(bar["h"])
        low = float(bar["l"])
        close = float(bar["c"])
        if prev_close is None:
            tr = high - low
        else:
            tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
        prev_close = close
    window = trs[-period:]
    if not window:
        return None
    return float(sum(window) / len(window))


def position_pnl_pct(qty: float, entry: float, mark: float) -> float:
    if abs(qty) < 1e-12 or entry <= 0 or mark <= 0:
        return 0.0
    if qty > 0:
        return (mark / entry - 1.0) * 100.0
    return ((entry - mark) / entry) * 100.0


def position_stop_hit(qty: float, entry: float, mark: float, atr: Optional[float] = None) -> bool:
    pnl_pct = position_pnl_pct(qty, entry, mark)
    if pnl_pct <= POSITION_STOP_PCT:
        return True
    if atr is None or atr <= 0 or entry <= 0 or mark <= 0:
        return False
    stop_dist = POSITION_STOP_ATR_MULT * float(atr)
    if qty > 0:
        return mark <= entry - stop_dist
    if qty < 0:
        return mark >= entry + stop_dist
    return False


def stopped_position_coins(
    state: dict,
    meta_ctxs: Dict[str, dict],
    atr_by_coin: Optional[Dict[str, float]] = None,
) -> List[str]:
    stopped = []
    atr_by_coin = atr_by_coin or {}
    for coin, pos in (state.get("positions") or {}).items():
        if coin not in meta_ctxs:
            continue
        qty = float(pos.get("qty") or 0.0)
        entry = float(pos.get("avg_entry_px") or 0.0)
        mark = float(meta_ctxs[coin]["markPx"])
        atr = atr_by_coin.get(coin)
        if position_stop_hit(qty, entry, mark, atr):
            stopped.append(coin)
    return stopped


def portfolio_drawdown_pct(equity: float, peak: float) -> float:
    if peak <= 0:
        return 0.0
    return round(((equity / peak) - 1.0) * 100.0, 4)


def resolve_dd_brake_mode(dd_pct: float, prev_mode: Optional[str], regime_on: bool) -> str:
    prev = (prev_mode or "normal").strip().lower()
    if dd_pct <= DD_BRAKE_CASH_PCT:
        # Stay defensive on the breach; resume half-size only after regime recovers.
        if prev == "cash" and regime_on:
            return "half"
        return "cash"
    if prev == "cash":
        if not regime_on:
            return "cash"
        return "half" if dd_pct <= DD_BRAKE_RECOVER_PCT else "normal"
    if dd_pct <= DD_BRAKE_HALF_PCT:
        return "half"
    if prev == "half" and dd_pct <= DD_BRAKE_RECOVER_PCT:
        return "half"
    return "normal"


def apply_drawdown_brake(sig: dict, state: dict) -> dict:
    out = dict(sig)
    equity = float(state.get("equity_usd") or 0.0)
    peak = float(state.get("peak_equity_usd") or equity or 0.0)
    dd_pct = portfolio_drawdown_pct(equity, peak)
    prev_mode = ((state.get("dd_brake") or {}).get("mode")) or "normal"
    mode = resolve_dd_brake_mode(dd_pct, prev_mode, bool(sig.get("regime_on")))
    out["dd_pct"] = dd_pct
    out["dd_brake_mode"] = mode
    weights = dict(sig.get("target_weights") or {})
    if mode == "cash":
        weights = {}
        out["effective_scale"] = 0.0
        out["target_gross_x"] = 0.0
        out["target_net_x"] = 0.0
        if sig.get("regime_on"):
            out["regime_label"] = "RISK-OFF / CASH (DD BRAKE)"
    elif mode == "half":
        weights = {coin: float(weight) * 0.5 for coin, weight in weights.items()}
        out["effective_scale"] = float(sig.get("effective_scale") or 0.0) * 0.5
        out["target_gross_x"] = float(sig.get("target_gross_x") or 0.0) * 0.5
        out["target_net_x"] = float(sig.get("target_net_x") or 0.0) * 0.5
    out["target_weights"] = clip_final_target_weights(weights)
    if out["target_weights"]:
        out["target_gross_x"] = float(sum(abs(w) for w in out["target_weights"].values()))
        out["target_net_x"] = float(sum(out["target_weights"].values()))
    return out


def apply_position_stops(sig: dict, stopped: List[str]) -> dict:
    if not stopped:
        return sig
    out = dict(sig)
    weights = dict(sig.get("target_weights") or {})
    for coin in stopped:
        weights.pop(coin, None)
    out["target_weights"] = weights
    out["stopped_coins"] = list(stopped)
    out["target_gross_x"] = float(sum(abs(w) for w in weights.values()))
    out["target_net_x"] = float(sum(weights.values()))
    return out


def apply_live_risk_overlays(
    sig: dict,
    state: dict,
    meta_ctxs: Dict[str, dict],
) -> dict:
    atr_by_coin = dict(sig.get("atr14_by_coin") or {})
    stopped = stopped_position_coins(state, meta_ctxs, atr_by_coin)
    out = apply_position_stops(sig, stopped)
    out = apply_drawdown_brake(out, state)
    # Stops still flatten even if the brake later rebuilds weights.
    if stopped:
        out = apply_position_stops(out, stopped)
    return out


def _load_closes_and_ohlc(client, coin: str) -> Tuple[Dict[str, float], Optional[Dict[str, dict]]]:
    if hasattr(client, "get_completed_daily_ohlc"):
        try:
            ohlc = client.get_completed_daily_ohlc(coin, days_back=230)
            closes = {dt: float(bar["c"]) for dt, bar in (ohlc or {}).items()}
            return closes, ohlc
        except Exception:
            pass
    closes = client.get_completed_daily_candles(coin, days_back=230)
    return closes, None


def compute_signals_and_macro(
    client: HyperliquidInfoClient,
    meta_ctxs: Dict[str, dict],
    vt: float,
    lev: float,
    current_positions: Optional[Dict[str, dict]] = None,
) -> dict:
    coins = [c for c in UNIVERSE if c in meta_ctxs]
    closes_by_coin: Dict[str, Dict[str, float]] = {}
    ohlc_by_coin: Dict[str, Dict[str, dict]] = {}
    skipped: List[Tuple[str, str]] = []
    for coin in coins:
        try:
            cmap, ohlc = _load_closes_and_ohlc(client, coin)
        except Exception as exc:
            skipped.append((coin, f"candle fetch failed: {exc}"))
            print(f"[WARN] Skipping {coin}: candle fetch failed ({exc})")
            time.sleep(0.05)
            continue
        if len(cmap) < MIN_DAILY_BARS_FOR_SCORE:
            skipped.append((coin, f"only {len(cmap)} completed daily candles"))
            print(f"[WARN] Skipping {coin}: only {len(cmap)} completed daily candles")
            time.sleep(0.05)
            continue
        closes_by_coin[coin] = cmap
        if ohlc:
            ohlc_by_coin[coin] = ohlc
        time.sleep(0.05)

    if "BTC" not in closes_by_coin:
        raise RuntimeError("Insufficient completed daily candles for BTC")

    dates = sorted(closes_by_coin["BTC"].keys())
    if len(dates) < 60:
        raise RuntimeError(f"Insufficient completed daily candles for BTC: {len(dates)}")

    scored_coins = [c for c in coins if c in closes_by_coin]
    T = len(dates)
    N = len(scored_coins)
    close = np.full((T, N), np.nan, dtype=np.float64)
    for j, coin in enumerate(scored_coins):
        cmap = closes_by_coin[coin]
        for t, d in enumerate(dates):
            if d in cmap:
                close[t, j] = cmap[d]

    ret = np.full((T, N), np.nan, dtype=np.float64)
    valid = np.isfinite(close[1:]) & np.isfinite(close[:-1]) & (close[:-1] > 0)
    ret[1:][valid] = close[1:][valid] / close[:-1][valid] - 1.0
    finite_ret = np.isfinite(ret)
    ret[finite_ret] = np.clip(ret[finite_ret], -0.95, 3.0)

    def scores_and_vol_at(t_signal: int) -> Tuple[Dict[str, float], Dict[str, float]]:
        scores: Dict[str, float] = {}
        vols: Dict[str, float] = {}
        if t_signal < 20:
            return scores, vols
        c1 = close[t_signal]
        c0 = close[t_signal - 14]
        seg_ret = ret[t_signal - 19 : t_signal + 1]
        vol20 = np.nanstd(seg_ret, axis=0) * math.sqrt(365.0)
        finite_counts = np.sum(np.isfinite(seg_ret), axis=0)
        for j, coin in enumerate(scored_coins):
            if (
                np.isfinite(c1[j])
                and np.isfinite(c0[j])
                and c0[j] > 0
                and finite_counts[j] >= 15
                and np.isfinite(vol20[j])
                and vol20[j] >= 0.05
            ):
                r14 = c1[j] / c0[j] - 1.0
                scores[coin] = float(r14 / vol20[j])
                vols[coin] = float(vol20[j])
        return scores, vols

    def base_weights_at(
        t_signal: int,
        incumbents: Optional[Dict[str, dict]] = None,
    ) -> Tuple[np.ndarray, Dict[str, float]]:
        w = np.zeros(N, dtype=np.float64)
        scores, vols = scores_and_vol_at(t_signal)
        if len(scores) >= 2 * TOP_K:
            ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            longs, shorts = select_long_short_books(ranked, incumbents)
            if longs and shorts:
                raw = inverse_vol_capped_weights(longs, shorts, vols)
                for coin, weight in raw.items():
                    w[scored_coins.index(coin)] = float(weight)
        return w, scores

    g_base = np.zeros(T, dtype=np.float64)
    start_replay = max(21, T - 25)
    for t in range(start_replay, T):
        w_prev, _ = base_weights_at(t - 1)
        contrib = w_prev * np.nan_to_num(ret[t], nan=0.0)
        g_base[t] = float(np.sum(contrib))

    port_vol20 = max(0.08, float(np.std(g_base[T - 20 : T]) * math.sqrt(365.0)))
    last_completed_date = dates[-1]
    w_base, scores = base_weights_at(T - 1, incumbents=current_positions)
    _, live_vols = scores_and_vol_at(T - 1)
    atr14_by_coin = {}
    for coin, ohlc in ohlc_by_coin.items():
        atr = compute_atr14(ohlc)
        if atr is not None:
            atr14_by_coin[coin] = atr

    btc_idx = scored_coins.index("BTC")
    btc_close = float(close[-1, btc_idx])
    btc_sma20 = float(np.nanmean(close[T - 20 : T, btc_idx]))
    btc_sma200 = float(np.nanmean(close[T - 200 : T, btc_idx])) if T >= 200 else float("nan")
    regime_on = btc_close > btc_sma20
    regime_mult = 1.0 if regime_on else 0.0

    vt_mult = min(MAX_GROSS_LEV, vt / port_vol20) if vt > 0 else 1.0
    ge_base = float(np.sum(np.abs(w_base)))
    scale = regime_mult * vt_mult * lev
    if ge_base > 1e-6:
        scale = min(scale, MAX_GROSS_LEV / ge_base)

    w_target_arr = scale * w_base
    target_weights = clip_final_target_weights({
        scored_coins[j]: float(w_target_arr[j])
        for j in range(N)
        if abs(w_target_arr[j]) > 1e-6
    })
    target_gross_x = float(sum(abs(w) for w in target_weights.values()))
    target_net_x = float(sum(target_weights.values()))

    above_sma20 = 0
    above_sma50 = 0
    valid_breadth = 0
    for j in range(N):
        if np.isfinite(close[-1, j]):
            valid_breadth += 1
            if close[-1, j] > np.nanmean(close[T - 20 : T, j]):
                above_sma20 += 1
            if T >= 50 and close[-1, j] > np.nanmean(close[T - 50 : T, j]):
                above_sma50 += 1

    btc_vol20 = float(np.nanstd(ret[T - 20 : T, btc_idx]) * math.sqrt(365.0))
    fund_1h_map = {c: meta_ctxs[c]["funding1h"] for c in scored_coins}
    avg_fund_1h = float(np.mean(list(fund_1h_map.values())))
    avg_fund_ann = avg_fund_1h * 24.0 * 365.0
    max_fund_coin = max(fund_1h_map.items(), key=lambda kv: kv[1])
    min_fund_coin = min(fund_1h_map.items(), key=lambda kv: kv[1])
    ranked_scores = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)

    return {
        "last_completed_date_utc": last_completed_date,
        "regime_on": regime_on,
        "regime_label": "RISK-ON (BTC > SMA20)" if regime_on else "RISK-OFF / CASH (BTC <= SMA20)",
        "vt_target": vt,
        "base_lev": lev,
        "port_vol20_ann": port_vol20,
        "vt_mult": vt_mult,
        "effective_scale": scale,
        "target_gross_x": target_gross_x,
        "target_net_x": target_net_x,
        "target_weights": target_weights,
        "ranked_scores": ranked_scores,
        "vol20_by_coin": live_vols,
        "atr14_by_coin": atr14_by_coin,
        "universe": list(UNIVERSE),
        "scored_coins": scored_coins,
        "skipped_coins": skipped,
        "macro": {
            "btc_close": btc_close,
            "btc_mark": meta_ctxs["BTC"]["markPx"],
            "btc_sma20": btc_sma20,
            "btc_vs_sma20_pct": (btc_close / btc_sma20 - 1.0) * 100.0,
            "btc_sma200": btc_sma200,
            "btc_vs_sma200_pct": ((btc_close / btc_sma200 - 1.0) * 100.0) if np.isfinite(btc_sma200) else float("nan"),
            "btc_vol20_ann_pct": btc_vol20 * 100.0,
            "breadth_sma20": f"{above_sma20}/{valid_breadth}",
            "breadth_sma50": f"{above_sma50}/{valid_breadth}",
            "avg_funding_1h_bps": avg_fund_1h * 10000.0,
            "avg_funding_ann_pct": avg_fund_ann * 100.0,
            "highest_funding": (max_fund_coin[0], max_fund_coin[1] * 24.0 * 365.0 * 100.0),
            "lowest_funding": (min_fund_coin[0], min_fund_coin[1] * 24.0 * 365.0 * 100.0),
        },
    }


def state_paths(state_dir: str) -> Tuple[str, str, str]:
    os.makedirs(state_dir, exist_ok=True)
    return (
        os.path.join(state_dir, "portfolio.json"),
        os.path.join(state_dir, "trades.csv"),
        os.path.join(state_dir, "equity_curve.csv"),
    )


def init_portfolio(start_capital: float, vt: float, lev: float, testnet: bool) -> dict:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_ms = int(time.time() * 1000)
    return {
        "mode": "testnet+paper" if testnet else "paper_mainnet_data",
        "strategy": "Core26_RiskAdj_RS_L14_K3_NL60_40_R1",
        "created_at_utc": now_iso,
        "last_run_utc": now_iso,
        "last_rebalance_date_utc": None,
        "last_funding_ts_ms": now_ms,
        "starting_capital_usd": float(start_capital),
        "cash_usd": float(start_capital),
        "equity_usd": float(start_capital),
        "peak_equity_usd": float(start_capital),
        "max_drawdown_pct": 0.0,
        "realized_pnl_usd": 0.0,
        "unrealized_pnl_usd": 0.0,
        "cumulative_fees_usd": 0.0,
        "cumulative_funding_usd": 0.0,
        "total_trades": 0,
        "total_volume_usd": 0.0,
        "positions": {},
        "last_regime": None,
        "last_macro_regime": None,
        "config": {
            "vt": vt,
            "lev": lev,
            "cadence": "R1",
            "max_gross_lev": MAX_GROSS_LEV,
            "taker_fee_bps": HL_TAKER_FEE * 10000.0,
            "extra_slippage_bps": EXTRA_SLIPPAGE_BPS,
            "allocation_scale_ref": ALLOCATION_SCALE,
            "rebalance_deadband_frac": REBALANCE_DEADBAND_FRAC,
            "min_trade_notional_usd": MIN_TRADE_NOTIONAL_USD,
            "rank_hysteresis": RANK_HYSTERESIS,
            "dd_brake_half_pct": DD_BRAKE_HALF_PCT,
            "dd_brake_cash_pct": DD_BRAKE_CASH_PCT,
            "position_stop_pct": POSITION_STOP_PCT,
            "position_stop_atr_mult": POSITION_STOP_ATR_MULT,
        },
        "dd_brake": {"mode": "normal", "dd_pct": 0.0},
    }


def load_portfolio(state_dir: str, start_capital: float, vt: float, lev: float, testnet: bool) -> Tuple[dict, bool]:
    p_path, _, _ = state_paths(state_dir)
    if os.path.exists(p_path):
        with open(p_path, "r") as f:
            return json.load(f), True
    return init_portfolio(start_capital, vt, lev, testnet), False


def save_portfolio(state_dir: str, state: dict) -> None:
    p_path, _, _ = state_paths(state_dir)
    tmp = p_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2, sort_keys=False)
    os.replace(tmp, p_path)


def append_trades_csv(state_dir: str, rows: List[dict]) -> None:
    if not rows:
        return
    _, t_path, _ = state_paths(state_dir)
    fields = [
        "timestamp_utc", "rebalance_date_utc", "coin", "side", "qty",
        "fill_px", "mid_px", "spread_bps", "slippage_bps",
        "notional_usd", "fee_usd", "realized_pnl_usd", "reason",
    ]
    exists = os.path.exists(t_path)
    with open(t_path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if not exists:
            w.writeheader()
        for r in rows:
            w.writerow(r)


def append_equity_csv(state_dir: str, row: dict) -> None:
    _, _, e_path = state_paths(state_dir)
    fields = [
        "timestamp_utc", "rebalance_date_utc", "equity_usd", "equity_35pct_scale_usd",
        "return_pct", "drawdown_pct", "cash_usd", "gross_exposure_x", "net_exposure_x",
        "regime", "funding_delta_usd", "fees_delta_usd", "n_positions",
    ]
    exists = os.path.exists(e_path)
    with open(e_path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if not exists:
            w.writeheader()
        w.writerow(row)


def mark_portfolio(state: dict, meta_ctxs: Dict[str, dict]) -> Tuple[float, float, float]:
    unreal = 0.0
    gross_ntl = 0.0
    net_ntl = 0.0
    for coin, pos in state["positions"].items():
        mark = meta_ctxs[coin]["markPx"]
        qty = float(pos["qty"])
        entry = float(pos["avg_entry_px"])
        upnl = qty * (mark - entry)
        ntl = qty * mark
        pos["mark_px"] = mark
        pos["unrealized_pnl_usd"] = round(upnl, 4)
        pos["notional_usd"] = round(ntl, 2)
        unreal += upnl
        gross_ntl += abs(ntl)
        net_ntl += ntl

    equity = float(state["cash_usd"]) + unreal
    state["unrealized_pnl_usd"] = round(unreal, 4)
    state["equity_usd"] = round(equity, 4)
    if equity > state["peak_equity_usd"]:
        state["peak_equity_usd"] = round(equity, 4)
    dd_pct = ((equity / state["peak_equity_usd"]) - 1.0) * 100.0 if state["peak_equity_usd"] > 0 else 0.0
    if dd_pct < state["max_drawdown_pct"]:
        state["max_drawdown_pct"] = round(dd_pct, 4)

    gross_x = gross_ntl / equity if equity > 0 else 0.0
    net_x = net_ntl / equity if equity > 0 else 0.0
    return equity, gross_x, net_x


def accrue_real_funding(
    client: HyperliquidInfoClient,
    state: dict,
    meta_ctxs: Dict[str, dict],
) -> Tuple[float, int]:
    now_ms = int(time.time() * 1000)
    last_ms = int(state.get("last_funding_ts_ms", now_ms))
    if not state["positions"]:
        return 0.0, 0
    if now_ms <= last_ms + 60_000:
        return 0.0, 0

    total_funding = 0.0
    max_ts_seen = last_ms
    hours_processed = 0
    processed = dict(state.get("funding_processed") or {})
    ledger = list(state.get("funding_ledger") or [])

    for coin, pos in state["positions"].items():
        qty = float(pos["qty"])
        if abs(qty) < 1e-12:
            continue
        mark = float(meta_ctxs[coin]["markPx"])
        rows = client.get_funding_history(coin, last_ms + 1, now_ms)
        payment, coin_ledger, processed = accrue_from_history(
            coin=coin,
            qty=qty,
            rows=rows,
            processed=processed,
            mark_px=mark,
        )
        total_funding += payment
        hours_processed += len(coin_ledger)
        ledger.extend(coin_ledger)
        for item in coin_ledger:
            if int(item["time_ms"]) > max_ts_seen:
                max_ts_seen = int(item["time_ms"])

    if hours_processed == 0:
        # Keep the previous cursor so a missed hour is retried, not skipped.
        return 0.0, 0

    state["cash_usd"] = round(float(state["cash_usd"]) + total_funding, 6)
    state["cumulative_funding_usd"] = round(float(state["cumulative_funding_usd"]) + total_funding, 6)
    state["last_funding_ts_ms"] = max_ts_seen
    state["funding_processed"] = processed
    state["funding_ledger"] = ledger[-500:]
    state["fee_profile"] = FEE_PROFILE
    return total_funding, hours_processed


def round_qty(qty: float, sz_decimals: int) -> float:
    return round(qty, sz_decimals)


def should_skip_partial_rebalance(
    cur_qty: float,
    tgt_qty: float,
    delta_notional: float,
    equity: float,
) -> bool:
    """Skip tiny same-side resizes; always allow opens, flips, and full exits."""
    flattening = abs(tgt_qty) < 1e-12
    opening = abs(cur_qty) < 1e-12 and abs(tgt_qty) > 0
    flipping = cur_qty * tgt_qty < 0
    if flattening or opening or flipping:
        return False
    if delta_notional + 1e-9 < MIN_TRADE_NOTIONAL_USD:
        return True
    if equity > 0 and (delta_notional / equity) + 1e-12 < REBALANCE_DEADBAND_FRAC:
        return True
    return False


def build_proposed_orders(
    state: dict,
    target_weights: Dict[str, float],
    meta_ctxs: Dict[str, dict],
    equity: float,
    stopped_coins: Optional[List[str]] = None,
) -> List[dict]:
    coins_involved = sorted(set(state["positions"].keys()) | set(target_weights.keys()))
    stopped = set(stopped_coins or [])
    orders = []
    for coin in coins_involved:
        if coin not in meta_ctxs:
            continue
        cur_qty = float(state["positions"].get(coin, {}).get("qty", 0.0))
        mark = meta_ctxs[coin]["markPx"]
        sz_dec = meta_ctxs[coin]["szDecimals"]
        tgt_w = 0.0 if coin in stopped else float(target_weights.get(coin, 0.0))
        tgt_qty = 0.0 if abs(tgt_w) < 1e-9 else round_qty((tgt_w * equity) / mark, sz_dec)
        delta_qty = round_qty(tgt_qty - cur_qty, sz_dec)
        delta_ntl = abs(delta_qty) * mark

        if abs(delta_qty) < 10 ** (-sz_dec):
            continue
        if should_skip_partial_rebalance(cur_qty, tgt_qty, delta_ntl, equity):
            continue
        if abs(tgt_qty) > 0 and abs(cur_qty) < 1e-12 and delta_ntl < MIN_TRADE_NOTIONAL_USD:
            continue

        if coin in stopped:
            reason = "STOP_LOSS"
        elif tgt_w == 0.0 and not target_weights:
            reason = "FLATTEN_RISK_OFF"
        elif tgt_w == 0.0:
            reason = "CLOSE_ROTATION"
        elif cur_qty == 0.0:
            reason = "OPEN"
        else:
            reason = "REBALANCE"
        orders.append({
            "coin": coin,
            "cur_qty": cur_qty,
            "tgt_qty": tgt_qty,
            "delta_qty": delta_qty,
            "side": "BUY" if delta_qty > 0 else "SELL",
            "mark_px": mark,
            "est_notional_usd": round(delta_ntl, 2),
            "target_weight_pct": round(tgt_w * 100.0, 2),
            "reason": reason,
        })
    return orders


def execute_paper_order(
    state: dict,
    order: dict,
    best_bid: float,
    best_ask: float,
    spread_bps: float,
    rebalance_date_utc: str,
    now_iso: str,
) -> dict:
    coin = order["coin"]
    delta_qty = float(order["delta_qty"])
    mid = 0.5 * (best_bid + best_ask)
    slip_mult = EXTRA_SLIPPAGE_BPS / 10000.0
    fill_px = best_ask * (1.0 + slip_mult) if delta_qty > 0 else best_bid * (1.0 - slip_mult)

    notional = abs(delta_qty) * fill_px
    fee = notional * HL_TAKER_FEE
    realized = 0.0

    pos = state["positions"].get(coin)
    if pos is None:
        state["positions"][coin] = {
            "qty": delta_qty,
            "avg_entry_px": fill_px,
            "mark_px": order["mark_px"],
            "unrealized_pnl_usd": 0.0,
            "notional_usd": round(delta_qty * order["mark_px"], 2),
        }
    else:
        cur_qty = float(pos["qty"])
        cur_entry = float(pos["avg_entry_px"])
        new_qty = cur_qty + delta_qty
        if cur_qty * delta_qty < 0:
            closed_qty = min(abs(cur_qty), abs(delta_qty))
            sign = 1.0 if cur_qty > 0 else -1.0
            realized = sign * closed_qty * (fill_px - cur_entry)
            if abs(new_qty) < 1e-10:
                del state["positions"][coin]
            elif cur_qty * new_qty < 0:
                pos["qty"] = new_qty
                pos["avg_entry_px"] = fill_px
            else:
                pos["qty"] = new_qty
        else:
            new_entry = (abs(cur_qty) * cur_entry + abs(delta_qty) * fill_px) / abs(new_qty)
            pos["qty"] = new_qty
            pos["avg_entry_px"] = new_entry

    state["cash_usd"] = round(float(state["cash_usd"]) + realized - fee, 6)
    state["realized_pnl_usd"] = round(float(state["realized_pnl_usd"]) + realized, 6)
    state["cumulative_fees_usd"] = round(float(state["cumulative_fees_usd"]) + fee, 6)
    state["total_trades"] = int(state["total_trades"]) + 1
    state["total_volume_usd"] = round(float(state["total_volume_usd"]) + notional, 2)

    return {
        "timestamp_utc": now_iso,
        "rebalance_date_utc": rebalance_date_utc,
        "coin": coin,
        "side": order["side"],
        "qty": round(abs(delta_qty), 6),
        "fill_px": round(fill_px, 6),
        "mid_px": round(mid, 6),
        "spread_bps": round(spread_bps, 2),
        "slippage_bps": EXTRA_SLIPPAGE_BPS,
        "notional_usd": round(notional, 2),
        "fee_usd": round(fee, 4),
        "realized_pnl_usd": round(realized, 4),
        "reason": order["reason"],
    }


def apply_macro_throttle(sig: dict, macro4: dict) -> dict:
    """Bound Risk-Off overlay: keep 60/40 RS, scale gross by 0.75x when Risk-Off >= 60%."""
    out = dict(sig)
    out["macro_regime"] = macro4
    throttle = 1.0
    try:
        risk_off = float(
            macro4.get("risk_off_probability_raw")
            if macro4.get("risk_off_probability_raw") is not None
            else (macro4.get("risk_off_probability") or 0.0)
        )
        if macro4.get("ok") and risk_off >= 60.0:
            throttle = 0.75
    except Exception:
        throttle = 1.0
    out["macro_throttle"] = throttle
    if throttle != 1.0:
        out["target_weights"] = {coin: float(weight) * throttle for coin, weight in (sig.get("target_weights") or {}).items()}
        out["effective_scale"] = float(sig.get("effective_scale") or 0.0) * throttle
        out["target_gross_x"] = float(sig.get("target_gross_x") or 0.0) * throttle
        out["target_net_x"] = float(sig.get("target_net_x") or 0.0) * throttle
    return out


def print_macro_and_signals(sig: dict) -> None:
    m = sig["macro"]
    print("=" * 78)
    print("HYPERLIQUID 26-COIN RS LONG/SHORT — LIVE SIGNAL & CRYPTO MACRO READOUT")
    print(f"Completed UTC Bar: {sig['last_completed_date_utc']} | Regime: {sig['regime_label']}")
    print("=" * 78)
    print(
        f"Macro Health: BTC Close ${m['btc_close']:,.2f} (Live Mark ${m['btc_mark']:,.2f}) | "
        f"vs SMA20 ${m['btc_sma20']:,.2f} ({m['btc_vs_sma20_pct']:+.2f}%) | "
        f"vs SMA200 ${m['btc_sma200']:,.2f} ({m['btc_vs_sma200_pct']:+.2f}%)"
    )
    print(
        f"              Universe Breadth >SMA20: {m['breadth_sma20']} | >SMA50: {m['breadth_sma50']} | "
        f"BTC 20d Vol: {m['btc_vol20_ann_pct']:.1f}% | Strategy Base 20d Vol: {sig['port_vol20_ann']*100:.1f}%"
    )
    print(
        f"              Avg Live 1h Funding: {m['avg_funding_1h_bps']:+.3f} bps ({m['avg_funding_ann_pct']:+.1f}% ann) | "
        f"High: {m['highest_funding'][0]} ({m['highest_funding'][1]:+.1f}%) | "
        f"Low: {m['lowest_funding'][0]} ({m['lowest_funding'][1]:+.1f}%)"
    )
    print(
        f"Sizing:       VT={sig['vt_target']*100:.0f}% | BaseLev={sig['base_lev']:.2f}x | "
        f"VT_Mult={sig['vt_mult']:.2f}x | Effective Scale={sig['effective_scale']:.2f}x | "
        f"Target Gross={sig['target_gross_x']:.2f}x | Net={sig['target_net_x']:+.2f}x | "
        f"DD brake={sig.get('dd_brake_mode', 'n/a')} ({float(sig.get('dd_pct') or 0.0):+.2f}%)"
    )
    stopped = sig.get("stopped_coins") or []
    if stopped:
        print(f"Stops:        {', '.join(stopped)}")
    macro4 = sig.get("macro_regime") or {}
    if macro4:
        print(
            f"Macro Quad:   {macro4.get('dominant_label', 'N/A')} | "
            f"Risk-Off={float(macro4.get('risk_off_probability') or 0.0):.1f}% | "
            f"Throttle={float(sig.get('macro_throttle') or 1.0):.2f}x"
        )
    print("-" * 78)
    ranked_coins = [c for c, _ in sig["ranked_scores"]]
    skipped = sig.get("skipped_coins") or []
    print(
        f"Universe 14d Risk-Adjusted RS Ranking "
        f"({len(ranked_coins)}/{len(sig.get('universe') or UNIVERSE)} scored; "
        f"Top 3 = Long, Bottom 3 = Short when RISK-ON):"
    )
    if skipped:
        skip_str = ", ".join(f"{c} ({reason})" for c, reason in skipped)
        print(f"  SKIPPED:         {skip_str}")
    print(f"  SCORED:          {', '.join(ranked_coins)}")
    top_str = ", ".join(f"{c}({s:+.2f})" for c, s in sig["ranked_scores"][:3])
    bot_str = ", ".join(f"{c}({s:+.2f})" for c, s in sig["ranked_scores"][-3:])
    mid_str = ", ".join(f"{c}({s:+.2f})" for c, s in sig["ranked_scores"][3:-3])
    print(f"  TOP-3 (Longs):   {top_str}")
    print(f"  MIDDLE (Flat):   {mid_str}")
    print(f"  BOT-3 (Shorts):  {bot_str}")
    if sig["target_weights"]:
        w_line = ", ".join(f"{c}: {w*100:+.1f}%" for c, w in sig["target_weights"].items())
        print(f"  TARGET WEIGHTS:  {w_line}")
    elif sig.get("dd_brake_mode") == "cash":
        print("  TARGET WEIGHTS:  100% CASH (DD BRAKE)")
    else:
        print("  TARGET WEIGHTS:  100% CASH (Regime RISK-OFF)")


def print_report(state: dict) -> None:
    start_cap = float(state["starting_capital_usd"])
    eq = float(state["equity_usd"])
    ret_pct = (eq / start_cap - 1.0) * 100.0 if start_cap > 0 else 0.0
    dd_now = ((eq / float(state["peak_equity_usd"])) - 1.0) * 100.0 if state["peak_equity_usd"] > 0 else 0.0
    eq_35 = eq * ALLOCATION_SCALE
    start_35 = start_cap * ALLOCATION_SCALE

    created = datetime.strptime(state["created_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    days_live = max(0.0, (datetime.now(timezone.utc) - created).total_seconds() / 86400.0)

    gross_ntl = sum(abs(float(p["notional_usd"])) for p in state["positions"].values())
    net_ntl = sum(float(p["notional_usd"]) for p in state["positions"].values())
    gross_x = gross_ntl / eq if eq > 0 else 0.0
    net_x = net_ntl / eq if eq > 0 else 0.0

    print("\n" + "=" * 78)
    print("HYPERLIQUID RS LONG/SHORT — PAPER SCORECARD (GO / NO-GO TRACKER)")
    print("=" * 78)
    print(f"Mode:             {state['mode']} | Strategy: {state['strategy']}")
    print(f"Config:           VT{int(state['config']['vt']*100)} / {state['config']['lev']:.2f}x | Cadence: {state['config']['cadence']} | Last Regime: {state.get('last_regime')}")
    print(f"Started (UTC):    {state['created_at_utc']} | Days Live: {days_live:.1f}d | Last Rebal Bar: {state.get('last_rebalance_date_utc')}")
    print("-" * 78)
    print(f"Paper Equity:     ${eq:,.2f}  (Start: ${start_cap:,.2f} | Return: {ret_pct:+.2f}%)")
    print(f"35% Slice Equiv:  ${eq_35:,.2f}  (Start: ${start_35:,.2f} | Return: {ret_pct:+.2f}%)")
    print(f"Cash Balance:     ${float(state['cash_usd']):,.2f} | Unrealized PnL: ${float(state['unrealized_pnl_usd']):+,.2f} | Realized PnL: ${float(state['realized_pnl_usd']):+,.2f}")
    print(f"Current DD:       {dd_now:+.2f}% | Max DD: {float(state['max_drawdown_pct']):+.2f}% | Peak Equity: ${float(state['peak_equity_usd']):,.2f}")
    print(f"Funding Net:      ${float(state['cumulative_funding_usd']):+,.4f} | Fees Paid: ${float(state['cumulative_fees_usd']):,.4f}")
    print(f"Exposure:         Gross {gross_x:.2f}x (${gross_ntl:,.2f}) | Net {net_x:+.2f}x (${net_ntl:+,.2f}) | Trades: {state['total_trades']} (Vol ${float(state['total_volume_usd']):,.2f})")
    print("-" * 78)
    if state["positions"]:
        print(f"{'Coin':<6} | {'Side':<5} | {'Qty':>12} | {'Entry Px':>11} | {'Mark Px':>11} | {'Notional':>10} | {'Unr PnL':>10}")
        for coin, p in sorted(state["positions"].items(), key=lambda kv: kv[1]["notional_usd"], reverse=True):
            side = "LONG" if float(p["qty"]) > 0 else "SHORT"
            print(
                f"{coin:<6} | {side:<5} | {float(p['qty']):12.5f} | {float(p['avg_entry_px']):11.4f} | "
                f"{float(p['mark_px']):11.4f} | ${float(p['notional_usd']):+9.2f} | ${float(p['unrealized_pnl_usd']):+9.2f}"
            )
    else:
        print("Open Positions:   NONE (100% Cash)")
    print("=" * 78)


def main() -> int:
    ap = argparse.ArgumentParser(description="Hyperliquid 26-coin RS Long/Short Paper & Testnet Bot")
    ap.add_argument("--mode", choices=["dry-run", "execute", "report"], required=True)
    ap.add_argument("--state-dir", default=DEFAULT_STATE_DIR)
    ap.add_argument("--capital", type=float, default=DEFAULT_START_CAPITAL)
    ap.add_argument("--vt", type=float, default=DEFAULT_VT)
    ap.add_argument("--lev", type=float, default=DEFAULT_LEV)
    ap.add_argument("--force", action="store_true", help="Bypass same-day rebalance idempotency guard")
    ap.add_argument("--testnet", action="store_true", help="Mirror orders to HL Testnet if HL_TESTNET_PRIVATE_KEY is set")
    ap.add_argument("--live-mark", action="store_true", help="In --mode report, refresh mark prices live from HL")
    args = ap.parse_args()

    testnet_key = os.environ.get("HL_TESTNET_PRIVATE_KEY", "").strip()
    use_testnet = bool(args.testnet and testnet_key)
    if args.testnet and not testnet_key:
        print("[WARN] --testnet passed but HL_TESTNET_PRIVATE_KEY env var is not set. Running in Paper-Only mode.")

    state, existed = load_portfolio(args.state_dir, args.capital, args.vt, args.lev, use_testnet)

    if args.mode == "report":
        if not existed:
            print(f"No paper state found in {args.state_dir}. Run --mode execute first to initialize ledger.")
            return 1
        if args.live_mark:
            client = HyperliquidInfoClient()
            meta_ctxs = client.get_meta_and_ctxs(extra_coins=list(state.get("positions") or {}))
            mark_portfolio(state, meta_ctxs)
        print_report(state)
        return 0

    client = HyperliquidInfoClient()
    meta_ctxs = client.get_meta_and_ctxs(extra_coins=list(state.get("positions") or {}))
    sig_base = compute_signals_and_macro(
        client, meta_ctxs, vt=args.vt, lev=args.lev, current_positions=state.get("positions")
    )
    sig_base = apply_macro_throttle(sig_base, compute_macro_regime(include_history=False))
    eq_preview, _, _ = mark_portfolio(state, meta_ctxs)
    sig = apply_live_risk_overlays(sig_base, state, meta_ctxs)
    print_macro_and_signals(sig)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rebal_date = sig["last_completed_date_utc"]

    if args.mode == "dry-run":
        eq = eq_preview
        orders = build_proposed_orders(
            state, sig["target_weights"], meta_ctxs, eq, stopped_coins=sig.get("stopped_coins")
        )
        print("\n--- DRY-RUN PROPOSED ORDERS (State NOT modified) ---")
        if not orders:
            print("  No orders needed (portfolio matches target).")
        else:
            for o in orders:
                print(
                    f"  {o['side']:<4} {o['coin']:<5} | qty={abs(o['delta_qty']):.5f} "
                    f"(cur={o['cur_qty']:+.5f} -> tgt={o['tgt_qty']:+.5f}) | "
                    f"est=${o['est_notional_usd']:,.2f} | tgt_w={o['target_weight_pct']:+.1f}% | {o['reason']}"
                )
        return 0

    funding_delta, hours_accrued = accrue_real_funding(client, state, meta_ctxs)
    eq_before, gross_x, net_x = mark_portfolio(state, meta_ctxs)
    sig = apply_live_risk_overlays(sig_base, state, meta_ctxs)
    state["last_run_utc"] = now_iso
    state["last_regime"] = sig["regime_label"]
    state["last_macro_regime"] = snapshot_for_state(sig.get("macro_regime"))
    state["dd_brake"] = {
        "mode": sig.get("dd_brake_mode") or "normal",
        "dd_pct": round(float(sig.get("dd_pct") or 0.0), 4),
        "updated_at_utc": now_iso,
    }
    if sig.get("stopped_coins"):
        state["last_stopped_coins"] = list(sig.get("stopped_coins") or [])

    already_rebalanced = (state.get("last_rebalance_date_utc") == rebal_date) and not args.force
    executed_rows = []
    fees_delta = 0.0
    emergency_flatten = bool(sig.get("stopped_coins")) or (
        sig.get("dd_brake_mode") == "cash" and bool(state.get("positions"))
    )

    if already_rebalanced and not emergency_flatten:
        print(f"\n[IDEMPOTENT SKIP] Already rebalanced for completed UTC bar {rebal_date} (use --force to override).")
        print(f"  Marked to live HL prices | Funding accrued: ${funding_delta:+.4f} ({hours_accrued}h) | Equity: ${eq_before:,.2f}")
        save_portfolio(args.state_dir, state)
        return 0

    orders = build_proposed_orders(
        state,
        sig["target_weights"],
        meta_ctxs,
        eq_before,
        stopped_coins=sig.get("stopped_coins"),
    )
    if already_rebalanced and emergency_flatten:
        orders = [o for o in orders if o["reason"] in {"STOP_LOSS", "FLATTEN_RISK_OFF", "CLOSE_ROTATION"} or abs(float(o["tgt_qty"])) < 1e-12]
    testnet_exec = TestnetExecutor(testnet_key) if use_testnet else None

    print(f"\n--- EXECUTING PAPER REBALANCE FOR UTC BAR {rebal_date} ---")
    if not orders:
        print("  No trades required (already aligned with target weights).")
    else:
        for o in orders:
            bid, ask, spread_bps = client.get_top_of_book(o["coin"])
            time.sleep(0.04)
            row = execute_paper_order(state, o, bid, ask, spread_bps, rebal_date, now_iso)
            executed_rows.append(row)
            fees_delta += float(row["fee_usd"])
            if testnet_exec is not None:
                try:
                    testnet_exec.market_order(o["coin"], o["side"] == "BUY", abs(float(o["delta_qty"])))
                except Exception as exc:
                    print(f"  [TESTNET WARN] {o['coin']} mirror order failed: {exc}")
            print(
                f"  FILLED {row['side']:<4} {row['coin']:<5} | qty={row['qty']:.5f} @ ${row['fill_px']:.4f} "
                f"(mid=${row['mid_px']:.4f}, spr={row['spread_bps']:.1f}bps) | "
                f"ntl=${row['notional_usd']:,.2f} | fee=${row['fee_usd']:.4f} | {row['reason']}"
            )

    eq_after, gross_x, net_x = mark_portfolio(state, meta_ctxs)
    state["last_rebalance_date_utc"] = rebal_date
    save_portfolio(args.state_dir, state)
    append_trades_csv(args.state_dir, executed_rows)

    start_cap = float(state["starting_capital_usd"])
    ret_pct = (eq_after / start_cap - 1.0) * 100.0 if start_cap > 0 else 0.0
    dd_pct = ((eq_after / float(state["peak_equity_usd"])) - 1.0) * 100.0 if state["peak_equity_usd"] > 0 else 0.0
    append_equity_csv(args.state_dir, {
        "timestamp_utc": now_iso,
        "rebalance_date_utc": rebal_date,
        "equity_usd": round(eq_after, 4),
        "equity_35pct_scale_usd": round(eq_after * ALLOCATION_SCALE, 4),
        "return_pct": round(ret_pct, 4),
        "drawdown_pct": round(dd_pct, 4),
        "cash_usd": round(float(state["cash_usd"]), 4),
        "gross_exposure_x": round(gross_x, 4),
        "net_exposure_x": round(net_x, 4),
        "regime": sig["regime_label"],
        "funding_delta_usd": round(funding_delta, 4),
        "fees_delta_usd": round(fees_delta, 4),
        "n_positions": len(state["positions"]),
    })

    print(
        f"\n[DONE] Equity: ${eq_after:,.2f} (35% scale: ${eq_after*ALLOCATION_SCALE:,.2f}) | "
        f"Funding delta: ${funding_delta:+.4f} ({hours_accrued}h) | Fees: ${fees_delta:.4f} | "
        f"Open Positions: {len(state['positions'])} | State saved to {args.state_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

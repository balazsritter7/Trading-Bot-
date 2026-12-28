"""V-Master Turbo Live Alpaca Paper Trading Bot — Zero Survivorship Bias, 100% Alpaca-Tradable.

Architecture (FB4_VM2x_VT22_RegT — Winner of 10-Year 2016-2026 Train/Val/OOS Turbo Study):
  - Sleeve 1 (50% base): G8_U12_4Tranche_CG
      Keller Bold Asset Allocation (BAA) 2x with 4 staggered weekly tranches + daily Intra-Month Crash Guard.
      Canaries: SPY, EFA, EEM, AGG (13612W momentum).
      Offensive (all 4 canaries > 0): top-2 of QLD, SSO, UGL, QQQ.
      Defensive (any canary <= 0):    top-2 of BIL, IEF, UUP, GLD.
      Daily Crash Guard: any held leveraged ETF (QLD, SSO, UGL) with Close < SMA(50) OR 20d Vol > 35%
                         immediately de-risks into top defensive (>0 13612W) or BIL.
  - Sleeve 2 (50% base): J3_Alpaca_Crypto
      6 Alpaca-tradable coins: BTC/USD, ETH/USD, SOL/USD, LINK/USD, XRP/USD, AVAX/USD.
      Entry: Close > prior 20-day high AND Close > SMA(200) (max 3 positions, capped at 30% of sleeve each).
      Exit:  3x ATR(14) Chandelier trailing stop (tracked in state.json).
  - Turbo Vol-Targeting Overlay (Causal 20-day realized vol -> 22% annualized target):
      Scales non-BIL sleeve exposure by mult = clip(0.22 / max(rvol_20d, 0.06), 0.50, MAX_GROSS_REG_T).
      Idle cash (< 100% non-BIL gross) automatically parked in BIL; never borrows margin to hold BIL.
  - Live 5-Pillar Quantitative Macro Regime Dashboard (Telemetry + Shadow F4 Z-Score):
      142,114-variant macro overlay study showed binary Train+Val #1 rule failed OOS Honest Gate,
      so the 5-pillar dashboard stays telemetry. A separate 4-quadrant overlay from
      macro/macro_regime.py can force defensive sizing when Risk-Off probability >= 60%.

Safety:
  - Hard-locked to https://paper-api.alpaca.markets (raises RuntimeError on any non-paper URL).
  - Hard Reg-T margin guard: never exceeds 1.50x gross exposure OR Alpaca buying_power.
  - Explicit Alpaca asset tradable check before proposing/submitting orders.
  - 3% daily loss circuit breaker (halts new risk entries if equity drops >= 3% today).
  - API keys read ONLY from ALPACA_API_KEY and ALPACA_SECRET_KEY env vars (never printed or written).

Modes:
  --mode status  : Show live Macro Dashboard, BAA canary readings, crash-guard, crypto Chandelier & target weights.
  --mode dry-run : Connect to Alpaca Paper, verify tradability & Reg-T guard, compute exact delta orders (NO orders).
  --mode execute : Submit delta rebalance orders on Alpaca Paper and record to paper_journal.csv.
  --mode report  : Print 6-Month Go/No-Go Validation Scorecard + Live Macro Regime Dashboard.
"""
import argparse
import csv
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from accounting.vmaster import client_order_id, risk_reducing_only
from macro.macro_regime import compute_macro_regime, snapshot_for_state

VM_DIR = Path(__file__).resolve().parent
STATE_PATH = VM_DIR / "state.json"
JOURNAL_PATH = VM_DIR / "paper_journal.csv"
ORDER_LEDGER_PATH = VM_DIR / "order_ledger.jsonl"
LOG_PATH = VM_DIR / "vmaster.log"

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
DATA_BASE_URL = "https://data.alpaca.markets"
STARTING_EQUITY_USD = 10_000.0

CANARIES = ["SPY", "EFA", "EEM", "AGG"]
OFF_BAA = ["QLD", "SSO", "UGL", "QQQ"]
DEF_BAA = ["BIL", "IEF", "UUP", "GLD"]
LEV_SET = {"QLD", "SSO", "UGL"}
ALL_ETFS = list(dict.fromkeys(CANARIES + OFF_BAA + DEF_BAA))
ALPACA_CRYPTO = ["BTC/USD", "ETH/USD", "SOL/USD", "LINK/USD", "XRP/USD", "AVAX/USD"]

# Turbo Parameters (FB4_VM2x_VT22_RegT with strict live 1.50x Reg-T guard)
SLEEVE_G8_WEIGHT = 0.50
SLEEVE_CRYPTO_WEIGHT = 0.50
TARGET_VOL = 0.22
VOL_FLOOR = 0.06
MIN_TURBO_MULT = 0.50
MAX_GROSS_REG_T = 1.50      # Hard live Reg-T gross exposure guard
MAX_CRYPTO_SLEEVE = 0.75    # Max crypto sleeve weight under 1.50x cap

DAILY_LOSS_LIMIT = 0.03
VOL_GUARD_CAP = 0.35
MIN_ORDER_DOLLARS = 50.0


def assert_paper_url(url: str) -> None:
    if not url.startswith("https://paper-api.alpaca.markets"):
        raise RuntimeError(f"SAFETY BLOCK: Refusing non-paper URL: {url}")


def get_headers() -> Dict[str, str]:
    k = os.environ.get("ALPACA_API_KEY", "").strip()
    s = os.environ.get("ALPACA_SECRET_KEY", "").strip()
    if not k or not s:
        raise RuntimeError("ALPACA_API_KEY and ALPACA_SECRET_KEY must be set in environment.")
    return {"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s, "Accept": "application/json"}


class AlpacaPaper:
    def __init__(self) -> None:
        assert_paper_url(PAPER_BASE_URL)
        self.headers = get_headers()
        self._asset_cache: Dict[str, dict] = {}

    def _req(self, method: str, path: str, **kwargs):
        url = f"{PAPER_BASE_URL}{path}"
        assert_paper_url(url)
        r = requests.request(method, url, headers=self.headers, timeout=20, **kwargs)
        if not r.ok:
            raise RuntimeError(f"Alpaca {method} {path} failed ({r.status_code}): {r.text[:300]}")
        return r.json() if r.text else {}

    def account(self) -> dict:
        return self._req("GET", "/v2/account")

    def positions(self) -> List[dict]:
        return self._req("GET", "/v2/positions")

    def open_orders(self) -> List[dict]:
        return self._req("GET", "/v2/orders", params={"status": "open", "limit": 100})

    def is_tradable(self, symbol: str) -> Tuple[bool, str]:
        """Explicit Alpaca asset tradable check (handles equities & crypto)."""
        if symbol not in self._asset_cache:
            api_sym = symbol.replace("/", "%2F")
            try:
                self._asset_cache[symbol] = self._req("GET", f"/v2/assets/{api_sym}")
            except Exception as e:
                return False, f"asset lookup error: {e}"
        a = self._asset_cache[symbol]
        ok = bool(a.get("tradable", False)) and (a.get("status") == "active")
        return ok, f"status={a.get('status')}, tradable={a.get('tradable')}"

    def submit_order(self, payload: dict) -> dict:
        return self._req("POST", "/v2/orders", json=payload)

    def get_order(self, order_id: str) -> dict:
        return self._req("GET", f"/v2/orders/{order_id}")


def fetch_daily_bars(symbols: List[str], days: int = 420) -> Dict[str, pd.DataFrame]:
    hdrs = get_headers()
    start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00Z")
    end = datetime.now(timezone.utc).strftime("%Y-%m-%dT23:59:59Z")
    out: Dict[str, pd.DataFrame] = {}

    for sym in symbols:
        if "/" in sym:
            url = f"{DATA_BASE_URL}/v1beta3/crypto/us/bars"
            r = requests.get(
                url, headers=hdrs,
                params={"symbols": sym, "timeframe": "1Day", "start": start, "end": end, "limit": 1000},
                timeout=20,
            )
            r.raise_for_status()
            bars = (r.json().get("bars") or {}).get(sym) or []
        else:
            url = f"{DATA_BASE_URL}/v2/stocks/{sym}/bars"
            bars = []
            for feed in ("iex", "sip"):
                r = requests.get(
                    url, headers=hdrs,
                    params={"timeframe": "1Day", "start": start, "end": end, "limit": 1000, "adjustment": "all", "feed": feed},
                    timeout=20,
                )
                if r.ok:
                    bars = r.json().get("bars") or []
                    if bars:
                        break
        if not bars:
            raise RuntimeError(f"No bars returned from Alpaca for {sym}")
        df = pd.DataFrame(bars)
        df["date"] = pd.to_datetime(df["t"]).dt.tz_convert("UTC").dt.strftime("%Y-%m-%d")
        df = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
        for col in ("open", "high", "low", "close", "volume"):
            df[col] = df[col].astype(float)
        out[sym] = df[["date", "open", "high", "low", "close", "volume"]].drop_duplicates("date").sort_values("date").reset_index(drop=True)
    return out


def fetch_macro_dashboard() -> dict:
    """Fetch live 5-Pillar Quantitative Macro Regime Dashboard via yfinance (telemetry + F4 shadow)."""
    try:
        import yfinance as yf
        tickers = [
            "^VIX", "^VIX3M", "^MOVE",
            "HYG", "IEF", "JNK", "TLT",
            "^TNX", "^IRX", "SHY",
            "UUP", "DX-Y.NYB", "EEM", "SPY",
            "TIP", "XLU", "CPER", "GLD",
        ]
        df = yf.download(tickers, period="1y", progress=False, auto_adjust=True)["Close"].ffill()
        if df.empty or len(df) < 60:
            return {"ok": False, "error": "Insufficient macro history"}

        def last(s: pd.Series) -> float:
            return float(s.dropna().iloc[-1])

        def sma(s: pd.Series, n: int) -> float:
            return float(s.dropna().rolling(n).mean().iloc[-1])

        def z126(s: pd.Series, sign: float = 1.0) -> float:
            x = s.dropna().ewm(span=5, adjust=False).mean()
            mu = float(x.rolling(126, min_periods=60).mean().iloc[-1])
            sd = float(x.rolling(126, min_periods=60).std().iloc[-1])
            if sd <= 1e-12 or np.isnan(sd):
                return 0.0
            return float(np.clip(sign * (float(x.iloc[-1]) - mu) / sd, -4.0, 4.0))

        vix = df["^VIX"]
        vix_r = df["^VIX"] / df["^VIX3M"].replace(0, np.nan)
        move = df["^MOVE"]
        tlt_vol = df["TLT"].pct_change().rolling(20).std() * np.sqrt(252)

        hyg_ief = df["HYG"] / df["IEF"]
        jnk_tlt = df["JNK"] / df["TLT"]
        curve = df["^TNX"] - df["^IRX"]
        ief_shy = df["IEF"] / df["SHY"]
        uup = df["UUP"]
        dxy = df["DX-Y.NYB"]
        eem_spy = df["EEM"] / df["SPY"]
        tip_ief = df["TIP"] / df["IEF"]
        xlu_spy = df["XLU"] / df["SPY"]
        cper_gld = df["CPER"] / df["GLD"]

        flags = {
            "VOL": (last(vix) > 22.0) or (last(vix_r) > 1.00),
            "CREDIT": last(hyg_ief) < sma(hyg_ief, 50),
            "RATES": (last(curve) < 0.0) or (last(ief_shy) < sma(ief_shy, 50)),
            "DOLLAR": last(uup) > sma(uup, 50),
            "CYCLE": (last(tip_ief) > sma(tip_ief, 50)) or (last(xlu_spy) > sma(xlu_spy, 50)),
        }
        stress_score = sum(1 for v in flags.values() if v)
        if stress_score <= 1:
            regime = "CALM (Risk-On Macro)"
        elif stress_score == 2:
            regime = "NEUTRAL"
        elif stress_score == 3:
            regime = "ELEVATED STRESS"
        else:
            regime = "HIGH MACRO STRESS"

        z_vix = z126(vix, +1.0)
        z_jnk = z126(jnk_tlt, -1.0)
        z_rates = z126(ief_shy, -1.0)
        z_uup = z126(uup, +1.0)
        z_xlu = z126(xlu_spy, +1.0)
        f4_z = float((z_vix + z_jnk + z_rates + z_uup + z_xlu) / 5.0)
        f4_shadow_fac = float(np.clip(1.15 - 0.60 * max(0.0, f4_z - 0.35), 0.30, 1.15))

        return {
            "ok": True,
            "as_of": str(df.index[-1].date()),
            "regime": regime,
            "stress_score": stress_score,
            "flags": flags,
            "readings": {
                "VIX": round(last(vix), 2),
                "VIX_VIX3M": round(last(vix_r), 3),
                "MOVE": round(last(move), 1),
                "TLT_Vol20": round(last(tlt_vol) * 100.0, 1),
                "HYG_IEF": round(last(hyg_ief), 4),
                "HYG_IEF_vs_SMA50": "BELOW" if last(hyg_ief) < sma(hyg_ief, 50) else "ABOVE",
                "Curve_10Y3M": round(last(curve), 2),
                "IEF_SHY_vs_SMA50": "BELOW" if last(ief_shy) < sma(ief_shy, 50) else "ABOVE",
                "UUP": round(last(uup), 2),
                "UUP_vs_SMA50": "ABOVE" if last(uup) > sma(uup, 50) else "BELOW",
                "DXY": round(last(dxy), 2),
                "EEM_SPY_vs_SMA50": "BELOW" if last(eem_spy) < sma(eem_spy, 50) else "ABOVE",
                "TIP_IEF_vs_SMA50": "ABOVE" if last(tip_ief) > sma(tip_ief, 50) else "BELOW",
                "XLU_SPY_vs_SMA50": "ABOVE" if last(xlu_spy) > sma(xlu_spy, 50) else "BELOW",
                "CPER_GLD_vs_SMA50": "BELOW" if last(cper_gld) < sma(cper_gld, 50) else "ABOVE",
            },
            "f4_shadow": {
                "z_comp": round(f4_z, 3),
                "z_components": {
                    "VIX": round(z_vix, 2),
                    "JNK/TLT": round(z_jnk, 2),
                    "IEF/SHY": round(z_rates, 2),
                    "UUP": round(z_uup, 2),
                    "XLU/SPY": round(z_xlu, 2),
                },
                "shadow_factor": round(f4_shadow_fac, 3),
            },
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def print_macro_dashboard(macro: dict) -> None:
    print("=== LIVE 5-PILLAR QUANTITATIVE MACRO DASHBOARD (TELEMETRY) ===")
    if not macro.get("ok"):
        print(f"  [Macro feed unavailable: {macro.get('error')}]")
        return
    r = macro["readings"]
    fl = macro["flags"]
    f4 = macro["f4_shadow"]
    print(f"  As-Of Date     : {macro['as_of']} | Regime: {macro['regime']} (Stress {macro['stress_score']}/5)")
    print(f"  [1] Vol/Term   : VIX={r['VIX']:.2f} | VIX/VIX3M={r['VIX_VIX3M']:.3f} | MOVE={r['MOVE']:.1f} | TLT20dVol={r['TLT_Vol20']:.1f}% | Flag={'STRESS' if fl['VOL'] else 'OK'}")
    print(f"  [2] Credit     : HYG/IEF={r['HYG_IEF']:.4f} ({r['HYG_IEF_vs_SMA50']} SMA50) | Flag={'STRESS' if fl['CREDIT'] else 'OK'}")
    print(f"  [3] Rates/Curv : 10Y-3M={r['Curve_10Y3M']:+.2f}% | IEF/SHY {r['IEF_SHY_vs_SMA50']} SMA50 | Flag={'STRESS' if fl['RATES'] else 'OK'}")
    print(f"  [4] Dollar/Liq : UUP=${r['UUP']:.2f} ({r['UUP_vs_SMA50']} SMA50) | DXY={r['DXY']:.2f} | EEM/SPY {r['EEM_SPY_vs_SMA50']} SMA50 | Flag={'STRESS' if fl['DOLLAR'] else 'OK'}")
    print(f"  [5] Infl/Cycle : TIP/IEF {r['TIP_IEF_vs_SMA50']} SMA50 | XLU/SPY {r['XLU_SPY_vs_SMA50']} SMA50 | CPER/GLD {r['CPER_GLD_vs_SMA50']} SMA50 | Flag={'STRESS' if fl['CYCLE'] else 'OK'}")
    zc = f4["z_components"]
    print(f"  [Shadow F4 Z]  : Composite Z={f4['z_comp']:+.3f} (VIX={zc['VIX']:+.2f}, JNK/TLT={zc['JNK/TLT']:+.2f}, IEF/SHY={zc['IEF/SHY']:+.2f}, UUP={zc['UUP']:+.2f}, XLU/SPY={zc['XLU/SPY']:+.2f}) -> Shadow Mult Factor={f4['shadow_factor']:.2f}x (ADVISORY ONLY — Pure Turbo Active)")


def calc_13612w(c: pd.Series) -> float:
    if len(c) < 253:
        return float("nan")
    r1 = c.iloc[-1] / c.iloc[-22] - 1.0
    r3 = c.iloc[-1] / c.iloc[-64] - 1.0
    r6 = c.iloc[-1] / c.iloc[-127] - 1.0
    r12 = c.iloc[-1] / c.iloc[-253] - 1.0
    return float((12 * r1 + 4 * r3 + 2 * r6 + r12) / 19.0)


def wilder_atr(df: pd.DataFrame, period: int = 14) -> float:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return float(tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean().iloc[-1])


def load_state() -> dict:
    if STATE_PATH.exists():
        state = json.loads(STATE_PATH.read_text())
        state.setdefault("starting_equity_usd", STARTING_EQUITY_USD)
        return state
    return {
        "tranches": [{"BIL": 1.0}, {"BIL": 1.0}, {"BIL": 1.0}, {"BIL": 1.0}],
        "last_rebal_week": -1,
        "crypto_positions": {},
        "starting_equity_usd": STARTING_EQUITY_USD,
        "equity_history": [],
        "errors": 0,
    }


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2))


def _finite_number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def build_broker_snapshot(acct: dict, positions: List[dict], now: Optional[datetime] = None) -> dict:
    """Build a desk-readable Alpaca paper snapshot from a live account reading."""
    now = now or datetime.now(timezone.utc)
    equity = _finite_number(acct.get("equity"))
    cash = _finite_number(acct.get("cash"))
    last_equity = _finite_number(acct.get("last_equity"))
    buying_power = _finite_number(acct.get("buying_power"))
    if buying_power is None:
        buying_power = _finite_number(acct.get("regt_buying_power"))
    if equity is None or cash is None or buying_power is None:
        raise RuntimeError("Alpaca paper account reading is incomplete; refusing to write a fallback snapshot.")
    rows = []
    for pos in positions:
        qty = _finite_number(pos.get("qty"))
        market_value = _finite_number(pos.get("market_value"))
        unrealized = _finite_number(pos.get("unrealized_pl"))
        symbol = str(pos.get("symbol") or "").strip()
        if not symbol or qty is None or market_value is None or unrealized is None:
            raise RuntimeError(f"Alpaca paper position reading is incomplete for {symbol or 'unknown'}.")
        side_raw = str(pos.get("side") or ("short" if qty < 0 else "long")).lower()
        rows.append(
            {
                "symbol": symbol,
                "qty": abs(qty),
                "market_value_usd": market_value,
                "unrealized_pnl_usd": unrealized,
                "side": "Short" if side_raw == "short" or qty < 0 else "Long",
            }
        )
    return {
        "source": "alpaca_paper",
        "status": str(acct.get("status") or "ACTIVE"),
        "reconciled_at_utc": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "equity_usd": equity,
        "last_equity_usd": last_equity if last_equity is not None else equity,
        "cash_usd": cash,
        "buying_power_usd": buying_power,
        "positions": rows,
    }


def append_live_equity(state: dict, equity: Optional[float], now: Optional[datetime] = None) -> None:
    """Record a live Alpaca equity. Never invent a 10000 fallback when the broker is unreachable."""
    live = _finite_number(equity)
    if live is None:
        return
    now = now or datetime.now(timezone.utc)
    date = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    history = state.setdefault("equity_history", [])
    if history and str(history[-1].get("date") or "") == date:
        history[-1]["equity"] = live
        return
    history.append({"date": date, "equity": live})


def persist_live_broker_snapshot(
    state: dict,
    acct: dict,
    positions: List[dict],
    now: Optional[datetime] = None,
) -> dict:
    """Write the live paper snapshot and equity. Call only after a successful Alpaca read."""
    snapshot = build_broker_snapshot(acct, positions, now=now)
    state["broker_snapshot"] = snapshot
    append_live_equity(state, snapshot["equity_usd"], now=now)
    return snapshot


def persist_macro_snapshot(macro4: dict, overlay: dict) -> None:
    """Write path only. View modes must not call this."""
    state = load_state()
    state["macro_regime"] = snapshot_for_state(macro4)
    state["macro_overlay"] = overlay
    save_state(state)


def apply_macro_overlay(
    final_w: Dict[str, float],
    info: dict,
    macro4: dict,
) -> Tuple[Dict[str, float], dict, dict]:
    """Paper-only macro overlay. Never raises; a failed feed leaves weights unchanged."""
    weights = dict(final_w)
    overlay = {
        "applied": False,
        "risk_off_probability": macro4.get("risk_off_probability"),
        "dominant": macro4.get("dominant"),
        "dominant_label": macro4.get("dominant_label"),
        "reason": "A makró overlay nem módosította a V-Master célokat.",
        "gross_cap": None,
        "forced_defensive": False,
        "commodity_tilt": False,
    }
    if not macro4.get("ok"):
        overlay["reason"] = "A 4 negyedes makróadat most nem elérhető, a tiszta V-Master súlyok maradnak."
        return weights, info, overlay

    risk_off = float(
        macro4.get("risk_off_probability_raw")
        if macro4.get("risk_off_probability_raw") is not None
        else (macro4.get("risk_off_probability") or 0.0)
    )
    dominant = str(macro4.get("dominant") or "")

    if dominant == "risk_on_inflation" and info.get("baa_mode") == "OFFENSIVE":
        ugl_score = float((info.get("off_scores") or {}).get("UGL", float("nan")))
        held_off = [sym for sym in OFF_BAA if weights.get(sym, 0.0) > 1e-9]
        if np.isfinite(ugl_score) and ugl_score > 0 and "UGL" not in held_off and held_off:
            weakest = min(held_off, key=lambda sym: float((info.get("off_scores") or {}).get(sym, -1e9)))
            weakest_score = float((info.get("off_scores") or {}).get(weakest, float("nan")))
            if np.isfinite(weakest_score) and ugl_score >= weakest_score - 0.02:
                moved = weights.pop(weakest, 0.0)
                weights["UGL"] = weights.get("UGL", 0.0) + moved
                overlay["commodity_tilt"] = True
                overlay["applied"] = True
                overlay["reason"] = (
                    f"Risk-On Inflation: teljes trend sleeve, nyersanyag-tudatos csere {weakest} -> UGL."
                )

    if risk_off >= 60.0:
        def_scores = info.get("def_scores") or {}
        best_def = max(DEF_BAA, key=lambda sym: float(def_scores.get(sym, -1e9)))
        guard_target = best_def if float(def_scores.get(best_def, -1.0)) > 0 else "BIL"
        for sym in list(weights):
            if sym in {"QLD", "SSO", "UGL", "QQQ"}:
                weights[guard_target] = weights.get(guard_target, 0.0) + weights.pop(sym)
        for sym in ALPACA_CRYPTO:
            if weights.get(sym, 0.0) > 0:
                weights[sym] *= 0.50
        # Constrain active assets first, then set BIL once to the remainder.
        # Do not add previously parked BIL weight again. Cash is not BIL.
        non_bil = sum(value for sym, value in weights.items() if sym != "BIL")
        if non_bil > 1.0:
            scale = 1.0 / non_bil
            for sym in list(weights):
                if sym != "BIL":
                    weights[sym] *= scale
            non_bil = 1.0
        remainder = max(0.0, 1.0 - non_bil)
        if remainder > 1e-15:
            weights["BIL"] = remainder
        else:
            weights.pop("BIL", None)
        overlay.update(
            {
                "applied": True,
                "forced_defensive": True,
                "gross_cap": 1.0,
                "reason": (
                    f"Risk-Off összesen {risk_off:.1f}% (>= 60%): defenzív kényszer, "
                    f"kripto sleeve felezve, nem-BIL kitettség sapka 1,00x, parkoló {guard_target}."
                ),
            }
        )
        info["baa_mode"] = "DEFENSIVE"
        info["macro_forced_defensive"] = True

    info["non_bil_gross"] = sum(value for sym, value in weights.items() if sym != "BIL")
    info["total_gross"] = sum(weights.values())
    info["macro_overlay"] = overlay
    return weights, info, overlay


def append_log(msg: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with open(LOG_PATH, "a") as f:
        f.write(f"[{ts}] {msg}\n")


def estimate_base_realized_vol(bars: Dict[str, pd.DataFrame], base_w: Dict[str, float]) -> float:
    """Estimate causal 20-day annualized realized volatility of the 50/50 base V-Master portfolio."""
    rets = []
    for sym, wt in base_w.items():
        if wt <= 1e-6 or sym not in bars:
            continue
        s = bars[sym].set_index("date")["close"].pct_change().dropna().tail(25)
        rets.append(s.rename(sym))
    if not rets:
        return VOL_FLOOR
    rdf = pd.concat(rets, axis=1).dropna().tail(20)
    if len(rdf) < 10:
        return VOL_FLOOR
    w_vec = np.array([base_w[c] for c in rdf.columns], dtype=float)
    port_r = rdf.values @ w_vec
    rvol = float(np.std(port_r, ddof=1) * np.sqrt(252.0))
    return max(rvol, VOL_FLOOR)


def compute_vmaster_targets(bars: Dict[str, pd.DataFrame], state: dict, update_tranche: bool = False) -> Tuple[Dict[str, float], dict]:
    """Compute exact target portfolio weights for V-Master Turbo (FB4_VM2x_VT22_RegT, live cap <= 1.50x)."""
    # --- SLEEVE 1: G8_U12_4Tranche_CG (50% base) ---
    canary_scores = {s: calc_13612w(bars[s]["close"]) for s in CANARIES}
    all_canaries_pos = all((not np.isnan(v)) and v > 0 for v in canary_scores.values())
    off_scores = {s: calc_13612w(bars[s]["close"]) for s in OFF_BAA}
    def_scores = {s: calc_13612w(bars[s]["close"]) for s in DEF_BAA}

    if all_canaries_pos:
        top2 = sorted(off_scores.items(), key=lambda x: x[1], reverse=True)[:2]
        active_tranche_target = {s: 0.5 for s, _ in top2}
    else:
        top2 = sorted(def_scores.items(), key=lambda x: x[1], reverse=True)[:2]
        active_tranche_target = {s: 0.5 for s, _ in top2}

    tranches = [dict(t) for t in state.get("tranches", [{"BIL": 1.0}] * 4)]
    iso_week = datetime.now(timezone.utc).isocalendar()[1]
    tranche_idx = iso_week % 4
    if update_tranche or state.get("last_rebal_week", -1) == -1:
        if state.get("last_rebal_week", -1) == -1:
            tranches = [dict(active_tranche_target) for _ in range(4)]
        elif state.get("last_rebal_week") != iso_week:
            tranches[tranche_idx] = dict(active_tranche_target)

    # Daily Intra-Month Crash Guard on held leveraged ETFs (QLD, SSO, UGL)
    crash_guard_hits = []
    best_def = max(DEF_BAA, key=lambda x: def_scores[x])
    guard_target = best_def if def_scores[best_def] > 0 else "BIL"
    for ti in range(4):
        new_t: Dict[str, float] = {}
        for s, wt in tranches[ti].items():
            if s in LEV_SET:
                c = bars[s]["close"]
                sma50 = float(c.rolling(50).mean().iloc[-1])
                vol20 = float(c.pct_change().rolling(20).std().iloc[-1] * np.sqrt(252))
                if float(c.iloc[-1]) < sma50 or vol20 > VOL_GUARD_CAP:
                    crash_guard_hits.append(f"{s} (cl={c.iloc[-1]:.2f}<sma50={sma50:.2f} or vol={vol20*100:.1f}%) -> {guard_target}")
                    new_t[guard_target] = new_t.get(guard_target, 0.0) + wt
                else:
                    new_t[s] = new_t.get(s, 0.0) + wt
            else:
                new_t[s] = new_t.get(s, 0.0) + wt
        tranches[ti] = new_t

    g8_weights: Dict[str, float] = {}
    for t in tranches:
        for s, wt in t.items():
            g8_weights[s] = g8_weights.get(s, 0.0) + (wt / 4.0)

    # --- SLEEVE 2: J3_Alpaca_Crypto (50% base, idle cash -> BIL) ---
    crypto_pos = dict(state.get("crypto_positions", {}))
    crypto_signals = []
    for sym in list(crypto_pos.keys()):
        df = bars[sym]
        cl = float(df["close"].iloc[-1])
        atr = wilder_atr(df, 14)
        if cl <= crypto_pos[sym]["stop"]:
            crypto_signals.append(f"EXIT {sym} (close {cl:.2f} <= Chandelier stop {crypto_pos[sym]['stop']:.2f})")
            del crypto_pos[sym]
        else:
            hi = max(crypto_pos[sym]["high_cl"], cl)
            new_stop = max(crypto_pos[sym]["stop"], hi - 3.0 * atr)
            crypto_pos[sym]["high_cl"] = hi
            crypto_pos[sym]["stop"] = round(new_stop, 4)

    for sym in ALPACA_CRYPTO:
        if sym in crypto_pos or len(crypto_pos) >= 3:
            continue
        df = bars[sym]
        if len(df) < 205:
            continue
        cl = float(df["close"].iloc[-1])
        sma200 = float(df["close"].rolling(200).mean().iloc[-1])
        hi20 = float(df["close"].shift(1).rolling(20).max().iloc[-1])
        atr = wilder_atr(df, 14)
        if cl > hi20 and cl > sma200 and atr > 0:
            stop = round(cl - 3.0 * atr, 4)
            crypto_pos[sym] = {"weight_in_sleeve": 0.30, "high_cl": cl, "stop": stop}
            crypto_signals.append(f"BUY {sym} (close {cl:.2f} > 20d hi {hi20:.2f} & > SMA200 {sma200:.2f}, stop={stop:.2f})")

    # --- Base 50/50 Portfolio (for causal 20d realized vol calculation) ---
    base_w: Dict[str, float] = {}
    for s, wt in g8_weights.items():
        base_w[s] = base_w.get(s, 0.0) + SLEEVE_G8_WEIGHT * wt
    cry_used_base = 0.0
    for sym, meta in crypto_pos.items():
        wp = SLEEVE_CRYPTO_WEIGHT * meta["weight_in_sleeve"]
        base_w[sym] = base_w.get(sym, 0.0) + wp
        cry_used_base += wp
    base_w["BIL"] = base_w.get("BIL", 0.0) + max(0.0, SLEEVE_CRYPTO_WEIGHT - cry_used_base)

    # --- TURBO VOL-TARGETING (Target 22%, Hard Live Reg-T Cap <= 1.50x) ---
    rvol_20d = estimate_base_realized_vol(bars, base_w)
    turbo_mult = float(np.clip(TARGET_VOL / rvol_20d, MIN_TURBO_MULT, MAX_GROSS_REG_T))
    w_cry_sleeve = min(0.50 * turbo_mult, MAX_CRYPTO_SLEEVE)
    w_etf_sleeve = min(turbo_mult - w_cry_sleeve, MAX_GROSS_REG_T)

    # Scale ONLY non-BIL active exposures; idle cash (<100%) parked in BIL (never borrow margin to hold BIL!)
    final_w: Dict[str, float] = {}
    for s, wt in g8_weights.items():
        if s != "BIL" and wt > 0:
            final_w[s] = final_w.get(s, 0.0) + w_etf_sleeve * wt
    for sym, meta in crypto_pos.items():
        final_w[sym] = final_w.get(sym, 0.0) + w_cry_sleeve * meta["weight_in_sleeve"]

    non_bil_gross = sum(final_w.values())
    if non_bil_gross > MAX_GROSS_REG_T:
        scale_down = MAX_GROSS_REG_T / non_bil_gross
        final_w = {k: v * scale_down for k, v in final_w.items()}
        non_bil_gross = sum(final_w.values())

    if non_bil_gross < 1.0:
        final_w["BIL"] = 1.0 - non_bil_gross

    total_gross = sum(final_w.values())

    info = {
        "strategy": "V-Master Turbo (FB4_VM2x_VT22_RegT, Live Cap 1.50x)",
        "canary_scores": canary_scores,
        "baa_mode": "OFFENSIVE" if all_canaries_pos else "DEFENSIVE",
        "off_scores": off_scores,
        "def_scores": def_scores,
        "crash_guard_hits": crash_guard_hits,
        "crypto_signals": crypto_signals,
        "tranches": tranches,
        "crypto_positions": crypto_pos,
        "iso_week": iso_week,
        "rvol_20d": rvol_20d,
        "turbo_mult": turbo_mult,
        "w_etf_sleeve": w_etf_sleeve,
        "w_cry_sleeve": w_cry_sleeve,
        "non_bil_gross": non_bil_gross,
        "total_gross": total_gross,
    }
    return final_w, info


def print_status(final_w: Dict[str, float], info: dict, macro: Optional[dict] = None) -> None:
    if macro is not None:
        print_macro_dashboard(macro)
        print()
    print(f"=== V-MASTER TURBO LIVE SIGNAL STATUS ({info['strategy']}) ===")
    print(f"BAA Canary State : {info['baa_mode']}")
    print("  Canaries (13612W): " + " | ".join(f"{k}={v*100:+.2f}%" for k, v in info["canary_scores"].items()))
    print("  Offensive 13612W : " + " | ".join(f"{k}={v*100:+.2f}%" for k, v in info["off_scores"].items()))
    print("  Defensive 13612W : " + " | ".join(f"{k}={v*100:+.2f}%" for k, v in info["def_scores"].items()))
    print(f"  Turbo Vol-Target : Base 20d Vol={info['rvol_20d']*100:.1f}% -> Target={TARGET_VOL*100:.0f}% -> Mult={info['turbo_mult']:.2f}x (ETF={info['w_etf_sleeve']:.2f}x, Cry={info['w_cry_sleeve']:.2f}x, Non-BIL Gross={info['non_bil_gross']*100:.1f}%, Cap={MAX_GROSS_REG_T:.2f}x)")
    overlay = info.get("macro_overlay") or {}
    if overlay:
        print(f"  Macro Overlay    : {overlay.get('reason')}")
    print(f"  Crash Guard Hits : {len(info['crash_guard_hits'])}")
    for h in info["crash_guard_hits"]:
        print(f"    -> {h}")
    print(f"  Crypto Chandelier: {len(info['crypto_positions'])} active / {len(info['crypto_signals'])} new signals")
    for cs in info["crypto_signals"]:
        print(f"    -> {cs}")
    print("\nTarget Portfolio Allocation:")
    for sym, wt in sorted(final_w.items(), key=lambda x: x[1], reverse=True):
        print(f"  {sym:10s}: {wt*100:5.1f}%")
    print(f"  {'TOTAL GROSS':10s}: {info['total_gross']*100:5.1f}% (Margin Borrowed: {max(0.0, info['total_gross']-1.0)*100:4.1f}%)")


def norm_sym(s: str) -> str:
    for c in ALPACA_CRYPTO:
        if s == c.replace("/", ""):
            return c
    return s


def run_rebalance(execute: bool = False) -> None:
    mode_lbl = "EXECUTE" if execute else "DRY-RUN"
    client = AlpacaPaper()
    state = load_state()

    acct = client.account()
    equity = float(acct["equity"])
    last_eq = float(acct.get("last_equity", equity))
    cash = float(acct["cash"])
    buying_power = float(acct.get("regt_buying_power", acct.get("buying_power", equity)))
    day_pnl_pct = ((equity - last_eq) / last_eq * 100.0) if last_eq > 0 else 0.0
    halted = day_pnl_pct <= -(DAILY_LOSS_LIMIT * 100.0)

    pos_raw = client.positions()
    cur_vals = {norm_sym(p["symbol"]): float(p["market_value"]) for p in pos_raw}
    open_orders = client.open_orders()
    if execute:
        # Live paper execution only. Dry-run stays read-only, and a failed Alpaca
        # read never reaches this point, so equity_history cannot get a 10000 fallback.
        persist_live_broker_snapshot(state, acct, pos_raw)
        save_state(state)

    bars = fetch_daily_bars(ALL_ETFS + ALPACA_CRYPTO)
    macro = fetch_macro_dashboard()
    macro4 = compute_macro_regime(include_history=False)
    target_w, info = compute_vmaster_targets(bars, state, update_tranche=execute)
    target_w, info, overlay = apply_macro_overlay(target_w, info, macro4)

    # Hard Reg-T Buying Power Safety Guard
    max_allowed_notional = min(equity * MAX_GROSS_REG_T, buying_power * 0.98 + sum(cur_vals.values()))
    tgt_total_notional = sum(target_w.values()) * equity * 0.995
    if tgt_total_notional > max_allowed_notional and tgt_total_notional > 0:
        bp_scale = max_allowed_notional / tgt_total_notional
        target_w = {k: v * bp_scale for k, v in target_w.items()}
        info["total_gross"] = sum(target_w.values())

    print(f"=== V-MASTER TURBO ALPACA PAPER BOT ({mode_lbl}) ===")
    print(f"Account Status : {acct.get('status')} (Paper URL locked: {PAPER_BASE_URL})")
    print(f"Equity / Cash  : ${equity:,.2f} / ${cash:,.2f} | Reg-T BP: ${buying_power:,.2f} | Day P&L: {day_pnl_pct:+.2f}%")
    print(f"Reg-T Guard    : Hard Cap <= {MAX_GROSS_REG_T:.2f}x Gross | Target Gross: {info['total_gross']:.2f}x")
    print(f"Circuit Breaker: {'TRIGGERED (halting buys)' if halted else 'OK (< 3% daily loss)'}")
    print(f"Open Positions : {len(cur_vals)} | Open Orders: {len(open_orders)}\n")
    print_status(target_w, info, macro=macro)

    # Compute exact delta orders with explicit Alpaca tradable verification
    all_syms = sorted(set(cur_vals.keys()) | set(target_w.keys()))
    deltas = []
    tradable_notes = []
    for sym in all_syms:
        cur_v = cur_vals.get(sym, 0.0)
        tgt_v = target_w.get(sym, 0.0) * equity * 0.995
        diff = tgt_v - cur_v
        if abs(diff) < MIN_ORDER_DOLLARS:
            continue
        if diff > 0 and halted and sym != "BIL":
            continue
        current_gross = (sum(abs(v) for v in cur_vals.values()) / equity) if equity else 0.0
        proposed_gross = current_gross + (diff / equity if equity else 0.0)
        if overlay.get("forced_defensive") and not risk_reducing_only(current_gross, proposed_gross):
            continue
        ok_tr, tr_msg = client.is_tradable(sym)
        if not ok_tr:
            tradable_notes.append(f"SKIP {sym}: not tradable ({tr_msg})")
            continue
        px = float(bars[sym]["close"].iloc[-1])
        is_cry = "/" in sym
        qty = round(abs(diff) / px, 4) if is_cry else float(math.floor(abs(diff) / px))
        if qty <= 0:
            continue
        deltas.append({"symbol": sym, "side": "buy" if diff > 0 else "sell", "qty": qty, "est_px": px, "notional": qty * px})

    if tradable_notes:
        print("\nTradability Guard Notices:")
        for tn in tradable_notes:
            print(f"  -> {tn}")

    # Sells first so cash frees up before buys
    deltas.sort(key=lambda x: (0 if x["side"] == "sell" else 1, -x["notional"]))
    print(f"\nProposed Rebalance Orders ({len(deltas)}):")
    for o in deltas:
        print(f"  {o['side'].upper():4s} {o['symbol']:10s} | qty={o['qty']:8g} | est=${o['est_px']:8.2f} | notional=${o['notional']:9,.2f} | [tradable=OK]")

    if execute:
        ts_now = datetime.now(timezone.utc).isoformat()
        for o in deltas:
            rebal_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            cid = client_order_id("vmaster-turbo", rebal_date, o["symbol"], o["side"], float(o["qty"]))
            existing_open = [
                od for od in open_orders
                if str(od.get("client_order_id") or "") == cid or (
                    str(od.get("symbol") or "").replace("/", "") == o["symbol"].replace("/", "")
                    and str(od.get("side") or "") == o["side"]
                )
            ]
            if existing_open:
                print(f"  SKIP {o['side'].upper()} {o['symbol']}: matching open order already exists")
                continue
            payload = {
                "symbol": o["symbol"],
                "qty": str(o["qty"]),
                "side": o["side"],
                "type": "market",
                "time_in_force": "gtc" if "/" in o["symbol"] else "day",
                "client_order_id": cid,
            }
            resp = client.submit_order(payload)
            oid = resp.get("id", "unknown")
            status = str(resp.get("status") or "submitted")
            filled_qty = float(resp.get("filled_qty") or 0.0)
            filled_avg = resp.get("filled_avg_price")
            print(f"  SUBMITTED {o['side'].upper()} {o['symbol']} qty={o['qty']} -> order_id={oid} status={status}")
            exists = JOURNAL_PATH.exists()
            with open(JOURNAL_PATH, "a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["timestamp", "baa_mode", "side", "symbol", "qty", "est_px", "notional", "order_id"])
                if not exists:
                    w.writeheader()
                w.writerow({"timestamp": ts_now, "baa_mode": info["baa_mode"], **o, "order_id": oid})
            with open(ORDER_LEDGER_PATH, "a", encoding="utf-8") as ledger:
                ledger.write(json.dumps({
                    "timestamp": ts_now,
                    "client_order_id": cid,
                    "order_id": oid,
                    "symbol": o["symbol"],
                    "side": o["side"],
                    "qty": o["qty"],
                    "status": status,
                    "filled_qty": filled_qty,
                    "filled_avg_price": None if filled_avg in (None, "") else float(filled_avg),
                    "estimated_px": o["est_px"],
                    "paper_only": True,
                }) + "\n")
        state["tranches"] = info["tranches"]
        state["last_rebal_week"] = info["iso_week"]
        state["crypto_positions"] = info["crypto_positions"]
        append_live_equity(state, equity)
        state["macro_regime"] = snapshot_for_state(macro4)
        state["macro_overlay"] = overlay
        save_state(state)
    else:
        print("Dry-run: state.json not modified.")

    m_tag = f"Macro={macro.get('stress_score', '?')}/5" if macro.get("ok") else "Macro=N/A"
    q_tag = macro4.get("dominant_label", "N/A") if macro4.get("ok") else "Quad=N/A"
    append_log(
        f"Mode={mode_lbl} | TurboMult={info['turbo_mult']:.2f}x | BAA={info['baa_mode']} | {m_tag} | "
        f"{q_tag} | RiskOff={macro4.get('risk_off_probability', '?')} | Overlay={overlay.get('applied')} | "
        f"Equity=${equity:,.2f} | ProposedOrders={len(deltas)}"
    )
    print(f"\nLogged run to {LOG_PATH}")


def run_report() -> None:
    client = AlpacaPaper()
    acct = client.account()
    pos = client.positions()
    state = load_state()
    macro = fetch_macro_dashboard()

    print("=== V-MASTER TURBO 6-MONTH PAPER VALIDATION SCORECARD ===")
    print(f"Strategy     : V-Master Turbo (FB4_VM2x_VT22_RegT, Live Cap <= {MAX_GROSS_REG_T:.2f}x)")
    print(f"Paper Equity : ${float(acct['equity']):,.2f} | Cash: ${float(acct['cash']):,.2f} | Reg-T BP: ${float(acct.get('regt_buying_power', acct['buying_power'])):,.2f} (Status: {acct.get('status')})")
    print(f"Open Positions ({len(pos)}):")
    for p in pos:
        print(f"  {p['symbol']:8s}: qty={p['qty']} | mkt_val=${float(p['market_value']):,.2f} | unreal_pl=${float(p['unrealized_pl']):+,.2f} ({float(p['unrealized_plpc'])*100:+.2f}%)")
    print(f"Errors       : {state.get('errors', 0)}")
    n_ord = len(pd.read_csv(JOURNAL_PATH)) if JOURNAL_PATH.exists() else 0
    print(f"Logged Orders: {n_ord} | Go/No-Go: {'PENDING (Day 0)' if n_ord == 0 else 'IN PROGRESS'}")
    print()
    print_macro_dashboard(macro)
    macro4 = compute_macro_regime(include_history=False)
    print_quadrant_dashboard(macro4)
    print("Report: state.json not modified.")


def print_quadrant_dashboard(macro4: dict) -> None:
    print("=== 4-QUADRANT MACRO REGIME ===")
    if not macro4.get("ok"):
        print(f"  [Quadrant feed unavailable: {macro4.get('error')}]")
        return
    probs = macro4.get("probabilities") or {}
    print(
        f"  As-Of {macro4.get('as_of')} | Dominant: {macro4.get('dominant_label')} | "
        f"Growth z={macro4.get('growth_z')} | Inflation z={macro4.get('inflation_z')}"
    )
    print(
        "  "
        + " | ".join(
            f"{key}={float(probs.get(key, 0.0)):.1f}%"
            for key in (
                "risk_on_inflation",
                "risk_on_disinflation",
                "risk_off_inflation",
                "risk_off_disinflation",
            )
        )
    )
    print(f"  Risk-Off total: {float(macro4.get('risk_off_probability') or 0.0):.1f}%")


def main() -> None:
    p = argparse.ArgumentParser(description="V-Master Turbo Live Alpaca Paper Trading Bot")
    p.add_argument("--mode", choices=["status", "dry-run", "execute", "report"], required=True)
    args = p.parse_args()
    if args.mode == "status":
        bars = fetch_daily_bars(ALL_ETFS + ALPACA_CRYPTO)
        macro = fetch_macro_dashboard()
        macro4 = compute_macro_regime(include_history=False)
        w, info = compute_vmaster_targets(bars, load_state(), update_tranche=False)
        w, info, overlay = apply_macro_overlay(w, info, macro4)
        print("Status: state.json not modified.")
        print_quadrant_dashboard(macro4)
        print_status(w, info, macro=macro)
    elif args.mode == "dry-run":
        run_rebalance(execute=False)
    elif args.mode == "execute":
        run_rebalance(execute=True)
    elif args.mode == "report":
        run_report()


if __name__ == "__main__":
    main()

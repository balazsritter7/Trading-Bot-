"""V-Master Live Alpaca Paper Trading Bot — Zero Survivorship Bias, 100% Alpaca-Tradable.

Architecture (VM1_50G8_50Crypto — Winner of 10-Year 2016-2026 Train/Val/OOS Ablation):
  - Sleeve 1 (50% capital): G8_U12_4Tranche_CG
      Keller Bold Asset Allocation (BAA) 2x with 4 staggered weekly tranches + daily Intra-Month Crash Guard.
      Canaries: SPY, EFA, EEM, AGG (13612W momentum).
      Offensive (all 4 canaries > 0): top-2 of QLD, SSO, UGL, QQQ.
      Defensive (any canary <= 0):    top-2 of BIL, IEF, UUP, GLD.
      Daily Crash Guard: any held leveraged ETF (QLD, SSO, UGL) with Close < SMA(50) OR 20d Vol > 35%
                         immediately de-risks into top defensive (>0 13612W) or BIL.
  - Sleeve 2 (50% capital): J3_Alpaca_Crypto
      6 Alpaca-tradable coins: BTC/USD, ETH/USD, SOL/USD, LINK/USD, XRP/USD, AVAX/USD.
      Entry: Close > prior 20-day high AND Close > SMA(200) (max 3 positions, capped at 30% of sleeve each).
      Exit:  3x ATR(14) Chandelier trailing stop (tracked in state.json).
      Idle cash automatically parked in BIL (1-3m US T-Bills).

Safety:
  - Hard-locked to https://paper-api.alpaca.markets (raises RuntimeError on any non-paper URL).
  - 3% daily loss circuit breaker (halts new risk entries if equity drops >= 3% today).
  - API keys read ONLY from ALPACA_API_KEY and ALPACA_SECRET_KEY env vars (never printed or written).

Modes:
  --mode status  : Show live BAA canary readings, crash-guard checks, crypto Chandelier signals & target weights.
  --mode dry-run : Connect to Alpaca Paper, compute exact delta orders to reach target weights (NO orders placed).
  --mode execute : Submit delta rebalance orders on Alpaca Paper and record to paper_journal.csv.
  --mode report  : Print 6-Month Go/No-Go Validation Scorecard.
"""
import argparse
import csv
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import requests

VM_DIR = Path(__file__).resolve().parent
STATE_PATH = VM_DIR / "state.json"
JOURNAL_PATH = VM_DIR / "paper_journal.csv"
LOG_PATH = VM_DIR / "vmaster.log"

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
DATA_BASE_URL = "https://data.alpaca.markets"

CANARIES = ["SPY", "EFA", "EEM", "AGG"]
OFF_BAA = ["QLD", "SSO", "UGL", "QQQ"]
DEF_BAA = ["BIL", "IEF", "UUP", "GLD"]
LEV_SET = {"QLD", "SSO", "UGL"}
ALL_ETFS = list(dict.fromkeys(CANARIES + OFF_BAA + DEF_BAA))
ALPACA_CRYPTO = ["BTC/USD", "ETH/USD", "SOL/USD", "LINK/USD", "XRP/USD", "AVAX/USD"]

SLEEVE_G8_WEIGHT = 0.50
SLEEVE_CRYPTO_WEIGHT = 0.50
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

    def submit_order(self, payload: dict) -> dict:
        return self._req("POST", "/v2/orders", json=payload)


def fetch_daily_bars(symbols: List[str], days: int = 420) -> Dict[str, pd.DataFrame]:
    hdrs = get_headers()
    start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00Z")
    end = datetime.now(timezone.utc).strftime("%Y-%m-%dT23:59:59Z")
    out: Dict[str, pd.DataFrame] = {}

    for sym in symbols:
        if "/" in sym:
            url = f"{DATA_BASE_URL}/v1beta3/crypto/us/bars"
            r = requests.get(url, headers=hdrs, params={"symbols": sym, "timeframe": "1Day", "start": start, "end": end, "limit": 1000}, timeout=20)
            r.raise_for_status()
            bars = (r.json().get("bars") or {}).get(sym) or []
        else:
            url = f"{DATA_BASE_URL}/v2/stocks/{sym}/bars"
            bars = []
            for feed in ("iex", "sip"):
                r = requests.get(url, headers=hdrs, params={"timeframe": "1Day", "start": start, "end": end, "limit": 1000, "adjustment": "all", "feed": feed}, timeout=20)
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
        return json.loads(STATE_PATH.read_text())
    return {
        "tranches": [{"BIL": 1.0}, {"BIL": 1.0}, {"BIL": 1.0}, {"BIL": 1.0}],
        "last_rebal_week": -1,
        "crypto_positions": {},
        "equity_history": [],
        "errors": 0,
    }


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2))


def append_log(msg: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with open(LOG_PATH, "a") as f:
        f.write(f"[{ts}] {msg}\n")


def compute_vmaster_targets(bars: Dict[str, pd.DataFrame], state: dict, update_tranche: bool = False) -> Tuple[Dict[str, float], dict]:
    """Compute exact target portfolio weights for VM1_50G8_50Crypto."""
    # --- SLEEVE 1: G8_U12_4Tranche_CG (50% of portfolio) ---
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
        # On first initialization, seed all 4 tranches cleanly to current signal; thereafter rotate 1 tranche/week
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

    # --- SLEEVE 2: J3_Alpaca_Crypto (50% of portfolio, idle cash -> BIL) ---
    crypto_pos = dict(state.get("crypto_positions", {}))
    crypto_signals = []
    # Check Chandelier stops on existing crypto positions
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

    # Scan for new 20-day breakouts > SMA(200) (max 3 crypto positions, 30% of sleeve each)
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

    # Combine both sleeves into final portfolio weights (idle cash -> BIL)
    final_w: Dict[str, float] = {}
    for s, wt in g8_weights.items():
        final_w[s] = final_w.get(s, 0.0) + SLEEVE_G8_WEIGHT * wt
    crypto_used = 0.0
    for sym, meta in crypto_pos.items():
        w_p = SLEEVE_CRYPTO_WEIGHT * meta["weight_in_sleeve"]
        final_w[sym] = final_w.get(sym, 0.0) + w_p
        crypto_used += w_p
    final_w["BIL"] = final_w.get("BIL", 0.0) + max(0.0, SLEEVE_CRYPTO_WEIGHT - crypto_used)

    # Normalize tiny float drift
    tot = sum(final_w.values())
    if tot > 0:
        final_w = {k: round(v / tot, 4) for k, v in final_w.items() if v > 0.001}

    info = {
        "canary_scores": canary_scores,
        "baa_mode": "OFFENSIVE" if all_canaries_pos else "DEFENSIVE",
        "off_scores": off_scores,
        "def_scores": def_scores,
        "crash_guard_hits": crash_guard_hits,
        "crypto_signals": crypto_signals,
        "tranches": tranches,
        "crypto_positions": crypto_pos,
        "iso_week": iso_week,
    }
    return final_w, info


def print_status(final_w: Dict[str, float], info: dict) -> None:
    print("=== V-MASTER LIVE SIGNAL STATUS (VM1_50G8_50Crypto) ===")
    print(f"BAA Canary State : {info['baa_mode']}")
    print("  Canaries (13612W): " + " | ".join(f"{k}={v*100:+.2f}%" for k, v in info["canary_scores"].items()))
    print("  Offensive 13612W : " + " | ".join(f"{k}={v*100:+.2f}%" for k, v in info["off_scores"].items()))
    print("  Defensive 13612W : " + " | ".join(f"{k}={v*100:+.2f}%" for k, v in info["def_scores"].items()))
    print(f"  Crash Guard Hits : {len(info['crash_guard_hits'])}")
    for h in info["crash_guard_hits"]:
        print(f"    -> {h}")
    print(f"  Crypto Chandelier: {len(info['crypto_positions'])} active / {len(info['crypto_signals'])} new signals")
    for cs in info["crypto_signals"]:
        print(f"    -> {cs}")
    print("\nTarget Portfolio Allocation:")
    for sym, wt in sorted(final_w.items(), key=lambda x: x[1], reverse=True):
        print(f"  {sym:10s}: {wt*100:5.1f}%")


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
    day_pnl_pct = ((equity - last_eq) / last_eq * 100.0) if last_eq > 0 else 0.0
    halted = day_pnl_pct <= -(DAILY_LOSS_LIMIT * 100.0)

    pos_raw = client.positions()
    cur_vals = {norm_sym(p["symbol"]): float(p["market_value"]) for p in pos_raw}
    open_orders = client.open_orders()

    bars = fetch_daily_bars(ALL_ETFS + ALPACA_CRYPTO)
    target_w, info = compute_vmaster_targets(bars, state, update_tranche=execute)

    print(f"=== V-MASTER ALPACA PAPER BOT ({mode_lbl}) ===")
    print(f"Account Status : {acct.get('status')} (Paper URL locked: {PAPER_BASE_URL})")
    print(f"Equity / Cash  : ${equity:,.2f} / ${cash:,.2f} | Day P&L: {day_pnl_pct:+.2f}%")
    print(f"Circuit Breaker: {'TRIGGERED (halting buys)' if halted else 'OK (< 3% daily loss)'}")
    print(f"Open Positions : {len(cur_vals)} | Open Orders: {len(open_orders)}\n")
    print_status(target_w, info)

    # Compute exact delta orders
    all_syms = sorted(set(cur_vals.keys()) | set(target_w.keys()))
    deltas = []
    for sym in all_syms:
        cur_v = cur_vals.get(sym, 0.0)
        tgt_v = target_w.get(sym, 0.0) * equity * 0.995
        diff = tgt_v - cur_v
        if abs(diff) < MIN_ORDER_DOLLARS:
            continue
        if diff > 0 and halted and sym != "BIL":
            continue
        px = float(bars[sym]["close"].iloc[-1])
        is_cry = "/" in sym
        qty = round(abs(diff) / px, 4) if is_cry else float(math.floor(abs(diff) / px))
        if qty <= 0:
            continue
        deltas.append({"symbol": sym, "side": "buy" if diff > 0 else "sell", "qty": qty, "est_px": px, "notional": qty * px})

    # Sells first so cash frees up before buys
    deltas.sort(key=lambda x: (0 if x["side"] == "sell" else 1, -x["notional"]))
    print(f"\nProposed Rebalance Orders ({len(deltas)}):")
    for o in deltas:
        print(f"  {o['side'].upper():4s} {o['symbol']:10s} | qty={o['qty']:8g} | est=${o['est_px']:8.2f} | notional=${o['notional']:9,.2f}")

    if execute:
        ts_now = datetime.now(timezone.utc).isoformat()
        for o in deltas:
            payload = {
                "symbol": o["symbol"],
                "qty": str(o["qty"]) if "/" in o["symbol"] else str(int(o["qty"])),
                "side": o["side"],
                "type": "market",
                "time_in_force": "gtc" if "/" in o["symbol"] else "day",
            }
            res = client.submit_order(payload)
            oid = res.get("id", "")
            print(f"  -> SUBMITTED {o['side'].upper()} {o['symbol']} order_id={oid}")
            exists = JOURNAL_PATH.exists()
            with open(JOURNAL_PATH, "a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["timestamp", "baa_mode", "side", "symbol", "qty", "est_px", "notional", "order_id"])
                if not exists:
                    w.writeheader()
                w.writerow({"timestamp": ts_now, "baa_mode": info["baa_mode"], **o, "order_id": oid})
        state["tranches"] = info["tranches"]
        state["last_rebal_week"] = info["iso_week"]
        state["crypto_positions"] = info["crypto_positions"]
        state.setdefault("equity_history", []).append({"date": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "equity": equity})
        save_state(state)

    append_log(f"Mode={mode_lbl} | BAA={info['baa_mode']} | Equity=${equity:,.2f} | ProposedOrders={len(deltas)}")
    print(f"\nLogged run to {LOG_PATH}")


def run_report() -> None:
    client = AlpacaPaper()
    acct = client.account()
    state = load_state()
    print("=== V-MASTER 6-MONTH PAPER VALIDATION SCORECARD ===")
    print(f"Paper Equity : ${float(acct['equity']):,.2f} (Status: {acct.get('status')})")
    print(f"Errors       : {state.get('errors', 0)}")
    n_ord = len(pd.read_csv(JOURNAL_PATH)) if JOURNAL_PATH.exists() else 0
    print(f"Logged Orders: {n_ord} | Go/No-Go: {'PENDING (Day 0)' if n_ord == 0 else 'IN PROGRESS'}")


def main() -> None:
    p = argparse.ArgumentParser(description="V-Master Live Alpaca Paper Trading Bot")
    p.add_argument("--mode", choices=["status", "dry-run", "execute", "report"], required=True)
    args = p.parse_args()
    if args.mode == "status":
        bars = fetch_daily_bars(ALL_ETFS + ALPACA_CRYPTO)
        w, info = compute_vmaster_targets(bars, load_state(), update_tranche=False)
        print_status(w, info)
    elif args.mode == "dry-run":
        run_rebalance(execute=False)
    elif args.mode == "execute":
        run_rebalance(execute=True)
    elif args.mode == "report":
        run_report()


if __name__ == "__main__":
    main()

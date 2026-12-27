#!/usr/bin/env python3
"""Zero-token volume-spike scanner (Hyperliquid perps + US stocks/ETFs).

Plain Python + public market data, no API keys and no AI tokens. Every path is
derived from this file's location, so it runs identically locally and on
GitHub Actions (ubuntu-latest).

Modes
-----
  --dry-run   Scan, print the top movers by volume ratio and any triggered
              spikes. Never POSTs and never writes state. (default)
  --execute   Scan, apply the per-symbol cooldown, POST new spikes to
              WEBHOOK_URL (top 3 strongest), then update scanner/state.json.

Universe
--------
  Crypto : top 100 active Hyperliquid perps by 24h notional USD volume
           (dayNtlVlm from metaAndAssetCtxs), with a curated 100-name fallback.
  Stocks : 100 highly liquid US stocks and ETFs, fetched from Yahoo Finance
           in batches. Weekends and off-hours skip cleanly when 1h bars are stale.

Environment
-----------
  WEBHOOK_URL               Destination for the JSON alert (execute mode).
  WEBHOOK_SECRET            Optional; enables the HMAC-SHA256 signature header.
  WEBHOOK_SIGNATURE_HEADER  Optional; signature header name (default X-Signature-256).

Detection (recency-weighted: the closer past has the higher weight)
------------------------------------------------------------------
  Baseline = exponentially weighted mean of prior 1h volumes, half-life 12 bars,
  excluding the bar being evaluated.  vol_ratio = bar_volume / ewma_volume.
  Crypto : vol_ratio >= 2.2 AND |bar_return| >= 1.5% AND bar USD volume >= 2,000,000
  Stocks : vol_ratio >= 2.0 AND |bar_return| >= 1.2%

  Two candidate bars are evaluated per symbol: the latest completed 1h bar and,
  if one is forming, the active bar. The triggered candidate with the highest
  vol_ratio is kept (otherwise the one with the highest vol_ratio). This way a
  spike is not missed just because a run lands a few minutes into a new hour.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "state.json"

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
CRYPTO_UNIVERSE_SIZE = 100
STOCK_UNIVERSE_SIZE = 100
STOCK_BATCH_SIZE = 30
# Hyperliquid info calls share a 1200 weight/min IP budget. candleSnapshot is
# weight ~20, so ~0.24s pacing keeps 100+ requests inside a ~25s window with
# headroom and no 429s. A burst of unpaced requests trips 429 around call 85.
HL_MIN_INTERVAL_S = 0.24

# Fallback if metaAndAssetCtxs is unavailable. Live scans replace this with the
# current top 100 by dayNtlVlm.
CRYPTO_FALLBACK_SYMBOLS = [
    "BTC", "ETH", "SOL", "ZEC", "HYPE", "XMR", "XRP", "TAO", "STRK", "PUMP",
    "NEAR", "LIT", "INIT", "kPEPE", "VVV", "WLD", "UNI", "ENA", "BIGTIME", "DOGE",
    "CHIP", "ONDO", "CRV", "AAVE", "MOVE", "ADA", "BNB", "SUI", "USELESS", "MON",
    "PONS", "ICP", "AVAX", "kSHIB", "DYM", "LTC", "CASHCAT", "XPL", "kBONK", "TRUMP",
    "LINK", "CC", "ARB", "FET", "ME", "FOGO", "ALGO", "WLFI", "JUP", "RUNE",
    "ETHFI", "INJ", "ASTER", "FARTCOIN", "PENGU", "TRX", "VIRTUAL", "GRASS", "XLM", "WIF",
    "ZRO", "AERO", "KAS", "HBAR", "BCH", "GRAM", "STX", "DOT", "GALA", "APT",
    "2Z", "DASH", "MEME", "PURR", "MET", "XTEN", "ATOM", "SKY", "PENDLE", "APE",
    "SPX", "MORPHO", "MNT", "KAITO", "EIGEN", "SKR", "BERA", "RENDER", "RESOLV", "ZETA",
    "OP", "FIL", "PYTH", "XAI", "TIA", "ANIME", "ZK", "PAXG", "AR", "LDO",
]

STOCK_SYMBOLS = [
    # Mega-cap tech / AI
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "ORCL", "CRM",
    "ADBE", "NFLX", "AMD", "PLTR", "ARM", "INTU", "NOW", "SHOP", "SNOW", "CRWD",
    # Semiconductors
    "TSM", "ASML", "AMAT", "LRCX", "KLAC", "MU", "QCOM", "TXN", "INTC", "MRVL",
    # Financials
    "JPM", "BAC", "WFC", "C", "GS", "MS", "BLK", "SCHW", "AXP", "V",
    "MA", "COIN",
    # Energy
    "XOM", "CVX", "COP", "SLB", "EOG", "OXY",
    # Healthcare
    "UNH", "JNJ", "LLY", "ABBV", "MRK", "PFE", "TMO", "ABT", "AMGN",
    # Industrials
    "CAT", "GE", "HON", "UNP", "BA", "DE", "LMT", "RTX",
    # Consumer
    "WMT", "COST", "HD", "MCD", "NKE", "SBUX", "TGT", "PG", "KO", "PEP",
    # Crypto proxies
    "MSTR", "HOOD", "IBIT",
    # Index, sector, commodity, and crypto ETFs
    "SPY", "QQQ", "IWM", "DIA", "SMH", "XLF", "XLE", "XLK", "XLV", "XLI",
    "XLY", "XLP", "XLU", "GLD", "TLT", "SLV", "HYG", "ETHA", "ARKK", "XBI",
    "KRE", "USO",
]

HL_1H_LOOKBACK_H = 72
BTC_DAILY_LOOKBACK_D = 25
STOCK_FRESH_MINUTES = 90
STOCK_BATCH_PAUSE_S = 0.45
HOUR_MS = 3600 * 1000

EWMA_HALF_LIFE_BARS = 12.0
ATR_BARS = 14
RANGE_BARS = 24

CRYPTO_MIN_RATIO = 2.2
CRYPTO_MIN_ABS_RET_PCT = 1.5
CRYPTO_MIN_USD_VOLUME = 2_000_000.0
STOCK_MIN_RATIO = 2.0
STOCK_MIN_ABS_RET_PCT = 1.2

DEFAULT_COOLDOWN_HOURS = 6.0
COOLDOWN_OVERRIDE_MULT = 1.8
MAX_SPIKES_PER_RUN = 3

# Mechanical ATR reference levels (relative to the spike bar close).
PULLBACK_ATR = 0.5   # pullback entry offset from the close, against the move
STOP_ATR = 1.5       # stop distance from the pullback entry -> 2R target = 3.0 ATR from entry


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ms_to_iso(ms: int) -> str:
    return iso(datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc))


# --------------------------------------------------------------------------- #
# Hyperliquid public data
# --------------------------------------------------------------------------- #
class HLClient:
    def __init__(self, url: str = HL_INFO_URL, min_interval_s: float = HL_MIN_INTERVAL_S):
        self.url = url
        self.min_interval_s = min_interval_s
        self.s = requests.Session()
        self.s.headers.update({"Content-Type": "application/json", "User-Agent": "VolumeSpikeScanner/1.0"})
        self._lock = threading.Lock()
        self._next_ok = 0.0
        self.http_429 = 0
        self.requests_ok = 0

    def _pace(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._next_ok - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
            self._next_ok = now + self.min_interval_s

    def post(self, payload: dict, retries: int = 7):
        last = None
        for attempt in range(retries):
            self._pace()
            try:
                r = self.s.post(self.url, json=payload, timeout=20)
                if r.status_code == 429:
                    self.http_429 += 1
                    last = "HTTP 429"
                    retry_after = r.headers.get("Retry-After")
                    try:
                        delay = float(retry_after) if retry_after else 0.0
                    except ValueError:
                        delay = 0.0
                    time.sleep(max(delay, min(12.0, 1.2 * (1.7 ** attempt))))
                    continue
                if r.status_code >= 500:
                    last = f"HTTP {r.status_code}"
                    time.sleep(min(10.0, 1.0 * (1.6 ** attempt)))
                    continue
                r.raise_for_status()
                self.requests_ok += 1
                return r.json()
            except Exception as exc:
                last = str(exc)
                if attempt < retries - 1:
                    time.sleep(min(8.0, 0.8 + attempt * 1.2))
        raise RuntimeError(f"Hyperliquid API failed ({payload.get('type')}): {last}")

    def meta_and_ctxs(self) -> Dict[str, dict]:
        meta, ctxs = self.post({"type": "metaAndAssetCtxs"})
        out: Dict[str, dict] = {}
        for u, ctx in zip(meta["universe"], ctxs):
            if u.get("isDelisted"):
                continue
            try:
                mark = float(ctx["markPx"])
                oi = float(ctx.get("openInterest") or 0.0)
                out[u["name"]] = {
                    "markPx": mark,
                    "funding1h": float(ctx.get("funding") or 0.0),
                    "openInterestUsd": oi * mark,
                    "dayNtlVlm": float(ctx.get("dayNtlVlm") or 0.0),
                }
            except (TypeError, ValueError, KeyError):
                continue
        return out

    def candles(self, coin: str, interval: str, start_ms: int, end_ms: int) -> List[dict]:
        raw = self.post({
            "type": "candleSnapshot",
            "req": {"coin": coin, "interval": interval, "startTime": start_ms, "endTime": end_ms},
        })
        bars = []
        for c in raw or []:
            try:
                bars.append({
                    "t": int(c["t"]), "T": int(c["T"]),
                    "o": float(c["o"]), "h": float(c["h"]), "l": float(c["l"]),
                    "c": float(c["c"]), "v": float(c["v"]),
                })
            except (TypeError, ValueError, KeyError):
                continue
        bars.sort(key=lambda b: b["t"])
        return bars


# --------------------------------------------------------------------------- #
# Indicators
# --------------------------------------------------------------------------- #
def ewma_prior(values: List[float], half_life: float) -> Optional[float]:
    """Recency-weighted mean: a bar k steps before the newest prior bar weighs 0.5**(k/half_life)."""
    if not values:
        return None
    lam = 0.5 ** (1.0 / half_life)
    num = den = 0.0
    n = len(values)
    for i, v in enumerate(values):
        w = lam ** (n - 1 - i)
        num += w * v
        den += w
    return num / den if den > 0 else None


def atr(bars: List[dict], n: int = ATR_BARS) -> Optional[float]:
    if len(bars) < 2:
        return None
    trs = []
    for i in range(1, len(bars)):
        h, l, pc = bars[i]["h"], bars[i]["l"], bars[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    trs = trs[-n:]
    return sum(trs) / len(trs) if trs else None


def round_px(x: float) -> float:
    if x <= 0:
        return round(x, 8)
    digits = max(2, 5 - int(math.floor(math.log10(x))))
    return round(x, min(digits, 10))


def analyze(symbol: str, asset_class: str, bars: List[dict], now_ms: int,
            ctx: Optional[dict] = None) -> Optional[List[dict]]:
    """Build metrics for the latest completed bar and (if present) the forming bar."""
    completed = [b for b in bars if b["T"] < now_ms]
    active = [b for b in bars if b["T"] >= now_ms]
    if len(completed) < ATR_BARS + 2:
        return None

    candidates: List[Tuple[str, List[dict], dict]] = [("completed", completed[:-1], completed[-1])]
    if active:
        candidates.append(("active", completed, active[-1]))

    results = []
    for status, prior, bar in candidates:
        prior_vols = [b["v"] for b in prior]
        base = ewma_prior(prior_vols[-(6 * int(EWMA_HALF_LIFE_BARS)):], EWMA_HALF_LIFE_BARS)
        if not base or base <= 0 or bar["o"] <= 0:
            continue
        window = (prior + [bar])[-(ATR_BARS + 1):]
        a = atr(window, ATR_BARS)
        rng = (prior + [bar])[-RANGE_BARS:]
        hi = max(b["h"] for b in rng)
        lo = min(b["l"] for b in rng)
        res = {
            "symbol": symbol,
            "asset_class": asset_class,
            "bar_status": status,
            "bar_time_utc": ms_to_iso(bar["t"]),
            "price": bar["c"],
            "bar_return_pct": (bar["c"] / bar["o"] - 1.0) * 100.0,
            "vol_ratio": bar["v"] / base,
            "bar_volume": bar["v"],
            "bar_usd_volume": bar["v"] * bar["c"],
            "ewma_volume": base,
            "atr": a,
            "atr_pct": (a / bar["c"] * 100.0) if a and bar["c"] > 0 else None,
            "day_high": hi,
            "day_low": lo,
            "range_pos_24h": (bar["c"] - lo) / (hi - lo) if hi > lo else 0.5,
            "funding_ann_pct": None,
            "open_interest_usd": None,
        }
        if ctx:
            # Hyperliquid funding is an hourly rate.
            res["funding_ann_pct"] = ctx["funding1h"] * 24 * 365 * 100.0
            res["open_interest_usd"] = ctx["openInterestUsd"]
        results.append(res)
    return results or None


def is_trigger(r: dict, min_crypto_ratio: float, min_stock_ratio: float) -> bool:
    if r["asset_class"] == "crypto":
        return (r["vol_ratio"] >= min_crypto_ratio
                and abs(r["bar_return_pct"]) >= CRYPTO_MIN_ABS_RET_PCT
                and r["bar_usd_volume"] >= CRYPTO_MIN_USD_VOLUME)
    return (r["vol_ratio"] >= min_stock_ratio
            and abs(r["bar_return_pct"]) >= STOCK_MIN_ABS_RET_PCT)


def pick_best(cands: List[dict], min_crypto_ratio: float, min_stock_ratio: float) -> dict:
    trig = [c for c in cands if is_trigger(c, min_crypto_ratio, min_stock_ratio)]
    return max(trig or cands, key=lambda c: c["vol_ratio"])


def add_levels(r: dict) -> dict:
    direction = "UP" if r["bar_return_pct"] >= 0 else "DOWN"
    px, a = r["price"], (r["atr"] or 0.0)
    if direction == "UP":
        entry = px - PULLBACK_ATR * a
        stop = entry - STOP_ATR * a
        target = entry + 2.0 * (entry - stop)
    else:
        entry = px + PULLBACK_ATR * a
        stop = entry + STOP_ATR * a
        target = entry - 2.0 * (stop - entry)
    r["direction"] = direction
    r["pullback_entry"] = round_px(entry)
    r["stop_loss"] = round_px(stop)
    r["target_2r"] = round_px(max(target, 0.0))
    return r


# --------------------------------------------------------------------------- #
# Scans
# --------------------------------------------------------------------------- #
def rank_crypto_symbols(ctxs: Dict[str, dict]) -> List[str]:
    ranked = sorted(ctxs.items(), key=lambda kv: float(kv[1].get("dayNtlVlm") or 0.0), reverse=True)
    return [name for name, _ in ranked]


def select_crypto_universe(ctxs: Dict[str, dict], log) -> Tuple[List[str], str]:
    ranked = rank_crypto_symbols(ctxs)
    if len(ranked) >= CRYPTO_UNIVERSE_SIZE:
        chosen = ranked[:CRYPTO_UNIVERSE_SIZE]
        source = "live dayNtlVlm rank"
        log(f"Hyperliquid universe: top {len(chosen)} by 24h notional volume "
            f"(#{1} {chosen[0]} ${ctxs[chosen[0]]['dayNtlVlm']:,.0f} .. "
            f"#{len(chosen)} {chosen[-1]} ${ctxs[chosen[-1]]['dayNtlVlm']:,.0f})")
        return ranked, source
    fallback = [s for s in CRYPTO_FALLBACK_SYMBOLS if s in ctxs]
    extras = [s for s in ranked if s not in fallback]
    merged = fallback + extras
    log(f"Hyperliquid universe: live rank had {len(ranked)} names; using fallback+live ({len(merged)})")
    return merged, "fallback"


def _stock_frame(df, sym: str):
    cols = df.columns
    if getattr(cols, "nlevels", 1) > 1:
        level0 = cols.get_level_values(0)
        if sym in level0:
            return df[sym]
        level1 = cols.get_level_values(1)
        if sym in level1:
            return df.xs(sym, axis=1, level=1)
        return None
    return df


def _download_stock_batch(yf, symbols: List[str], log):
    last_exc = None
    for attempt, threads in enumerate((True, False)):
        try:
            df = yf.download(symbols, period="5d", interval="1h", group_by="ticker",
                             auto_adjust=False, progress=False, threads=threads, prepost=False)
            if df is not None and not df.empty:
                return df
            last_exc = "empty frame"
        except Exception as exc:
            last_exc = exc
        if attempt == 0:
            time.sleep(0.8)
    log(f"US stocks: batch {symbols[0]}..{symbols[-1]} failed ({last_exc})")
    return None


def scan_crypto(min_cr: float, min_st: float, log) -> Tuple[List[dict], dict, List[str], dict]:
    hl = HLClient()
    now_ms = int(time.time() * 1000)
    errors: List[str] = []
    t0 = time.monotonic()
    try:
        ctxs = hl.meta_and_ctxs()
    except Exception as exc:
        errors.append(f"metaAndAssetCtxs: {exc}")
        ctxs = {}
    if ctxs:
        ranked, source = select_crypto_universe(ctxs, log)
    else:
        ranked, source = list(CRYPTO_FALLBACK_SYMBOLS), "fallback"
        log("Hyperliquid universe: meta unavailable; using curated fallback of 100")

    regime = {"regime": "UNKNOWN", "btc_vs_sma20_pct": None, "btc_price": None, "btc_sma20": None}
    try:
        daily = hl.candles("BTC", "1d", now_ms - BTC_DAILY_LOOKBACK_D * 86400 * 1000, now_ms)
        done = [b for b in daily if b["T"] < now_ms]
        if len(done) >= 20:
            sma20 = sum(b["c"] for b in done[-20:]) / 20.0
            px = (ctxs.get("BTC") or {}).get("markPx") or done[-1]["c"]
            regime = {
                "regime": "RISK-ON" if px > sma20 else "RISK-OFF",
                "btc_vs_sma20_pct": round((px / sma20 - 1.0) * 100.0, 3),
                "btc_price": px,
                "btc_sma20": round(sma20, 2),
            }
        else:
            errors.append(f"BTC daily regime: only {len(done)} completed daily candles")
    except Exception as exc:
        errors.append(f"BTC daily regime: {exc}")

    rows: List[dict] = []
    attempted = 0
    for sym in ranked:
        if len(rows) >= CRYPTO_UNIVERSE_SIZE:
            break
        if ctxs and sym not in ctxs:
            errors.append(f"{sym}: not listed in Hyperliquid meta")
            continue
        attempted += 1
        try:
            bars = hl.candles(sym, "1h", now_ms - HL_1H_LOOKBACK_H * HOUR_MS, now_ms)
            cands = analyze(sym, "crypto", bars, now_ms, ctxs.get(sym))
            if not cands:
                errors.append(f"{sym}: not enough 1h candles ({len(bars)})")
                continue
            rows.append(pick_best(cands, min_cr, min_st))
        except Exception as exc:
            errors.append(f"{sym}: {exc}")
    elapsed = time.monotonic() - t0
    meta = {
        "source": source,
        "attempted": attempted,
        "elapsed_s": round(elapsed, 2),
        "http_429": hl.http_429,
        "requests_ok": hl.requests_ok,
    }
    log(f"Hyperliquid: evaluated {len(rows)}/{CRYPTO_UNIVERSE_SIZE} perps "
        f"({source}, {elapsed:.1f}s, HTTP 429s={hl.http_429})")
    return rows, regime, errors, meta


def scan_stocks(min_cr: float, min_st: float, log) -> Tuple[List[dict], str, List[str]]:
    errors: List[str] = []
    try:
        import yfinance as yf
    except ImportError:
        log("US stocks: skipped (yfinance not installed)")
        return [], "skipped (yfinance not installed)", ["yfinance not installed"]

    now = utc_now()
    now_ms = int(now.timestamp() * 1000)
    rows: List[dict] = []
    stale = 0
    missing = 0
    latest_seen: Optional[datetime] = None
    batches = [STOCK_SYMBOLS[i:i + STOCK_BATCH_SIZE] for i in range(0, len(STOCK_SYMBOLS), STOCK_BATCH_SIZE)]
    t0 = time.monotonic()

    for bi, batch in enumerate(batches, 1):
        df = _download_stock_batch(yf, batch, log)
        if df is None:
            errors.append(f"yfinance batch {bi}/{len(batches)} returned no data")
            missing += len(batch)
            continue
        for sym in batch:
            try:
                sub = _stock_frame(df, sym)
                if sub is None or sub.empty:
                    missing += 1
                    errors.append(f"{sym}: missing in yfinance response")
                    continue
                sub = sub.dropna(subset=["Open", "High", "Low", "Close"])
                bars = []
                for idx, row in sub.iterrows():
                    ts = idx.to_pydatetime()
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)
                    t = int(ts.timestamp() * 1000)
                    v = row["Volume"]
                    vol = float(v) if v == v else 0.0
                    bars.append({"t": t, "T": t + HOUR_MS - 1, "o": float(row["Open"]), "h": float(row["High"]),
                                 "l": float(row["Low"]), "c": float(row["Close"]), "v": vol})
                bars.sort(key=lambda b: b["t"])
                if not bars:
                    missing += 1
                    errors.append(f"{sym}: no bars")
                    continue
                last_start = datetime.fromtimestamp(bars[-1]["t"] / 1000.0, tz=timezone.utc)
                if latest_seen is None or last_start > latest_seen:
                    latest_seen = last_start
                if (now - last_start).total_seconds() / 60.0 > STOCK_FRESH_MINUTES:
                    stale += 1
                    continue
                cands = analyze(sym, "stock", bars, now_ms)
                if not cands:
                    errors.append(f"{sym}: not enough 1h bars ({len(bars)})")
                    continue
                rows.append(pick_best(cands, min_cr, min_st))
            except Exception as exc:
                errors.append(f"{sym}: {exc}")
        if bi < len(batches):
            time.sleep(STOCK_BATCH_PAUSE_S)

    elapsed = time.monotonic() - t0
    if not rows and stale and not missing:
        ls = iso(latest_seen) if latest_seen else "?"
        status = (f"skipped (market closed / stale: latest 1h bar starts {ls}, "
                  f"older than {STOCK_FRESH_MINUTES} min; {stale}/{len(STOCK_SYMBOLS)} stale)")
        errors = [e for e in errors if "not enough 1h bars" not in e]
    elif not rows and stale:
        ls = iso(latest_seen) if latest_seen else "?"
        status = (f"skipped (market closed / stale: latest 1h bar starts {ls}, "
                  f"older than {STOCK_FRESH_MINUTES} min; {stale} stale, {missing} missing)")
    else:
        status = (f"evaluated {len(rows)}/{len(STOCK_SYMBOLS)} symbols"
                  + (f", {stale} stale" if stale else "")
                  + (f", {missing} missing" if missing else "")
                  + f", {elapsed:.1f}s")
    log(f"US stocks: {status}")
    return rows, status, errors


# --------------------------------------------------------------------------- #
# State + cooldown
# --------------------------------------------------------------------------- #
def load_state() -> dict:
    if not STATE_PATH.exists():
        return {"version": 1, "alerts": {}}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("state root is not an object")
        data.setdefault("alerts", {})
        return data
    except Exception as exc:
        print(f"WARN: could not read state ({exc}); starting fresh", file=sys.stderr)
        return {"version": 1, "alerts": {}}


def save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def passes_cooldown(sym: str, vol_ratio: float, state: dict, now: datetime,
                    cooldown_h: float) -> Tuple[bool, str]:
    prev = state.get("alerts", {}).get(sym)
    if not prev:
        return True, "first alert"
    try:
        last = datetime.strptime(prev["alerted_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return True, "unreadable previous alert"
    age_h = (now - last).total_seconds() / 3600.0
    if age_h >= cooldown_h:
        return True, f"cooldown elapsed ({age_h:.1f}h)"
    prev_ratio = float(prev.get("vol_ratio") or 0.0)
    if prev_ratio > 0 and vol_ratio >= COOLDOWN_OVERRIDE_MULT * prev_ratio:
        return True, f"escalation ({vol_ratio:.2f} >= {COOLDOWN_OVERRIDE_MULT}x {prev_ratio:.2f})"
    return False, f"cooldown ({age_h:.1f}h < {cooldown_h:.1f}h)"


# --------------------------------------------------------------------------- #
# Webhook
# --------------------------------------------------------------------------- #
def _rnd(x, n=3):
    return None if x is None else round(float(x), n)


def spike_payload_item(r: dict) -> dict:
    return {
        "symbol": r["symbol"],
        "asset_class": r["asset_class"],
        "direction": r["direction"],
        "price": r["price"],
        "bar_time_utc": r["bar_time_utc"],
        "bar_status": r["bar_status"],
        "bar_return_pct": _rnd(r["bar_return_pct"]),
        "vol_ratio": _rnd(r["vol_ratio"]),
        "bar_usd_volume": _rnd(r["bar_usd_volume"], 0),
        "atr_pct": _rnd(r["atr_pct"]),
        "day_high": r["day_high"],
        "day_low": r["day_low"],
        "range_pos_24h": _rnd(r["range_pos_24h"]),
        "funding_ann_pct": _rnd(r["funding_ann_pct"]),
        "open_interest_usd": _rnd(r["open_interest_usd"], 0),
        "pullback_entry": r["pullback_entry"],
        "stop_loss": r["stop_loss"],
        "target_2r": r["target_2r"],
    }


def build_payload(spikes: List[dict], regime: dict, now: datetime) -> dict:
    return {
        "event": "volume_spike",
        "timestamp_utc": iso(now),
        "btc_regime": {
            "regime": regime.get("regime"),
            "btc_vs_sma20_pct": regime.get("btc_vs_sma20_pct"),
            "btc_price": regime.get("btc_price"),
            "btc_sma20": regime.get("btc_sma20"),
        },
        "spikes": [spike_payload_item(s) for s in spikes[:MAX_SPIKES_PER_RUN]],
    }


def sign_body(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def post_webhook(payload: dict) -> Tuple[bool, str]:
    url = os.environ.get("WEBHOOK_URL", "").strip()
    if not url:
        return False, "WEBHOOK_URL not set"
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "VolumeSpikeScanner/1.0"}
    secret = os.environ.get("WEBHOOK_SECRET", "")
    sig_header = os.environ.get("WEBHOOK_SIGNATURE_HEADER", "").strip() or "X-Signature-256"
    if secret:
        headers[sig_header] = sign_body(body, secret)
    last = ""
    for attempt in range(3):
        try:
            r = requests.post(url, data=body, headers=headers, timeout=20)
            if 200 <= r.status_code < 300:
                return True, f"HTTP {r.status_code}"
            last = f"HTTP {r.status_code}"
            if r.status_code < 500 and r.status_code != 429:
                break
        except Exception as exc:
            last = type(exc).__name__
        time.sleep(2.0 * (attempt + 1))
    return False, last


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
def fmt_row(r: dict, trig: bool) -> str:
    fund = "-" if r["funding_ann_pct"] is None else f"{r['funding_ann_pct']:+.1f}%"
    atr_s = "-" if r["atr_pct"] is None else f"{r['atr_pct']:.2f}%"
    return (f"{'*' if trig else ' '} {r['symbol']:<10} {r['asset_class']:<6} {r['bar_status']:<9} "
            f"{r['bar_time_utc']}  px={r['price']:<11.6g} ret={r['bar_return_pct']:+6.2f}%  "
            f"vol_ratio={r['vol_ratio']:5.2f}  usd_vol=" + "$" + f"{r['bar_usd_volume']:>14,.0f}  "
            f"atr={atr_s:>6}  24h=[{r['day_low']:.6g}..{r['day_high']:.6g}] pos={r['range_pos_24h']:.2f}  "
            f"fund_ann={fund}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-token volume-spike scanner")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true",
                      help="scan and print only (default); no POST, no state write")
    mode.add_argument("--execute", action="store_true",
                      help="scan, apply cooldown, POST new spikes, update state")
    ap.add_argument("--cooldown-hours", type=float, default=DEFAULT_COOLDOWN_HOURS)
    ap.add_argument("--min-crypto-ratio", type=float, default=CRYPTO_MIN_RATIO)
    ap.add_argument("--min-stock-ratio", type=float, default=STOCK_MIN_RATIO)
    ap.add_argument("--skip-stocks", action="store_true", help="do not scan US stocks")
    args = ap.parse_args()
    execute = bool(args.execute)

    def log(msg: str) -> None:
        print(msg, flush=True)

    now = utc_now()
    t_run = time.monotonic()
    log(f"Volume-spike scanner | {iso(now)} | mode={'EXECUTE' if execute else 'DRY-RUN'}")
    log(f"Universe: {CRYPTO_UNIVERSE_SIZE} Hyperliquid perps + {STOCK_UNIVERSE_SIZE} US stocks/ETFs")
    log(f"Thresholds: crypto vol_ratio>={args.min_crypto_ratio} & |ret|>={CRYPTO_MIN_ABS_RET_PCT}% & usd_vol>="
        + "$" + f"{CRYPTO_MIN_USD_VOLUME:,.0f} | stocks vol_ratio>={args.min_stock_ratio} & "
        f"|ret|>={STOCK_MIN_ABS_RET_PCT}% | EWMA half-life {EWMA_HALF_LIFE_BARS:.0f} bars | "
        f"cooldown {args.cooldown_hours}h")

    errors: List[str] = []
    crypto_meta = {"source": "unknown", "http_429": 0, "elapsed_s": None}
    try:
        crypto_rows, regime, cerr, crypto_meta = scan_crypto(args.min_crypto_ratio, args.min_stock_ratio, log)
        errors += cerr
    except Exception as exc:
        crypto_rows, regime = [], {"regime": "UNKNOWN", "btc_vs_sma20_pct": None}
        errors.append(f"Hyperliquid scan failed: {exc}")

    if args.skip_stocks:
        stock_rows, stock_status = [], "skipped (--skip-stocks)"
        log("US stocks: skipped (--skip-stocks)")
    else:
        stock_rows, stock_status, serr = scan_stocks(args.min_crypto_ratio, args.min_stock_ratio, log)
        errors += serr

    for e in errors:
        print(f"WARN: {e}", file=sys.stderr)

    if not crypto_rows:
        print("ERROR: no Hyperliquid data could be evaluated", file=sys.stderr)
        return 2

    rows = crypto_rows + stock_rows
    log(f"BTC regime: {regime.get('regime')} | BTC {regime.get('btc_price')} vs SMA20 "
        f"{regime.get('btc_sma20')} ({regime.get('btc_vs_sma20_pct')}%)")

    ranked = sorted(rows, key=lambda r: r["vol_ratio"], reverse=True)
    log("")
    log("Top 10 by vol_ratio (all scanned markets):")
    for r in ranked[:10]:
        log(fmt_row(r, is_trigger(r, args.min_crypto_ratio, args.min_stock_ratio)))
    log("")
    log("Top 5 crypto by vol_ratio:")
    for r in sorted(crypto_rows, key=lambda r: r["vol_ratio"], reverse=True)[:5]:
        log(fmt_row(r, is_trigger(r, args.min_crypto_ratio, args.min_stock_ratio)))
    if stock_rows:
        log("")
        log("Top 5 US stocks by vol_ratio:")
        for r in sorted(stock_rows, key=lambda r: r["vol_ratio"], reverse=True)[:5]:
            log(fmt_row(r, is_trigger(r, args.min_crypto_ratio, args.min_stock_ratio)))

    spikes = [add_levels(dict(r)) for r in ranked
              if is_trigger(r, args.min_crypto_ratio, args.min_stock_ratio)]
    log("")
    if spikes:
        log(f"Triggered spikes: {len(spikes)}")
        for s in spikes:
            log(f"  {s['symbol']} ({s['asset_class']}, {s['bar_status']} bar) {s['direction']} "
                f"{s['bar_return_pct']:+.2f}% vol_ratio={s['vol_ratio']:.2f} "
                f"entry={s['pullback_entry']} stop={s['stop_loss']} target2R={s['target_2r']}")
    else:
        log("Triggered spikes: none")

    elapsed = time.monotonic() - t_run
    log("")
    log(f"Scan complete in {elapsed:.1f}s | crypto {len(crypto_rows)}/{CRYPTO_UNIVERSE_SIZE} | "
        f"stocks {len(stock_rows)}/{STOCK_UNIVERSE_SIZE} ({stock_status}) | "
        f"errors {len(errors)} | HL HTTP 429s {crypto_meta.get('http_429', 0)}")

    if not execute:
        log("Dry-run: no webhook POST, state not modified.")
        return 0

    # ---- execute ----
    state = load_state()
    fresh, held = [], []
    for s in spikes:
        ok, why = passes_cooldown(s["symbol"], s["vol_ratio"], state, now, args.cooldown_hours)
        (fresh if ok else held).append((s, why))
    for s, why in held:
        log(f"  held back {s['symbol']}: {why}")

    to_send = [s for s, _ in fresh][:MAX_SPIKES_PER_RUN]
    delivered = True
    sent: List[str] = []
    if to_send:
        payload = build_payload(to_send, regime, now)
        ok, info = post_webhook(payload)
        delivered = ok
        log(f"Webhook: {'sent' if ok else 'NOT sent'} ({info}); spikes={','.join(s['symbol'] for s in to_send)}")
        if ok:
            sent = [s["symbol"] for s in to_send]
            for s in to_send:
                state["alerts"][s["symbol"]] = {
                    "alerted_at_utc": iso(now),
                    "vol_ratio": round(s["vol_ratio"], 4),
                    "bar_time_utc": s["bar_time_utc"],
                    "direction": s["direction"],
                }
    else:
        log("Webhook: nothing new to send")

    state["version"] = 1
    state["last_scan_utc"] = iso(now)
    state["last_scan"] = {
        "btc_regime": regime.get("regime"),
        "btc_vs_sma20_pct": regime.get("btc_vs_sma20_pct"),
        "crypto_evaluated": len(crypto_rows),
        "stocks_status": stock_status,
        "stocks_evaluated": len(stock_rows),
        "triggered": [s["symbol"] for s in spikes],
        "sent": sent,
        "top5": [{"symbol": r["symbol"], "asset_class": r["asset_class"],
                  "vol_ratio": round(r["vol_ratio"], 3),
                  "bar_return_pct": round(r["bar_return_pct"], 3)} for r in ranked[:5]],
        "top10": [{"symbol": r["symbol"], "asset_class": r["asset_class"],
                   "vol_ratio": round(r["vol_ratio"], 3),
                   "bar_return_pct": round(r["bar_return_pct"], 3)} for r in ranked[:10]],
        "universe_sizes": {"crypto": CRYPTO_UNIVERSE_SIZE, "stocks": STOCK_UNIVERSE_SIZE},
        "errors": errors[:20],
    }
    cutoff = now.timestamp() - 7 * 86400
    for sym in list(state["alerts"].keys()):
        try:
            t = datetime.strptime(state["alerts"][sym]["alerted_at_utc"], "%Y-%m-%dT%H:%M:%SZ")
            if t.replace(tzinfo=timezone.utc).timestamp() < cutoff:
                del state["alerts"][sym]
        except Exception:
            del state["alerts"][sym]
    save_state(state)
    log(f"State updated: {STATE_PATH.name}")
    return 0 if delivered else 3


if __name__ == "__main__":
    sys.exit(main())

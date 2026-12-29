#!/usr/bin/env python3
"""Zero-token volume-spike scanner (Hyperliquid perps + US stocks/ETFs).

Plain Python + public market data, no API keys and no AI tokens. Every path is
derived from this file's location, so it runs identically locally and on
GitHub Actions (ubuntu-latest).

Modes
-----
  --dry-run   Scan, print the top movers by volume ratio, any triggered
              spikes, and the alert-only flash-crash health of open
              Hyperliquid paper positions. Never POSTs and never writes
              state. (default)
  --execute   Scan, apply the per-symbol cooldown, POST new spikes and any
              CRITICAL flash-crash alerts to WEBHOOK_URL (top 3 strongest
              spikes), then update scanner/state.json.

Universe
--------
  Crypto : top 100 active Hyperliquid perps by 24h notional USD volume
           (dayNtlVlm from metaAndAssetCtxs), with a curated 100-name fallback.
  Stocks : 100 highly liquid US stocks and ETFs, fetched from Yahoo Finance
           in batches. Weekends and off-hours skip cleanly when 1h bars are stale.

Environment
-----------
  WEBHOOK_URL               Destination for the JSON alert (execute mode).
  VOLUME_WEBHOOK_URL        Fallback if WEBHOOK_URL is unset.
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

Alert-only flash-crash watch (Riasztás – nincs automatikus zárás)
---------------------------------------------------------------
  On every run, open Hyperliquid paper positions are checked against the live
  mark and every 1h candle since the last verified check, using only bars
  after the position opened. Volume and price use the same window. A CRITICAL
  flash_crash_alert fires when adverse_1h_pct >= 10% (drop for LONG, squeeze
  for SHORT), or when unrealized_pnl_pct <= -15% AND vol_ratio >= 2.0.
  Per-symbol cooldown is 4h in scanner/state.json under flash_crash_alerts.
  The watch never places orders and never closes positions automatically.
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

try:
    from delivery import deliver_queue, enqueue, event_id, validate_webhook_url
except ImportError:  # imported as scanner.volume_scanner
    from scanner.delivery import deliver_queue, enqueue, event_id, validate_webhook_url

try:
    from regime_filter import annotate_spikes
except ImportError:
    from scanner.regime_filter import annotate_spikes

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
STATE_PATH = BASE_DIR / "state.json"
HL_STATE_PATHS = (
    REPO_ROOT / "hyperliquid_bot" / "state.json",
    REPO_ROOT / "hyperliquid_bot" / "state" / "portfolio.json",
)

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
    "XLY", "GLD", "TLT", "SLV", "HYG", "ETHA", "USO", "GDX", "PPLT", "BNO",
    "UNG", "CPER",
]

HL_1H_LOOKBACK_H = 72
BTC_DAILY_LOOKBACK_D = 25
STOCK_FRESH_MINUTES = 90
SCANNER_STALE_MINUTES = float(os.environ.get("SCANNER_STALE_MINUTES", "30"))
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

FLASH_CRASH_ADVERSE_1H_PCT = 10.0
FLASH_CRASH_DRAWDOWN_PCT = -15.0
FLASH_CRASH_MIN_VOL_RATIO = 2.0
FLASH_CRASH_COOLDOWN_HOURS = 4.0

# Mechanical ATR reference levels from the spike bar close (immediate entry).
STOP_ATR = 1.5       # stop distance from the close -> 2R target = 3.0 ATR from entry
TP1_ATR = 3.0        # 1:2 RR because 1R = 1.5 ATR
TP2_ATR = 4.5        # 1:3 RR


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
    """Immediate market/close entry at the signal bar close. Causal: uses only that close and ATR."""
    direction = "UP" if r["bar_return_pct"] >= 0 else "DOWN"
    px, a = r["price"], (r["atr"] or 0.0)
    entry = px
    if direction == "UP":
        stop = entry - STOP_ATR * a
        target = entry + TP1_ATR * a
        target_3r = entry + TP2_ATR * a
    else:
        stop = entry + STOP_ATR * a
        target = entry - TP1_ATR * a
        target_3r = entry - TP2_ATR * a
    r["direction"] = direction
    r["entry"] = round_px(entry)
    # Keep pullback_entry populated so older desk/state readers still resolve a level.
    r["pullback_entry"] = r["entry"]
    r["stop_loss"] = round_px(max(stop, 0.0))
    r["target_2r"] = round_px(max(target, 0.0))
    r["tp1"] = r["target_2r"]
    r["target_3r"] = round_px(max(target_3r, 0.0))
    r["tp2"] = r["target_3r"]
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
    bars_by_sym: Dict[str, List[dict]] = {}
    for sym in ranked:
        if len(rows) >= CRYPTO_UNIVERSE_SIZE:
            break
        if ctxs and sym not in ctxs:
            errors.append(f"{sym}: not listed in Hyperliquid meta")
            continue
        attempted += 1
        try:
            bars = hl.candles(sym, "1h", now_ms - HL_1H_LOOKBACK_H * HOUR_MS, now_ms)
            bars_by_sym[sym] = bars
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
        "ctxs": ctxs,
        "bars": bars_by_sym,
        "client": hl,
        "now_ms": now_ms,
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
        return {"version": 1, "alerts": {}, "flash_crash_alerts": {}}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("state root is not an object")
        data.setdefault("alerts", {})
        data.setdefault("flash_crash_alerts", {})
        return data
    except Exception as exc:
        print(f"WARN: could not read state ({exc}); starting fresh", file=sys.stderr)
        return {"version": 1, "alerts": {}, "flash_crash_alerts": {}}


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
# Flash-Crash Circuit Breaker (Vészfék)
# --------------------------------------------------------------------------- #
def _as_float(value) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def load_hl_paper_positions(paths: Optional[Tuple[Path, ...]] = None) -> Tuple[List[dict], str]:
    """Read open Hyperliquid paper positions. Missing/empty files yield []."""
    for path in paths or HL_STATE_PATHS:
        if not path.exists():
            continue
        try:
            raw = path.read_text(encoding="utf-8").strip()
            if not raw:
                return [], f"{path.name}: empty"
            data = json.loads(raw)
        except Exception as exc:
            return [], f"{path.name}: unreadable ({exc})"
        if not isinstance(data, dict):
            return [], f"{path.name}: root is not an object"
        positions = data.get("positions")
        if positions is None:
            return [], f"{path.name}: no positions field"
        if not isinstance(positions, dict):
            return [], f"{path.name}: positions is not an object"
        out: List[dict] = []
        for symbol, pos in positions.items():
            parsed = normalize_position(str(symbol), pos)
            if parsed:
                opened = pos.get("opened_at_utc") or data.get("created_at_utc")
                if opened:
                    parsed["opened_at_utc"] = opened
                out.append(parsed)
        status = "empty" if not out else "ok"
        return out, f"{path}:{status}"
    return [], "missing"


def normalize_position(symbol: str, pos) -> Optional[dict]:
    if not isinstance(pos, dict):
        return None
    qty = _as_float(pos.get("qty"))
    if qty is None or abs(qty) < 1e-12:
        return None
    side_raw = str(pos.get("side") or "").strip().upper()
    if side_raw in ("LONG", "SHORT"):
        side = side_raw
    else:
        side = "LONG" if qty > 0 else "SHORT"
    entry = _as_float(pos.get("entry_price"))
    if entry is None:
        entry = _as_float(pos.get("avg_entry_px"))
    if entry is None or entry <= 0:
        return None
    notional = _as_float(pos.get("notional"))
    if notional is None:
        notional = _as_float(pos.get("notional_usd"))
    if notional is None:
        mark_hint = _as_float(pos.get("mark_px")) or entry
        notional = qty * mark_hint
    return {
        "symbol": symbol,
        "side": side,
        "qty": qty,
        "entry_price": entry,
        "notional": notional,
        "saved_mark_px": _as_float(pos.get("mark_px")),
    }


def latest_1h_bar(bars: List[dict], now_ms: int) -> Optional[dict]:
    if not bars:
        return None
    active = [b for b in bars if b["T"] >= now_ms]
    if active:
        return active[-1]
    completed = [b for b in bars if b["T"] < now_ms]
    return completed[-1] if completed else bars[-1]


def bars_since_check(
    bars: List[dict],
    now_ms: int,
    last_check_ms: Optional[int] = None,
    opened_at_ms: Optional[int] = None,
) -> List[dict]:
    start = 0
    if last_check_ms:
        start = max(start, int(last_check_ms))
    if opened_at_ms:
        start = max(start, int(opened_at_ms))
    window = [b for b in bars if int(b.get("T") or 0) >= start and int(b.get("t") or 0) <= now_ms]
    return window or ([latest_1h_bar(bars, now_ms)] if latest_1h_bar(bars, now_ms) else [])


def adverse_over_bars(side: str, mark: float, bars: List[dict]) -> Tuple[float, Optional[dict]]:
    worst = 0.0
    worst_bar = bars[-1] if bars else None
    for bar in bars:
        move = adverse_1h_pct(side, mark, bar)
        if move >= worst:
            worst = move
            worst_bar = bar
    return worst, worst_bar


def adverse_1h_pct(side: str, mark: float, bar: dict) -> float:
    """Adverse 1h move: drop for LONG, squeeze/spike for SHORT, in percent."""
    open_px = float(bar.get("o") or 0.0)
    if open_px <= 0 or mark <= 0:
        return 0.0
    low = float(bar.get("l") or mark)
    high = float(bar.get("h") or mark)
    if side == "LONG":
        trough = min(mark, low)
        return max(0.0, (open_px - trough) / open_px * 100.0)
    peak = max(mark, high)
    return max(0.0, (peak - open_px) / open_px * 100.0)


def unrealized_pnl_pct(side: str, entry: float, mark: float) -> Optional[float]:
    if entry <= 0 or mark <= 0:
        return None
    if side == "LONG":
        return (mark / entry - 1.0) * 100.0
    return (entry - mark) / entry * 100.0


def flash_crash_reasons(adverse_pct: float, pnl_pct: Optional[float],
                        vol_ratio: Optional[float]) -> List[str]:
    reasons: List[str] = []
    if adverse_pct >= FLASH_CRASH_ADVERSE_1H_PCT:
        reasons.append("adverse_1h")
    if (pnl_pct is not None and pnl_pct <= FLASH_CRASH_DRAWDOWN_PCT
            and vol_ratio is not None and vol_ratio >= FLASH_CRASH_MIN_VOL_RATIO):
        reasons.append("drawdown_volume")
    return reasons


def passes_flash_cooldown(sym: str, state: dict, now: datetime,
                          cooldown_h: float = FLASH_CRASH_COOLDOWN_HOURS) -> Tuple[bool, str]:
    prev = (state.get("flash_crash_alerts") or {}).get(sym)
    if not prev:
        return True, "first alert"
    try:
        last = datetime.strptime(prev["alerted_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return True, "unreadable previous alert"
    age_h = (now - last).total_seconds() / 3600.0
    if age_h >= cooldown_h:
        return True, f"cooldown elapsed ({age_h:.1f}h)"
    return False, f"cooldown ({age_h:.1f}h < {cooldown_h:.1f}h)"


def _vol_ratio_for(symbol: str, bars: List[dict], now_ms: int, ctx: Optional[dict],
                   scanned: Dict[str, dict]) -> Optional[float]:
    row = scanned.get(symbol)
    if row and row.get("vol_ratio") is not None:
        return float(row["vol_ratio"])
    cands = analyze(symbol, "crypto", bars, now_ms, ctx)
    if not cands:
        return None
    return float(max(cands, key=lambda c: c["vol_ratio"])["vol_ratio"])


def evaluate_position_health(
    positions: List[dict],
    ctxs: Dict[str, dict],
    bars_by_sym: Dict[str, List[dict]],
    scanned_rows: List[dict],
    now_ms: int,
    now: datetime,
    hl: Optional[HLClient] = None,
    fetch_missing: bool = True,
    last_check_ms: Optional[int] = None,
    portfolio_status: str = "ok",
) -> Tuple[dict, List[dict], List[str]]:
    """Score open paper positions. Extra HL candle calls only for coins not already fetched."""
    errors: List[str] = []
    scanned = {r["symbol"]: r for r in scanned_rows if r.get("asset_class") == "crypto"}
    items: List[dict] = []
    triggered: List[dict] = []

    for pos in positions:
        sym = pos["symbol"]
        ctx = ctxs.get(sym) or {}
        mark = _as_float(ctx.get("markPx")) or pos.get("saved_mark_px")
        bars = bars_by_sym.get(sym)
        if (not bars) and fetch_missing and hl is not None:
            try:
                bars = hl.candles(sym, "1h", now_ms - HL_1H_LOOKBACK_H * HOUR_MS, now_ms)
                bars_by_sym[sym] = bars
            except Exception as exc:
                errors.append(f"{sym}: flash-crash candles: {exc}")
                bars = []
        opened_at_ms = pos.get("opened_at_ms")
        if opened_at_ms is None and pos.get("opened_at_utc"):
            try:
                opened_at_ms = int(datetime.strptime(pos["opened_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
            except Exception:
                opened_at_ms = None
        window = bars_since_check(bars or [], now_ms, last_check_ms=last_check_ms, opened_at_ms=opened_at_ms)
        bar = window[-1] if window else latest_1h_bar(bars or [], now_ms)
        if mark is None and bar:
            mark = float(bar["c"])
        if mark is None or mark <= 0 or bar is None:
            errors.append(f"{sym}: missing mark or 1h candle")
            items.append({
                "symbol": sym,
                "side": pos["side"],
                "entry_price": pos["entry_price"],
                "qty": pos["qty"],
                "notional": pos["notional"],
                "mark_px": mark,
                "status": "UNKNOWN",
                "adverse_1h_pct": None,
                "unrealized_pnl_pct": None,
                "vol_ratio": None,
                "reasons": [],
            })
            continue

        adverse, bar = adverse_over_bars(pos["side"], mark, window or [bar])
        pnl_pct = unrealized_pnl_pct(pos["side"], pos["entry_price"], mark)
        vol_ratio = _vol_ratio_for(sym, window or bars or [], now_ms, ctx or None, scanned)
        reasons = flash_crash_reasons(adverse, pnl_pct, vol_ratio)
        status = "CRITICAL" if reasons else "OK"
        item = {
            "symbol": sym,
            "side": pos["side"],
            "entry_price": round(pos["entry_price"], 8),
            "qty": pos["qty"],
            "notional": round(float(pos["notional"]), 4),
            "mark_px": mark,
            "bar_time_utc": ms_to_iso(bar["t"]),
            "bar_open": bar["o"],
            "bar_high": bar["h"],
            "bar_low": bar["l"],
            "adverse_1h_pct": round(adverse, 4),
            "unrealized_pnl_pct": None if pnl_pct is None else round(pnl_pct, 4),
            "vol_ratio": None if vol_ratio is None else round(vol_ratio, 4),
            "status": status,
            "reasons": reasons,
        }
        items.append(item)
        if reasons:
            triggered.append(item)

    worst = "OK"
    if any(i["status"] == "CRITICAL" for i in items):
        worst = "CRITICAL"
    elif any(i["status"] == "UNKNOWN" for i in items):
        worst = "UNKNOWN"
    snapshot = {
        "checked_at_utc": iso(now),
        "guard": "flash_crash_circuit_breaker",
        "label": "Riasztás – nincs automatikus zárás",
        "open_positions": len(positions),
        "status": (
            "UNKNOWN" if portfolio_status == "missing"
            else "NO_POSITION" if (portfolio_status == "empty" or not positions)
            else worst
        ),
        "thresholds": {
            "adverse_1h_pct": FLASH_CRASH_ADVERSE_1H_PCT,
            "unrealized_pnl_pct": FLASH_CRASH_DRAWDOWN_PCT,
            "vol_ratio": FLASH_CRASH_MIN_VOL_RATIO,
            "cooldown_hours": FLASH_CRASH_COOLDOWN_HOURS,
        },
        "positions": items,
        "triggered": [t["symbol"] for t in triggered],
    }
    return snapshot, triggered, errors


def flash_alert_payload_item(item: dict) -> dict:
    return {
        "symbol": item["symbol"],
        "side": item["side"],
        "entry_price": item["entry_price"],
        "mark_px": item["mark_px"],
        "qty": item["qty"],
        "notional": item["notional"],
        "adverse_1h_pct": item["adverse_1h_pct"],
        "unrealized_pnl_pct": item["unrealized_pnl_pct"],
        "vol_ratio": item["vol_ratio"],
        "reasons": item["reasons"],
        "bar_time_utc": item.get("bar_time_utc"),
        "severity": "CRITICAL",
    }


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
        "entry": r.get("entry", r["pullback_entry"]),
        "pullback_entry": r["pullback_entry"],
        "stop_loss": r["stop_loss"],
        "target_2r": r["target_2r"],
        "tp1": r.get("tp1", r["target_2r"]),
        "tp2": r.get("tp2", r.get("target_3r")),
        "grade": r.get("grade"),
        "daily_trend": r.get("daily_trend"),
        "h4_trend": r.get("h4_trend"),
        "in_mid_range": r.get("in_mid_range"),
        "grade_reasons": r.get("grade_reasons"),
        "regime": r.get("regime"),
    }


def _btc_regime_payload(regime: dict) -> dict:
    return {
        "regime": regime.get("regime"),
        "btc_vs_sma20_pct": regime.get("btc_vs_sma20_pct"),
        "btc_price": regime.get("btc_price"),
        "btc_sma20": regime.get("btc_sma20"),
    }


def build_payload(spikes: List[dict], regime: dict, now: datetime) -> dict:
    return {
        "event": "volume_spike",
        "timestamp_utc": iso(now),
        "btc_regime": _btc_regime_payload(regime),
        "spikes": [spike_payload_item(s) for s in spikes[:MAX_SPIKES_PER_RUN]],
    }


def build_flash_payload(flash_alerts: List[dict], spikes: List[dict], regime: dict,
                        now: datetime) -> dict:
    return {
        "event": "flash_crash_alert",
        "severity": "CRITICAL",
        "timestamp_utc": iso(now),
        "btc_regime": _btc_regime_payload(regime),
        "flash_alerts": [flash_alert_payload_item(a) for a in flash_alerts],
        "spikes": [spike_payload_item(s) for s in spikes[:MAX_SPIKES_PER_RUN]],
    }


def sign_body(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def webhook_url() -> str:
    return (os.environ.get("WEBHOOK_URL") or os.environ.get("VOLUME_WEBHOOK_URL") or "").strip()


def scan_exit_code(*, crypto_ok: bool, delivered: bool = True, dry_run: bool = False) -> int:
    """Map scan outcome to a process exit code.

    0: scan completed; US stocks may be skipped while the cash market is closed.
    2: no Hyperliquid rows could be evaluated.
    3: execute-mode webhook delivery failed for an event attempted this run.
    """
    if not crypto_ok:
        return 2
    if dry_run or delivered:
        return 0
    return 3


def current_delivery_ok(state: dict, queued_ids: List[str]) -> bool:
    """True when this run has no new delivery failure.

    Leftover parked events from earlier runs stay visible in state, but they
    must not fail a later scan that had nothing new to send.
    """
    result = state.get("last_delivery_result") or {}
    if int(result.get("failed") or 0) > 0:
        return False
    if not queued_ids:
        return True
    delivered_ids = set(state.get("delivered_event_ids") or [])
    return all(eid in delivered_ids for eid in queued_ids)


def post_webhook(payload: dict) -> Tuple[bool, str]:
    url = webhook_url()
    ok_url, url_reason = validate_webhook_url(url)
    if not ok_url:
        return False, url_reason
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
    crypto_meta = {"source": "unknown", "http_429": 0, "elapsed_s": None, "ctxs": {}, "bars": {}, "client": None}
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
    now_ms_grade = int(crypto_meta.get("now_ms") or time.time() * 1000)
    try:
        spikes = annotate_spikes(
            spikes,
            now_ms=now_ms_grade,
            fetch=True,
            hl_client=crypto_meta.get("client"),
        )
    except Exception as exc:
        errors.append(f"regime filter: {exc}")
        print(f"WARN: regime filter failed ({exc})", file=sys.stderr)
        for spike in spikes:
            spike.setdefault("grade", "WAIT")
            spike.setdefault("daily_trend", "UNKNOWN")
            spike.setdefault("h4_trend", "UNKNOWN")
            spike.setdefault("in_mid_range", False)
            spike.setdefault("grade_reasons", ["Regime filter fallback"])
            spike.setdefault("regime", "MIXED")
    log("")
    if spikes:
        log(f"Triggered spikes: {len(spikes)}")
        for s in spikes:
            log(f"  {s['symbol']} ({s['asset_class']}, {s['bar_status']} bar) {s['direction']} "
                f"{s['bar_return_pct']:+.2f}% vol_ratio={s['vol_ratio']:.2f} "
                f"entry={s.get('entry', s['pullback_entry'])} stop={s['stop_loss']} target2R={s['target_2r']} "
                f"grade={s.get('grade')} Daily={s.get('daily_trend')} 4H={s.get('h4_trend')}")
    else:
        log("Triggered spikes: none")

    positions, pos_src = load_hl_paper_positions()
    portfolio_status = "missing" if pos_src == "missing" else ("empty" if pos_src.endswith(":empty") or not positions else "ok")
    ctxs = crypto_meta.get("ctxs") or {}
    bars_by_sym = dict(crypto_meta.get("bars") or {})
    hl_client = crypto_meta.get("client")
    now_ms = int(crypto_meta.get("now_ms") or time.time() * 1000)
    preview_for_check = load_state()
    last_check_ms = None
    last_health = (preview_for_check.get("position_health") or {}).get("checked_at_utc")
    if last_health:
        try:
            last_check_ms = int(datetime.strptime(last_health, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
        except Exception:
            last_check_ms = None
    if positions and not ctxs:
        try:
            hl_client = hl_client or HLClient()
            ctxs = hl_client.meta_and_ctxs()
        except Exception as exc:
            errors.append(f"flash-crash marks: {exc}")
    health, flash_hits, ferr = evaluate_position_health(
        positions, ctxs, bars_by_sym, crypto_rows, now_ms, now, hl=hl_client, fetch_missing=True,
        last_check_ms=last_check_ms, portfolio_status=portfolio_status,
    )
    errors += ferr
    log("")
    log(f"Riasztás – nincs automatikus zárás | source={pos_src} | "
        f"open={health['open_positions']} | status={health['status']}")
    if not positions:
        log("  no open Hyperliquid paper positions")
    for item in health["positions"]:
        adverse = "-" if item["adverse_1h_pct"] is None else f"{item['adverse_1h_pct']:.2f}%"
        pnl = "-" if item["unrealized_pnl_pct"] is None else f"{item['unrealized_pnl_pct']:+.2f}%"
        vr = "-" if item["vol_ratio"] is None else f"{item['vol_ratio']:.2f}"
        mark = "-" if item["mark_px"] is None else f"{item['mark_px']:.6g}"
        flag = "!" if item["status"] == "CRITICAL" else " "
        log(f" {flag} {item['symbol']:<8} {item['side']:<5} mark={mark:<10} "
            f"adverse_1h={adverse:<8} upnl={pnl:<8} vol_ratio={vr:<6} {item['status']}"
            + (f" reasons={','.join(item['reasons'])}" if item["reasons"] else ""))
    if flash_hits:
        log(f"Flash-crash triggers: {', '.join(h['symbol'] for h in flash_hits)}")
    else:
        log("Flash-crash triggers: none")

    elapsed = time.monotonic() - t_run
    log("")
    log(f"Scan complete in {elapsed:.1f}s | crypto {len(crypto_rows)}/{CRYPTO_UNIVERSE_SIZE} | "
        f"stocks {len(stock_rows)}/{STOCK_UNIVERSE_SIZE} ({stock_status}) | "
        f"errors {len(errors)} | HL HTTP 429s {crypto_meta.get('http_429', 0)}")

    preview_state = load_state()
    flash_fresh, flash_held = [], []
    for hit in flash_hits:
        ok, why = passes_flash_cooldown(hit["symbol"], preview_state, now)
        (flash_fresh if ok else flash_held).append((hit, why))
    for hit, why in flash_held:
        log(f"  flash-crash held back {hit['symbol']}: {why}")

    if not execute:
        log("Dry-run: no webhook POST, state not modified.")
        return scan_exit_code(crypto_ok=bool(crypto_rows), dry_run=True)

    # ---- execute ----
    # Paper portfolio is saved before the webhook so a delivery error cannot drop fills.
    state = load_state()
    fresh, held = [], []
    for s in spikes:
        ok, why = passes_cooldown(s["symbol"], s["vol_ratio"], state, now, args.cooldown_hours)
        (fresh if ok else held).append((s, why))
    for s, why in held:
        log(f"  held back {s['symbol']}: {why}")
    skip_reasons = {s["symbol"]: "COOLDOWN" for s, _ in held}

    try:
        import paper_trader as pt
        paper_bars = pt.bars_from_rows(crypto_rows + stock_rows, bars_by_sym)
        paper_book = pt.run_execute_cycle(spikes, paper_bars, now=now, skip_reasons=skip_reasons)
        daily = paper_book.get("daily_risk") or {}
        log(
            "Strategy #3 paper portfolio | PAPER ONLY | "
            f"equity=${float(paper_book.get('equity_usd') or 0.0):,.2f} | "
            f"open={len(paper_book.get('open_positions') or [])} | "
            f"pending={len(paper_book.get('pending_signals') or [])} | "
            f"daily_pnl={daily.get('daily_pnl_pct')}% stop={daily.get('daily_stop_triggered')}"
        )
    except Exception as exc:
        errors.append(f"paper trader: {exc}")
        print(f"WARN: paper trader failed ({exc})", file=sys.stderr)

    to_send = [s for s, _ in fresh][:MAX_SPIKES_PER_RUN]
    flash_to_send = []
    for hit in flash_hits:
        ok, why = passes_flash_cooldown(hit["symbol"], state, now)
        if ok:
            flash_to_send.append(hit)
        else:
            log(f"  flash-crash held back {hit['symbol']}: {why}")

    delivered = True
    sent: List[str] = []
    flash_sent: List[str] = []
    queued_ids: List[str] = []
    held_symbols = [s["symbol"] for s, _ in held]
    if flash_to_send:
        payload = build_flash_payload(flash_to_send, to_send, regime, now)
        enqueue(state, payload, now)
        queued_ids.append(event_id(payload))
    elif to_send:
        payload = build_payload(to_send, regime, now)
        enqueue(state, payload, now)
        queued_ids.append(event_id(payload))
    else:
        log("Webhook: nothing new to send")
    deliver_queue(state, post_webhook, now)
    delivery_result = state.get("last_delivery_result") or {}
    delivered = current_delivery_ok(state, queued_ids)
    parked = int(delivery_result.get("parked") or 0)
    if parked:
        log(
            "Webhook: "
            f"{parked} earlier failed event(s) still undelivered "
            f"({(state.get('last_delivery_error') or {}).get('error')})"
        )
    if delivered and queued_ids:
        flash_sent = [h["symbol"] for h in flash_to_send]
        sent = [s["symbol"] for s in to_send]
        for h in flash_to_send:
            state.setdefault("flash_crash_alerts", {})[h["symbol"]] = {
                "alerted_at_utc": iso(now),
                "side": h["side"],
                "adverse_1h_pct": h["adverse_1h_pct"],
                "unrealized_pnl_pct": h["unrealized_pnl_pct"],
                "vol_ratio": h["vol_ratio"],
                "reasons": h["reasons"],
                "mark_px": h["mark_px"],
            }
        for s in to_send:
            state["alerts"][s["symbol"]] = {
                "alerted_at_utc": iso(now),
                "vol_ratio": round(s["vol_ratio"], 4),
                "bar_time_utc": s["bar_time_utc"],
                "direction": s["direction"],
                "price": s.get("price"),
                "entry": s.get("entry", s.get("pullback_entry")),
                "pullback_entry": s.get("pullback_entry"),
                "stop_loss": s.get("stop_loss"),
                "target_2r": s.get("target_2r"),
                "tp1": s.get("tp1", s.get("target_2r")),
                "tp2": s.get("tp2", s.get("target_3r")),
                "bar_status": s.get("bar_status"),
                "asset_class": s.get("asset_class"),
                "grade": s.get("grade"),
                "daily_trend": s.get("daily_trend"),
                "h4_trend": s.get("h4_trend"),
                "in_mid_range": s.get("in_mid_range"),
                "grade_reasons": s.get("grade_reasons"),
                "regime": s.get("regime"),
            }
    elif queued_ids:
        log(f"Webhook: NOT sent ({(state.get('last_delivery_error') or {}).get('error')})")
        delivered = False

    state["version"] = 1
    state["last_scan_utc"] = iso(now)
    state["position_health"] = health
    state["last_scan"] = {
        "btc_regime": regime.get("regime"),
        "btc_vs_sma20_pct": regime.get("btc_vs_sma20_pct"),
        "crypto_evaluated": len(crypto_rows),
        "stocks_status": stock_status,
        "stocks_evaluated": len(stock_rows),
        "triggered": [s["symbol"] for s in spikes],
        "held": held_symbols,
        "sent": sent,
        "failed": [] if delivered else [s["symbol"] for s in to_send],
        "spikes": [
            {
                "symbol": s["symbol"],
                "asset_class": s["asset_class"],
                "direction": s["direction"],
                "price": s["price"],
                "bar_status": s["bar_status"],
                "bar_time_utc": s["bar_time_utc"],
                "bar_return_pct": round(s["bar_return_pct"], 3),
                "vol_ratio": round(s["vol_ratio"], 3),
                "bar_usd_volume": round(s["bar_usd_volume"], 0),
                "atr": None if s.get("atr") is None else round(float(s["atr"]), 6),
                "atr_pct": None if s.get("atr_pct") is None else round(float(s["atr_pct"]), 3),
                "entry": s.get("entry", s["pullback_entry"]),
                "pullback_entry": s["pullback_entry"],
                "stop_loss": s["stop_loss"],
                "target_2r": s["target_2r"],
                "tp1": s.get("tp1", s["target_2r"]),
                "tp2": s.get("tp2", s.get("target_3r")),
                "grade": s.get("grade"),
                "daily_trend": s.get("daily_trend"),
                "h4_trend": s.get("h4_trend"),
                "in_mid_range": s.get("in_mid_range"),
                "grade_reasons": s.get("grade_reasons") or [],
                "regime": s.get("regime"),
                "conditions": {
                    "vol_ratio_ok": s["vol_ratio"] >= (args.min_crypto_ratio if s["asset_class"] == "crypto" else args.min_stock_ratio),
                    "abs_return_ok": abs(s["bar_return_pct"]) >= (CRYPTO_MIN_ABS_RET_PCT if s["asset_class"] == "crypto" else STOCK_MIN_ABS_RET_PCT),
                    "usd_volume_ok": (s["bar_usd_volume"] >= CRYPTO_MIN_USD_VOLUME) if s["asset_class"] == "crypto" else True,
                },
            }
            for s in spikes
        ],
        "measure_ok": bool(crypto_rows),
        "signal_count": len(spikes),
        "delivery": state.get("last_delivery_result"),
        "flash_crash_triggered": [h["symbol"] for h in flash_hits],
        "flash_crash_sent": flash_sent,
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
    for bucket in ("alerts", "flash_crash_alerts"):
        for sym in list((state.get(bucket) or {}).keys()):
            try:
                t = datetime.strptime(state[bucket][sym]["alerted_at_utc"], "%Y-%m-%dT%H:%M:%SZ")
                if t.replace(tzinfo=timezone.utc).timestamp() < cutoff:
                    del state[bucket][sym]
            except Exception:
                del state[bucket][sym]
    save_state(state)
    log(f"State updated: {STATE_PATH.name}")
    try:
        import trade_journal as tj
        journal = tj.build_journal(
            previous=tj.load_json(tj.JOURNAL_PATH, {}),
            state=state,
            portfolio=tj.load_json(tj.PORTFOLIO_PATH, {}),
            setups=tj.load_json(tj.SETUPS_PATH, {}),
            now=now,
            fetch_bars=True,
        )
        tj.dump_json(tj.JOURNAL_PATH, journal)
        log(
            "Trade journal | "
            f"taken={journal['stats']['taken_count']} skipped={journal['stats']['skipped_count']} "
            f"resolved={journal['stats']['resolved_count']}"
        )
    except Exception as exc:
        errors.append(f"trade journal: {exc}")
        print(f"WARN: trade journal failed ({exc})", file=sys.stderr)
    code = scan_exit_code(crypto_ok=bool(crypto_rows), delivered=delivered)
    if code == 3:
        print("ERROR: webhook delivery failed for an alert from this run", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())

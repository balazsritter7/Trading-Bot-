#!/usr/bin/env python3
"""Zero-token Daily + 4H market-regime and mid-range chop filter.

Deterministic, non-lookahead rules only. Uses completed Daily and 4H bars.
No API keys and no AI tokens. Missing timeframes degrade to WAIT instead of
crashing the scanner.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import requests

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HTTP_TIMEOUT_S = 8.0

EMA_FAST = 20
EMA_SLOW = 50
SLOPE_BARS = 3
RANGE_BARS = 20
SWING_BARS = 5
MID_RANGE_LOW = 0.30
MID_RANGE_HIGH = 0.70
DAILY_LOOKBACK_D = 120
H4_LOOKBACK_H = 4 * 80
HOUR_MS = 3600 * 1000
DAY_MS = 86400 * 1000
H4_MS = 4 * HOUR_MS

HttpGet = Callable[[str, float], bytes]
HttpPost = Callable[[str, dict, float], bytes]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def finite(value: object) -> Optional[float]:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def default_http_get(url: str, timeout: float) -> bytes:
    response = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "mio-regime-filter/1.0", "Accept": "application/json"},
    )
    response.raise_for_status()
    return response.content


def default_http_post(url: str, payload: dict, timeout: float) -> bytes:
    response = requests.post(
        url,
        json=payload,
        timeout=timeout,
        headers={"User-Agent": "mio-regime-filter/1.0", "Accept": "application/json"},
    )
    response.raise_for_status()
    return response.content


def normalize_bar(raw: dict) -> Optional[dict]:
    t = raw.get("t")
    try:
        t_ms = int(t)
    except (TypeError, ValueError):
        return None
    o = finite(raw.get("o") if raw.get("o") is not None else raw.get("open"))
    h = finite(raw.get("h") if raw.get("h") is not None else raw.get("high"))
    low = finite(raw.get("l") if raw.get("l") is not None else raw.get("low"))
    c = finite(raw.get("c") if raw.get("c") is not None else raw.get("close"))
    if None in (o, h, low, c) or min(o, h, low, c) <= 0:
        return None
    end = raw.get("T")
    try:
        t_end = int(end) if end is not None else t_ms
    except (TypeError, ValueError):
        t_end = t_ms
    vol = finite(raw.get("v") if raw.get("v") is not None else raw.get("volume")) or 0.0
    return {"t": t_ms, "T": t_end, "o": o, "h": h, "l": low, "c": c, "v": vol}


def completed_bars(bars: Sequence[dict], now_ms: int) -> List[dict]:
    out = []
    for raw in bars or []:
        bar = normalize_bar(raw) if "c" in raw or "close" in raw else None
        if bar is None:
            continue
        if int(bar["T"]) < int(now_ms):
            out.append(bar)
    out.sort(key=lambda row: row["t"])
    return out


def ema_series(values: Sequence[float], period: int) -> List[Optional[float]]:
    if period <= 0:
        return [None] * len(values)
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < period:
        return out
    seed = sum(values[:period]) / float(period)
    out[period - 1] = seed
    alpha = 2.0 / (period + 1.0)
    prev = seed
    for i in range(period, len(values)):
        prev = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def _swing_bias(bars: Sequence[dict]) -> str:
    if len(bars) < SWING_BARS * 2:
        return "FLAT"
    recent = bars[-SWING_BARS:]
    prior = bars[-SWING_BARS * 2 : -SWING_BARS]
    recent_high = max(b["h"] for b in recent)
    recent_low = min(b["l"] for b in recent)
    prior_high = max(b["h"] for b in prior)
    prior_low = min(b["l"] for b in prior)
    higher = recent_high > prior_high and recent_low >= prior_low
    lower = recent_high <= prior_high and recent_low < prior_low
    if higher and not lower:
        return "UP"
    if lower and not higher:
        return "DOWN"
    return "FLAT"


def classify_trend(bars: Sequence[dict]) -> Optional[str]:
    """Return UP / DOWN / RANGE from completed bars, or None if too short."""
    if len(bars) < EMA_FAST:
        return None
    closes = [float(b["c"]) for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW) if len(closes) >= EMA_SLOW else [None] * len(closes)
    fast_now = ema_fast[-1]
    if fast_now is None:
        return None
    slope_idx = max(EMA_FAST - 1, len(ema_fast) - 1 - SLOPE_BARS)
    fast_prev = ema_fast[slope_idx]
    if fast_prev is None:
        return None
    slope = fast_now - fast_prev
    close = closes[-1]
    slow_now = ema_slow[-1]
    swing = _swing_bias(bars)
    stacked_up = slow_now is None or fast_now > slow_now
    stacked_down = slow_now is None or fast_now < slow_now
    if close > fast_now and slope > 0 and stacked_up and swing != "DOWN":
        return "UP"
    if close < fast_now and slope < 0 and stacked_down and swing != "UP":
        return "DOWN"
    return "RANGE"


def range_position(bars: Sequence[dict], lookback: int = RANGE_BARS) -> Optional[dict]:
    if len(bars) < max(5, lookback):
        return None
    window = list(bars[-lookback:])
    high = max(b["h"] for b in window)
    low = min(b["l"] for b in window)
    close = float(window[-1]["c"])
    width = high - low
    pos = 0.5 if width <= 0 else (close - low) / width
    prior = window[:-1] or window
    prior_high = max(b["h"] for b in prior)
    prior_low = min(b["l"] for b in prior)
    breakout_up = close > prior_high
    breakout_down = close < prior_low
    in_mid = (MID_RANGE_LOW < pos < MID_RANGE_HIGH) and not breakout_up and not breakout_down
    return {
        "high": high,
        "low": low,
        "close": close,
        "pos": pos,
        "in_mid_range": in_mid,
        "breakout_up": breakout_up,
        "breakout_down": breakout_down,
        "near_high": pos >= MID_RANGE_HIGH or breakout_up,
        "near_low": pos <= MID_RANGE_LOW or breakout_down,
    }


def direction_side(direction: object) -> str:
    raw = str(direction or "").upper()
    if raw in {"DOWN", "SHORT", "SELL"}:
        return "SHORT"
    return "LONG"


def _aligned(side: str, trend: Optional[str]) -> bool:
    if side == "LONG":
        return trend == "UP"
    return trend == "DOWN"


def _counter(side: str, trend: Optional[str]) -> bool:
    if side == "LONG":
        return trend == "DOWN"
    return trend == "UP"


def grade_setup(
    direction: object,
    daily_bars: Optional[Sequence[dict]] = None,
    h4_bars: Optional[Sequence[dict]] = None,
    now_ms: Optional[int] = None,
) -> dict:
    """Assign PASS / WAIT / FAIL from Daily + 4H structure. Never looks ahead."""
    now_ms = int(now_ms if now_ms is not None else utc_now().timestamp() * 1000)
    side = direction_side(direction)
    daily = completed_bars(daily_bars or [], now_ms)
    h4 = completed_bars(h4_bars or [], now_ms)
    daily_trend = classify_trend(daily)
    h4_trend = classify_trend(h4)
    daily_range = range_position(daily) if daily else None
    h4_range = range_position(h4) if h4 else None
    daily_available = daily_trend is not None
    h4_available = h4_trend is not None
    in_mid_range = bool(
        (daily_range and daily_range["in_mid_range"]) or (h4_range and h4_range["in_mid_range"])
    )
    reasons: List[str] = []
    if daily_available:
        reasons.append(f"Daily: {daily_trend}")
    else:
        reasons.append("Daily: missing")
    if h4_available:
        reasons.append(f"4H: {h4_trend}")
    else:
        reasons.append("4H: missing")

    grade = "WAIT"
    if not daily_available or not h4_available:
        grade = "WAIT"
        reasons.append("Missing timeframe data")
        reasons.append("Hiányzó idősík")
    elif in_mid_range:
        grade = "FAIL"
        reasons.append("Mid-range chop")
        reasons.append("Sávközép / chop")
    elif _counter(side, daily_trend) and _counter(side, h4_trend):
        grade = "FAIL"
        reasons.append("Counter-trend vs Daily and 4H")
        reasons.append("Ellenirányú a Daily és 4H trenddel")
    else:
        clean_edge = False
        if side == "LONG":
            clean_edge = bool(
                daily_trend == "RANGE"
                and h4_trend == "UP"
                and h4_range
                and (h4_range["near_high"] or h4_range["breakout_up"])
            )
        else:
            clean_edge = bool(
                daily_trend == "RANGE"
                and h4_trend == "DOWN"
                and h4_range
                and (h4_range["near_low"] or h4_range["breakout_down"])
            )
        if (_aligned(side, daily_trend) and _aligned(side, h4_trend)) or clean_edge:
            grade = "PASS"
            if clean_edge:
                reasons.append("Clean range-edge breakout with aligned 4H")
                reasons.append("Tiszta sávszéli kitörés, 4H igazolt")
            else:
                reasons.append("Daily and 4H aligned")
                reasons.append("Daily és 4H egy irányba mutat")
        else:
            grade = "WAIT"
            if daily_trend != h4_trend:
                reasons.append("Daily vs 4H conflict")
                reasons.append("Daily és 4H ellentétes")
            else:
                reasons.append("Borderline setup")
                reasons.append("Határeset")

    regime = "MIXED"
    if daily_available and h4_available:
        if _aligned(side, daily_trend) and _aligned(side, h4_trend):
            regime = "ALIGNED"
        elif _counter(side, daily_trend) and _counter(side, h4_trend):
            regime = "COUNTER_TREND"
        elif daily_trend == "RANGE" or h4_trend == "RANGE":
            regime = "MIXED"
        else:
            regime = "MIXED"

    return {
        "grade": grade,
        "daily_trend": daily_trend or "UNKNOWN",
        "h4_trend": h4_trend or "UNKNOWN",
        "in_mid_range": in_mid_range,
        "grade_reasons": reasons,
        "regime": regime,
        "daily_available": daily_available,
        "h4_available": h4_available,
        "daily_range_pos": None if not daily_range else round(float(daily_range["pos"]), 4),
        "h4_range_pos": None if not h4_range else round(float(h4_range["pos"]), 4),
        "side": side,
    }


def resample_ohlcv(bars: Sequence[dict], bucket_ms: int) -> List[dict]:
    buckets: Dict[int, dict] = {}
    order: List[int] = []
    for raw in bars:
        bar = normalize_bar(raw)
        if bar is None:
            continue
        start = int(bar["t"]) - (int(bar["t"]) % int(bucket_ms))
        current = buckets.get(start)
        if current is None:
            buckets[start] = {
                "t": start,
                "T": start + int(bucket_ms) - 1,
                "o": bar["o"],
                "h": bar["h"],
                "l": bar["l"],
                "c": bar["c"],
                "v": bar["v"],
            }
            order.append(start)
            continue
        current["h"] = max(current["h"], bar["h"])
        current["l"] = min(current["l"], bar["l"])
        current["c"] = bar["c"]
        current["v"] += bar["v"]
    return [buckets[key] for key in order]


def fetch_hl_candles(
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    http_post: Optional[HttpPost] = None,
    client=None,
) -> List[dict]:
    if client is not None and hasattr(client, "candles"):
        return list(client.candles(symbol, interval, start_ms, end_ms) or [])
    poster = http_post or default_http_post
    raw = poster(
        HL_INFO_URL,
        {"type": "candleSnapshot", "req": {"coin": symbol, "interval": interval, "startTime": start_ms, "endTime": end_ms}},
        HTTP_TIMEOUT_S,
    )
    payload = json.loads(raw.decode("utf-8"))
    bars = []
    for row in payload or []:
        bar = normalize_bar(
            {
                "t": row.get("t"),
                "T": row.get("T"),
                "o": row.get("o"),
                "h": row.get("h"),
                "l": row.get("l"),
                "c": row.get("c"),
                "v": row.get("v"),
            }
        )
        if bar:
            bars.append(bar)
    bars.sort(key=lambda item: item["t"])
    return bars


def fetch_yahoo_chart(
    symbol: str,
    interval: str,
    range_: str,
    http_get: Optional[HttpGet] = None,
) -> List[dict]:
    getter = http_get or default_http_get
    url = f"{YAHOO_CHART_URL.format(symbol=symbol)}?interval={interval}&range={range_}"
    payload = json.loads(getter(url, HTTP_TIMEOUT_S).decode("utf-8"))
    result = ((payload.get("chart") or {}).get("result") or [None])[0] or {}
    stamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0] or {}
    bars = []
    step = DAY_MS if interval.endswith("d") else HOUR_MS
    for i, ts in enumerate(stamps):
        try:
            t_ms = int(ts) * 1000
        except (TypeError, ValueError):
            continue
        bar = normalize_bar(
            {
                "t": t_ms,
                "T": t_ms + step - 1,
                "o": (quote.get("open") or [None])[i] if i < len(quote.get("open") or []) else None,
                "h": (quote.get("high") or [None])[i] if i < len(quote.get("high") or []) else None,
                "l": (quote.get("low") or [None])[i] if i < len(quote.get("low") or []) else None,
                "c": (quote.get("close") or [None])[i] if i < len(quote.get("close") or []) else None,
                "v": (quote.get("volume") or [None])[i] if i < len(quote.get("volume") or []) else 0.0,
            }
        )
        if bar:
            bars.append(bar)
    bars.sort(key=lambda item: item["t"])
    return bars


def fetch_htf_bars(
    symbol: str,
    asset_class: str,
    now_ms: Optional[int] = None,
    http_get: Optional[HttpGet] = None,
    http_post: Optional[HttpPost] = None,
    hl_client=None,
) -> Tuple[List[dict], List[dict], List[str]]:
    """Fetch Daily and 4H bars. Missing series return [] plus an error note."""
    now_ms = int(now_ms if now_ms is not None else utc_now().timestamp() * 1000)
    errors: List[str] = []
    daily: List[dict] = []
    h4: List[dict] = []
    asset = (asset_class or "").lower()
    try:
        if asset == "crypto":
            daily = fetch_hl_candles(
                symbol, "1d", now_ms - DAILY_LOOKBACK_D * DAY_MS, now_ms, http_post=http_post, client=hl_client
            )
        else:
            daily = fetch_yahoo_chart(symbol, "1d", "6mo", http_get=http_get)
    except Exception as exc:
        errors.append(f"{symbol} daily: {exc}")
        daily = []
    try:
        if asset == "crypto":
            h4 = fetch_hl_candles(
                symbol, "4h", now_ms - H4_LOOKBACK_H * HOUR_MS, now_ms, http_post=http_post, client=hl_client
            )
        else:
            hourly = fetch_yahoo_chart(symbol, "1h", "60d", http_get=http_get)
            h4 = resample_ohlcv(hourly, H4_MS)
    except Exception as exc:
        errors.append(f"{symbol} 4h: {exc}")
        h4 = []
    return daily, h4, errors


def annotate_spike(
    spike: dict,
    now_ms: Optional[int] = None,
    daily_bars: Optional[Sequence[dict]] = None,
    h4_bars: Optional[Sequence[dict]] = None,
    fetch: bool = True,
    http_get: Optional[HttpGet] = None,
    http_post: Optional[HttpPost] = None,
    hl_client=None,
) -> dict:
    row = dict(spike)
    errors: List[str] = []
    daily = list(daily_bars or [])
    h4 = list(h4_bars or [])
    if fetch and (not daily or not h4):
        fetched_daily, fetched_h4, errors = fetch_htf_bars(
            str(row.get("symbol") or ""),
            str(row.get("asset_class") or "crypto"),
            now_ms=now_ms,
            http_get=http_get,
            http_post=http_post,
            hl_client=hl_client,
        )
        daily = daily or fetched_daily
        h4 = h4 or fetched_h4
    graded = grade_setup(row.get("direction"), daily, h4, now_ms=now_ms)
    row.update(
        {
            "grade": graded["grade"],
            "daily_trend": graded["daily_trend"],
            "h4_trend": graded["h4_trend"],
            "in_mid_range": graded["in_mid_range"],
            "grade_reasons": graded["grade_reasons"],
            "regime": graded["regime"],
        }
    )
    if errors:
        row["grade_errors"] = errors[:4]
    return row


def annotate_spikes(
    spikes: Iterable[dict],
    now_ms: Optional[int] = None,
    fetch: bool = True,
    http_get: Optional[HttpGet] = None,
    http_post: Optional[HttpPost] = None,
    hl_client=None,
    bars_by_symbol: Optional[Dict[str, dict]] = None,
) -> List[dict]:
    out = []
    cache: Dict[str, Tuple[List[dict], List[dict]]] = {}
    for spike in spikes:
        symbol = str(spike.get("symbol") or "")
        preset = (bars_by_symbol or {}).get(symbol) or {}
        daily = preset.get("daily")
        h4 = preset.get("h4")
        if daily is None or h4 is None:
            if symbol in cache:
                daily, h4 = cache[symbol]
            elif fetch:
                daily, h4, _errs = fetch_htf_bars(
                    symbol,
                    str(spike.get("asset_class") or "crypto"),
                    now_ms=now_ms,
                    http_get=http_get,
                    http_post=http_post,
                    hl_client=hl_client,
                )
                cache[symbol] = (daily, h4)
            else:
                daily, h4 = daily or [], h4 or []
        try:
            out.append(
                annotate_spike(
                    spike,
                    now_ms=now_ms,
                    daily_bars=daily,
                    h4_bars=h4,
                    fetch=False,
                )
            )
        except Exception:
            fallback = dict(spike)
            fallback.update(
                {
                    "grade": "WAIT",
                    "daily_trend": "UNKNOWN",
                    "h4_trend": "UNKNOWN",
                    "in_mid_range": False,
                    "grade_reasons": ["Regime filter fallback", "Szűrő tartalék: WAIT"],
                    "regime": "MIXED",
                }
            )
            out.append(fallback)
    return out


GRADE_FIELDS = (
    "grade",
    "daily_trend",
    "h4_trend",
    "in_mid_range",
    "grade_reasons",
    "regime",
)


def copy_grade_fields(target: dict, source: dict) -> dict:
    for key in GRADE_FIELDS:
        if key in source and source.get(key) is not None:
            target[key] = source.get(key)
    return target

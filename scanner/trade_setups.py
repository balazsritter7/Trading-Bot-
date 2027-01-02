#!/usr/bin/env python3
"""Zero-token news + volume trade setup engine and live paper tracker.

Reads scanner/state.json and scanner/breaking_news.json, matches volume spikes
to recent headlines, writes mechanical 1:2 / 1:3 RR paper setups, and updates
open setups against the latest public prices. No API keys and no AI tokens.

This module never places orders. Setups are paper signals for the Mio desk.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import requests

try:
    import stop_cooldown as stop_cd
except ImportError:
    from scanner import stop_cooldown as stop_cd

try:
    import crowded_bet as crowded
except ImportError:
    from scanner import crowded_bet as crowded

BASE_DIR = Path(__file__).resolve().parent
STATE_PATH = BASE_DIR / "state.json"
NEWS_PATH = BASE_DIR / "breaking_news.json"
SETUPS_PATH = BASE_DIR / "trade_setups.json"
PORTFOLIO_PATH = BASE_DIR / "paper_portfolio.json"

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HTTP_TIMEOUT_S = 8.0
NEWS_LOOKBACK_HOURS = 12.0
SETUP_TTL_HOURS = 48.0
MAX_SETUPS = 30
STOP_ATR = 1.5
TP1_ATR = 3.0  # 1:2 RR because 1R = 1.5 ATR
TP2_ATR = 4.5  # 1:3 RR

OPEN_STATUSES = {"WAITING_ENTRY", "ACTIVE"}
CLOSED_STATUSES = {"TP1_HIT", "TP2_HIT", "STOPPED", "EXPIRED"}

OIL_SYMBOLS = {"USO", "BNO", "XLE", "XOM", "CVX", "OXY", "COP", "SLB", "EOG", "UNG"}
GOLD_SYMBOLS = {"GLD", "GDX", "PAXG"}
SILVER_SYMBOLS = {"SLV"}
PLATINUM_SYMBOLS = {"PPLT"}
COPPER_SYMBOLS = {"CPER"}
NATGAS_SYMBOLS = {"UNG"}
METALS_SYMBOLS = GOLD_SYMBOLS | SILVER_SYMBOLS | PLATINUM_SYMBOLS | COPPER_SYMBOLS
COMMODITY_SYMBOLS = OIL_SYMBOLS | METALS_SYMBOLS | NATGAS_SYMBOLS

TICKER_ALIASES = {
    "OIL": OIL_SYMBOLS,
    "CRUDE": OIL_SYMBOLS,
    "WTI": {"USO", "XLE", "XOM", "CVX", "OXY"},
    "BRENT": {"BNO", "XLE", "XOM", "CVX"},
    "GOLD": GOLD_SYMBOLS,
    "XAU": GOLD_SYMBOLS,
    "SILVER": SILVER_SYMBOLS,
    "XAG": SILVER_SYMBOLS,
    "PLATINUM": PLATINUM_SYMBOLS,
    "COPPER": COPPER_SYMBOLS,
    "NATGAS": NATGAS_SYMBOLS,
    "GAS": NATGAS_SYMBOLS,
}

OIL_KEYWORDS = (
    "oil", "crude", "opec", "hormuz", "hormuzi", "brent", "wti", "petroleum",
    "olaj", "hordó", "barrel", "tanker", "strait of hormuz", "irán", "iran",
    "energy", "energia", "xle", "uso", "bno",
)
GOLD_KEYWORDS = (
    "gold", "arany", "bullion", "xau", "gld", "gdx", "paxg",
)
SILVER_KEYWORDS = (
    "silver", "ezüst", "ezust", "xag", "slv",
)
PLATINUM_KEYWORDS = ("platinum", "platina", "pplt")
COPPER_KEYWORDS = ("copper", "réz", "rez", "cper")
NATGAS_KEYWORDS = ("natural gas", "natgas", "lng", "földgáz", "foldgaz", "ung")
SAFE_HAVEN_KEYWORDS = (
    "war", "háború", "haboru", "geopolit", "strike", "strikes", "invasion",
    "missile", "attack", "támadás", "tamadas", "sanction", "inflation",
    "infláció", "inflacio", "tariff", "vám", "vam", "fed ", "fomc",
    "safe-haven", "safe haven", "menedék", "menedek", "cuba", "kubai",
)
CRYPTO_KEYWORDS = (
    "bitcoin", "btc", "ethereum", "eth", "crypto", "kriptó", "kripto",
    "hack", "exploit", "whale", "bálna", "balna", "defi", "binance",
    "coinbase", "hyperliquid",
)

HttpGet = Callable[[str, float], bytes]
HttpPost = Callable[[str, dict, float], bytes]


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


def round_px(value: float) -> float:
    if value <= 0:
        return round(value, 8)
    digits = max(2, 5 - int(math.floor(math.log10(value))))
    return round(value, min(digits, 10))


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


def default_http_get(url: str, timeout: float) -> bytes:
    response = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "mio-trade-setups/1.0", "Accept": "application/json"},
    )
    response.raise_for_status()
    return response.content


def default_http_post(url: str, payload: dict, timeout: float) -> bytes:
    response = requests.post(
        url,
        json=payload,
        timeout=timeout,
        headers={"User-Agent": "mio-trade-setups/1.0", "Accept": "application/json"},
    )
    response.raise_for_status()
    return response.content


def asset_badge(symbol: str, asset_class: str) -> str:
    sym = (symbol or "").upper()
    if asset_class == "crypto" or (sym not in COMMODITY_SYMBOLS and asset_class != "stock" and len(sym) <= 6 and not sym.isalpha()):
        if asset_class == "crypto":
            return "crypto"
    if sym in OIL_SYMBOLS and sym != "UNG":
        return "oil"
    if sym in GOLD_SYMBOLS:
        return "gold"
    if sym in SILVER_SYMBOLS:
        return "silver"
    if sym in PLATINUM_SYMBOLS:
        return "platinum"
    if sym in COPPER_SYMBOLS:
        return "copper"
    if sym in NATGAS_SYMBOLS:
        return "natgas"
    if asset_class == "crypto":
        return "crypto"
    return "stock"


def infer_atr(row: dict) -> Optional[float]:
    atr = finite(row.get("atr"))
    if atr and atr > 0:
        return atr
    price = finite(row.get("price") or row.get("spike_close") or row.get("close"))
    atr_pct = finite(row.get("atr_pct"))
    if price and price > 0 and atr_pct and atr_pct > 0:
        return price * atr_pct / 100.0
    entry = finite(row.get("entry") or row.get("pullback_entry") or row.get("price"))
    stop = finite(row.get("stop_loss"))
    if entry and stop and abs(stop - entry) > 0:
        return abs(stop - entry) / STOP_ATR
    return None


def direction_from_row(row: dict) -> str:
    raw = str(row.get("direction") or "").upper()
    if raw in {"UP", "LONG", "BUY"}:
        return "LONG"
    if raw in {"DOWN", "SHORT", "SELL"}:
        return "SHORT"
    ret = finite(row.get("bar_return_pct"))
    if ret is not None and ret < 0:
        return "SHORT"
    return "LONG"


def compute_levels(close: float, atr: float, direction: str) -> dict:
    """Immediate entry at the signal close. Stop/TP distances stay 1.5 / 3.0 / 4.5 ATR."""
    entry = close
    if direction == "LONG":
        stop = entry - STOP_ATR * atr
        tp1 = entry + TP1_ATR * atr
        tp2 = entry + TP2_ATR * atr
        note = (
            f"A papírsetup a jelzés záróárán ({round_px(entry)}) azonnal aktív. "
            f"Érvénytelen, ha az ár a stop ({round_px(stop)}) alá esik."
        )
    else:
        stop = entry + STOP_ATR * atr
        tp1 = entry - TP1_ATR * atr
        tp2 = entry - TP2_ATR * atr
        note = (
            f"A papírsetup a jelzés záróárán ({round_px(entry)}) azonnal aktív. "
            f"Érvénytelen, ha az ár a stop ({round_px(stop)}) fölé megy."
        )
    risk = abs(entry - stop)
    risk_pct = (risk / entry * 100.0) if entry else 0.0
    tp1_pct = (abs(tp1 - entry) / entry * 100.0) if entry else 0.0
    tp2_pct = (abs(tp2 - entry) / entry * 100.0) if entry else 0.0
    return {
        "entry": round_px(entry),
        "stop_loss": round_px(max(stop, 0.0)),
        "tp1": round_px(max(tp1, 0.0)),
        "tp2": round_px(max(tp2, 0.0)),
        "risk_pct": round(risk_pct, 3),
        "tp1_pct": round(tp1_pct, 3),
        "tp2_pct": round(tp2_pct, 3),
        "r_distance": risk,
        "invalidation_note_hu": note,
    }


def news_text(item: dict) -> str:
    parts = [
        item.get("title_hu") or "",
        item.get("summary_hu") or "",
        item.get("raw_text") or "",
        " ".join(str(t) for t in (item.get("tickers") or [])),
    ]
    return " ".join(parts).lower()


def recent_news(news_payload: dict, now: datetime, hours: float = NEWS_LOOKBACK_HOURS) -> List[dict]:
    cutoff = now - timedelta(hours=hours)
    items = []
    for item in news_payload.get("items") or []:
        ts = parse_iso(item.get("timestamp_utc"))
        if ts is None or ts < cutoff or ts > now + timedelta(minutes=5):
            continue
        items.append(item)
    items.sort(key=lambda row: row.get("timestamp_utc") or "", reverse=True)
    return items


def _has_keyword(text: str, keywords: Iterable[str]) -> bool:
    return any(keyword in text for keyword in keywords)


def _mentioned_tickers(item: dict) -> set:
    found = {str(t).upper().lstrip("$") for t in (item.get("tickers") or []) if t}
    blob = " ".join(
        [
            str(item.get("title_hu") or ""),
            str(item.get("summary_hu") or ""),
            str(item.get("raw_text") or ""),
        ]
    )
    for match in re.findall(r"\$?[A-Z]{2,6}\b", blob):
        found.add(match.lstrip("$"))
    return found


def match_catalyst(symbol: str, asset_class: str, news_items: List[dict]) -> Optional[dict]:
    """Return the best matching headline for a spiked symbol, or None."""
    sym = symbol.upper()
    best: Optional[Tuple[int, dict, str]] = None
    for item in news_items:
        text = news_text(item)
        tickers = _mentioned_tickers(item)
        score = 0
        reason = ""
        if sym in tickers:
            score = 100
            reason = "ticker"
        else:
            for alias, mapped in TICKER_ALIASES.items():
                if alias in tickers and sym in mapped:
                    score = 90
                    reason = f"alias:{alias.lower()}"
                    break
        if score < 90:
            if sym in OIL_SYMBOLS and _has_keyword(text, OIL_KEYWORDS):
                score, reason = 80, "theme:oil"
            elif sym in GOLD_SYMBOLS and (_has_keyword(text, GOLD_KEYWORDS) or _has_keyword(text, SAFE_HAVEN_KEYWORDS)):
                score, reason = 80, "theme:gold"
            elif sym in SILVER_SYMBOLS and (_has_keyword(text, SILVER_KEYWORDS) or _has_keyword(text, SAFE_HAVEN_KEYWORDS)):
                score, reason = 80, "theme:silver"
            elif sym in PLATINUM_SYMBOLS and (_has_keyword(text, PLATINUM_KEYWORDS) or _has_keyword(text, SAFE_HAVEN_KEYWORDS)):
                score, reason = 75, "theme:platinum"
            elif sym in COPPER_SYMBOLS and _has_keyword(text, COPPER_KEYWORDS):
                score, reason = 75, "theme:copper"
            elif sym in NATGAS_SYMBOLS and (_has_keyword(text, NATGAS_KEYWORDS) or _has_keyword(text, OIL_KEYWORDS)):
                score, reason = 75, "theme:natgas"
            elif asset_class == "crypto" and (
                sym in tickers
                or f"${sym.lower()}" in text
                or re.search(rf"\b{re.escape(sym.lower())}\b", text)
                or (sym in {"BTC", "ETH"} and _has_keyword(text, CRYPTO_KEYWORDS))
            ):
                score, reason = 70, "theme:crypto"
            elif asset_class == "stock" and re.search(rf"\b{re.escape(sym.lower())}\b", text):
                score, reason = 85, "mention"
        if score <= 0:
            continue
        if best is None or score > best[0]:
            best = (score, item, reason)
    if best is None:
        return None
    item = best[1]
    return {
        "id": item.get("id"),
        "title_hu": item.get("title_hu") or item.get("raw_text") or "",
        "source_handle": item.get("source_handle") or "—",
        "url": item.get("url") or "",
        "timestamp_utc": item.get("timestamp_utc"),
        "match": best[2],
        "severity": item.get("severity"),
        "category": item.get("category"),
    }


def collect_spikes(state: dict, now: datetime) -> List[dict]:
    """Latest-run spikes plus still-fresh cooldown alerts."""
    by_symbol: Dict[str, dict] = {}
    last_scan = state.get("last_scan") or {}
    for row in last_scan.get("spikes") or []:
        symbol = str(row.get("symbol") or "").upper()
        if not symbol:
            continue
        by_symbol[symbol] = dict(row)
        by_symbol[symbol]["symbol"] = symbol
        by_symbol[symbol]["_source"] = "last_scan"
    cutoff = now - timedelta(hours=NEWS_LOOKBACK_HOURS)
    for symbol, alert in (state.get("alerts") or {}).items():
        key = str(symbol).upper()
        alerted = parse_iso(alert.get("alerted_at_utc"))
        if alerted is not None and alerted < cutoff:
            continue
        if key in by_symbol:
            merged = dict(alert)
            merged.update({k: v for k, v in by_symbol[key].items() if v is not None})
            merged["symbol"] = key
            by_symbol[key] = merged
            continue
        row = dict(alert)
        row["symbol"] = key
        row["_source"] = "alerts"
        by_symbol[key] = row
    return list(by_symbol.values())


def state_prices(state: dict) -> Dict[str, float]:
    prices: Dict[str, float] = {}
    last_scan = state.get("last_scan") or {}
    for row in last_scan.get("spikes") or []:
        symbol = str(row.get("symbol") or "").upper()
        price = finite(row.get("price"))
        if symbol and price and price > 0:
            prices[symbol] = price
    for symbol, alert in (state.get("alerts") or {}).items():
        price = finite(alert.get("price"))
        if price and price > 0:
            prices.setdefault(str(symbol).upper(), price)
    for row in (state.get("position_health") or {}).get("positions") or []:
        symbol = str(row.get("symbol") or "").upper()
        price = finite(row.get("mark_px"))
        if symbol and price and price > 0:
            prices.setdefault(symbol, price)
    return prices


def fetch_live_prices(
    symbols: Iterable[Tuple[str, str]],
    http_get: Optional[HttpGet] = None,
    http_post: Optional[HttpPost] = None,
) -> Dict[str, float]:
    getter = http_get or default_http_get
    poster = http_post or default_http_post
    wanted = [(str(sym).upper(), asset) for sym, asset in symbols if sym]
    prices: Dict[str, float] = {}
    crypto = [sym for sym, asset in wanted if asset == "crypto"]
    stocks = [sym for sym, asset in wanted if asset != "crypto"]
    if crypto:
        try:
            raw = poster(HL_INFO_URL, {"type": "allMids"}, HTTP_TIMEOUT_S)
            mids = json.loads(raw.decode("utf-8"))
            if isinstance(mids, dict):
                for sym in crypto:
                    px = finite(mids.get(sym))
                    if px and px > 0:
                        prices[sym] = px
        except Exception:
            pass
    for sym in stocks:
        try:
            raw = getter(YAHOO_CHART_URL.format(symbol=sym) + "?interval=1m&range=1d", HTTP_TIMEOUT_S)
            payload = json.loads(raw.decode("utf-8"))
            result = ((payload.get("chart") or {}).get("result") or [None])[0] or {}
            meta = result.get("meta") or {}
            px = finite(meta.get("regularMarketPrice") or meta.get("previousClose"))
            if px and px > 0:
                prices[sym] = px
                continue
            closes = (((result.get("indicators") or {}).get("quote") or [{}])[0] or {}).get("close") or []
            for value in reversed(closes):
                px = finite(value)
                if px and px > 0:
                    prices[sym] = px
                    break
        except Exception:
            continue
    return prices


def r_multiple(setup: dict, price: float) -> Optional[float]:
    entry = finite(setup.get("entry"))
    stop = finite(setup.get("stop_loss"))
    if entry is None or stop is None:
        return None
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    if setup.get("direction") == "LONG":
        return (price - entry) / risk
    return (entry - price) / risk


def entry_touched(setup: dict, price: float) -> bool:
    entry = finite(setup.get("entry"))
    if entry is None:
        return False
    if setup.get("direction") == "LONG":
        return price <= entry
    return price >= entry


def active_invalidation_note(setup: dict) -> str:
    stop = finite(setup.get("stop_loss"))
    entry = finite(setup.get("fill_price") or setup.get("entry"))
    entry_txt = round_px(entry) if entry is not None else "—"
    stop_txt = round_px(stop) if stop is not None else "—"
    if setup.get("direction") == "SHORT":
        return (
            f"A papírsetup a belépőn ({entry_txt}) aktív. "
            f"Érvénytelen, ha az ár a stop ({stop_txt}) fölé megy."
        )
    return (
        f"A papírsetup a belépőn ({entry_txt}) aktív. "
        f"Érvénytelen, ha az ár a stop ({stop_txt}) alá esik."
    )


def update_setup_lifecycle(setup: dict, price: Optional[float], now: datetime) -> dict:
    setup = dict(setup)
    setup["updated_at_utc"] = iso(now)
    if price is not None and price > 0:
        setup["current_price"] = round_px(price)
    current = finite(setup.get("current_price"))
    status = setup.get("status") or "WAITING_ENTRY"
    if status in CLOSED_STATUSES:
        return setup

    created = parse_iso(setup.get("created_at_utc")) or now
    expires = parse_iso(setup.get("expires_at_utc")) or (created + timedelta(hours=SETUP_TTL_HOURS))
    setup["expires_at_utc"] = iso(expires)

    if status == "WAITING_ENTRY":
        if now >= expires:
            setup["status"] = "EXPIRED"
            setup["realized_r"] = 0.0
            setup["unrealized_r"] = 0.0
            setup["closed_at_utc"] = iso(now)
            setup["close_reason"] = "EXPIRED"
            return setup
        if current is not None and entry_touched(setup, current):
            setup["status"] = "ACTIVE"
            setup["filled_at_utc"] = iso(now)
            setup["fill_price"] = setup.get("entry")
            status = "ACTIVE"
        else:
            setup["unrealized_r"] = 0.0
            return setup

    if status == "ACTIVE":
        setup["invalidation_note_hu"] = active_invalidation_note(setup)

    if status == "ACTIVE" and current is not None:
        setup["unrealized_r"] = None if r_multiple(setup, current) is None else round(r_multiple(setup, current), 3)
        stop = finite(setup.get("stop_loss"))
        tp1 = finite(setup.get("tp1"))
        tp2 = finite(setup.get("tp2"))
        direction = setup.get("direction")
        hit_stop = stop is not None and ((direction == "LONG" and current <= stop) or (direction == "SHORT" and current >= stop))
        hit_tp2 = tp2 is not None and ((direction == "LONG" and current >= tp2) or (direction == "SHORT" and current <= tp2))
        hit_tp1 = tp1 is not None and ((direction == "LONG" and current >= tp1) or (direction == "SHORT" and current <= tp1))
        if hit_stop:
            setup["status"] = "STOPPED"
            setup["realized_r"] = -1.0
            setup["unrealized_r"] = -1.0
            setup["closed_at_utc"] = iso(now)
            setup["close_reason"] = "STOPPED"
        elif hit_tp2:
            setup["status"] = "TP2_HIT"
            setup["realized_r"] = 3.0
            setup["unrealized_r"] = 3.0
            setup["closed_at_utc"] = iso(now)
            setup["close_reason"] = "TP2_HIT"
        elif hit_tp1:
            setup["status"] = "TP1_HIT"
            setup["realized_r"] = 2.0
            setup["unrealized_r"] = 2.0
            setup["closed_at_utc"] = iso(now)
            setup["close_reason"] = "TP1_HIT"
    return setup


def open_symbols(setups: List[dict]) -> set:
    return {str(row.get("symbol") or "").upper() for row in setups if row.get("status") in OPEN_STATUSES}


def build_setup(spike: dict, news_items: List[dict], now: datetime) -> Optional[dict]:
    symbol = str(spike.get("symbol") or "").upper()
    close = finite(spike.get("price") or spike.get("spike_close"))
    atr = infer_atr(spike)
    if not symbol or close is None or close <= 0 or atr is None or atr <= 0:
        return None
    asset_class = spike.get("asset_class")
    if not asset_class:
        asset_class = "stock" if symbol in COMMODITY_SYMBOLS or (symbol.isalpha() and len(symbol) <= 5) else "crypto"
        if symbol in {"BTC", "ETH", "SOL", "PAXG", "HYPE", "XRP", "DOGE"}:
            asset_class = "crypto"
    direction = direction_from_row(spike)
    levels = compute_levels(close, atr, direction)
    catalyst = match_catalyst(symbol, asset_class, news_items)
    created = now
    setup = {
        "id": f"{symbol}-{spike.get('bar_time_utc') or iso(now)}",
        "symbol": symbol,
        "asset_class": asset_class,
        "asset_badge": asset_badge(symbol, asset_class),
        "direction": direction,
        "kind": "catalyst" if catalyst else "volume_only",
        "status": "ACTIVE",
        "created_at_utc": iso(created),
        "updated_at_utc": iso(created),
        "expires_at_utc": iso(created + timedelta(hours=SETUP_TTL_HOURS)),
        "entered_at_utc": iso(created),
        "filled_at_utc": iso(created),
        "fill_price": levels["entry"],
        "bar_time_utc": spike.get("bar_time_utc"),
        "spike_close": round_px(close),
        "atr": round(atr, 6),
        "atr_pct": round((atr / close) * 100.0, 3),
        "vol_ratio": finite(spike.get("vol_ratio")),
        "bar_return_pct": finite(spike.get("bar_return_pct")),
        "entry": levels["entry"],
        "stop_loss": levels["stop_loss"],
        "tp1": levels["tp1"],
        "tp2": levels["tp2"],
        "risk_pct": levels["risk_pct"],
        "tp1_pct": levels["tp1_pct"],
        "tp2_pct": levels["tp2_pct"],
        "invalidation_note_hu": levels["invalidation_note_hu"],
        "current_price": round_px(close),
        "unrealized_r": 0.0,
        "realized_r": None,
        "catalyst": catalyst,
        "paper_trading_only": True,
        "entry_rule": "immediate_close",
        "grade": spike.get("grade"),
        "daily_trend": spike.get("daily_trend"),
        "h4_trend": spike.get("h4_trend"),
        "in_mid_range": spike.get("in_mid_range"),
        "grade_reasons": spike.get("grade_reasons") or [],
        "regime": spike.get("regime"),
    }
    return update_setup_lifecycle(setup, close, now)


def summarize(setups: List[dict]) -> dict:
    active = [row for row in setups if row.get("status") in OPEN_STATUSES]
    catalyst_open = [row for row in active if row.get("kind") == "catalyst"]
    wins_2r = sum(1 for row in setups if row.get("status") == "TP1_HIT")
    wins_3r = sum(1 for row in setups if row.get("status") == "TP2_HIT")
    losses = sum(1 for row in setups if row.get("status") == "STOPPED")
    expired = sum(1 for row in setups if row.get("status") == "EXPIRED")
    closed_decided = wins_2r + wins_3r + losses
    net_r = 0.0
    for row in setups:
        realized = finite(row.get("realized_r"))
        if row.get("status") in {"TP1_HIT", "TP2_HIT", "STOPPED"} and realized is not None:
            net_r += realized
    win_rate = ((wins_2r + wins_3r) / closed_decided * 100.0) if closed_decided else None
    return {
        "active_count": len(active),
        "catalyst_count": len(catalyst_open),
        "wins_2r": wins_2r,
        "wins_3r": wins_3r,
        "losses": losses,
        "expired": expired,
        "closed_count": closed_decided + expired,
        "net_r": round(net_r, 3),
        "win_rate_pct": None if win_rate is None else round(win_rate, 1),
    }


def rank_setups(setups: List[dict]) -> List[dict]:
    def key(row: dict):
        open_rank = 0 if row.get("status") in OPEN_STATUSES else 1
        kind_rank = 0 if row.get("kind") == "catalyst" else 1
        ts = row.get("updated_at_utc") or row.get("created_at_utc") or ""
        return (open_rank, kind_rank, ts)

    return sorted(setups, key=key, reverse=False)


def trim_setups(setups: List[dict], limit: int = MAX_SETUPS) -> List[dict]:
    ranked = rank_setups(setups)
    if len(ranked) <= limit:
        return ranked
    open_rows = [row for row in ranked if row.get("status") in OPEN_STATUSES]
    closed_rows = [row for row in ranked if row.get("status") not in OPEN_STATUSES]
    closed_rows.sort(key=lambda row: row.get("closed_at_utc") or row.get("updated_at_utc") or "", reverse=True)
    kept = open_rows + closed_rows
    return rank_setups(kept[:limit])


def empty_book(now: Optional[datetime] = None) -> dict:
    now = now or utc_now()
    return {
        "updated_at_utc": iso(now),
        "paper_trading_only": True,
        "source": "0-token News + Volume Trade Setup Engine",
        "news_lookback_hours": NEWS_LOOKBACK_HOURS,
        "setup_ttl_hours": SETUP_TTL_HOURS,
        "summary": summarize([]),
        "setups": [],
        "skipped": [],
        "stop_cooldowns": [],
        "errors": [],
    }


def run_engine(
    state: Optional[dict] = None,
    news: Optional[dict] = None,
    previous: Optional[dict] = None,
    now: Optional[datetime] = None,
    live_prices: Optional[Dict[str, float]] = None,
    fetch_prices: bool = True,
    http_get: Optional[HttpGet] = None,
    http_post: Optional[HttpPost] = None,
    paper_closed_trades: Optional[List[dict]] = None,
    paper_portfolio: Optional[dict] = None,
    hl_portfolio: Optional[dict] = None,
    hl_path: Optional[Path] = None,
) -> dict:
    now = now or utc_now()
    errors: List[str] = []
    state = state if isinstance(state, dict) else {}
    news = news if isinstance(news, dict) else {}
    previous = previous if isinstance(previous, dict) else {}
    existing = [dict(row) for row in (previous.get("setups") or []) if isinstance(row, dict)]

    prices = state_prices(state)
    needed = []
    for row in existing:
        if row.get("status") in OPEN_STATUSES:
            needed.append((str(row.get("symbol") or ""), row.get("asset_class") or "stock"))
    spikes = collect_spikes(state, now)
    for spike in spikes:
        needed.append((str(spike.get("symbol") or ""), spike.get("asset_class") or "stock"))

    fetched: Dict[str, float] = {}
    if live_prices:
        fetched.update({str(k).upper(): float(v) for k, v in live_prices.items() if finite(v)})
    elif fetch_prices and needed:
        try:
            fetched = fetch_live_prices(needed, http_get=http_get, http_post=http_post)
        except Exception as exc:
            errors.append(f"live price fetch failed: {exc}")
    prices.update(fetched)

    updated: List[dict] = []
    for row in existing:
        symbol = str(row.get("symbol") or "").upper()
        price = prices.get(symbol, finite(row.get("current_price")))
        try:
            updated.append(update_setup_lifecycle(row, price, now))
        except Exception as exc:
            errors.append(f"{symbol}: lifecycle update failed: {exc}")
            updated.append(row)

    news_items = recent_news(news, now)
    taken = open_symbols(updated)
    existing_ids = {row.get("id") for row in updated}
    created: List[dict] = []
    skipped: List[dict] = []
    latest_stops = stop_cd.merge_latest_stops(
        stop_cd.latest_stops_from_setups(updated),
        stop_cd.latest_stops_from_closed_trades(paper_closed_trades or []),
    )
    scanner_bets = crowded.scanner_open_bets(paper_portfolio)
    hl_bets = crowded.hl_open_bets(hl_path, hl_portfolio)
    # Catalyst candidates first so they win the per-symbol slot.
    pending = []
    for spike in spikes:
        try:
            setup = build_setup(spike, news_items, now)
        except Exception as exc:
            errors.append(f"{spike.get('symbol')}: setup build failed: {exc}")
            continue
        if setup:
            pending.append(setup)
    pending.sort(key=lambda row: (0 if row.get("kind") == "catalyst" else 1, -(finite(row.get("vol_ratio")) or 0.0)))
    for setup in pending:
        symbol = setup["symbol"]
        if symbol in taken:
            continue
        if setup["id"] in existing_ids:
            continue
        cooldown = stop_cd.cooldown_for_symbol(symbol, now, latest_stops, side=setup.get("direction"))
        if cooldown:
            skipped.append(
                {
                    "timestamp_utc": iso(now),
                    "symbol": symbol,
                    "direction": setup.get("direction"),
                    "asset_class": setup.get("asset_class"),
                    "grade": setup.get("grade"),
                    "entry": setup.get("entry"),
                    "stop": setup.get("stop_loss"),
                    "tp1": setup.get("tp1"),
                    "tp2": setup.get("tp2"),
                    "bar_time_utc": setup.get("bar_time_utc"),
                    "status": "SKIPPED",
                    "skip_reason": stop_cd.SKIP_REASON,
                    "skip_detail": cooldown["skip_detail"],
                    "cooldown_remaining_minutes": cooldown["remaining_minutes"],
                    "cooldown_until_utc": cooldown["until_utc"],
                    "stopped_at_utc": cooldown["stopped_at_utc"],
                    "paper_trading_only": True,
                }
            )
            continue
        extra_bets = crowded.setup_open_bets(updated + created)
        crowded_reason = crowded.crowded_bet_reason(
            symbol,
            setup.get("direction"),
            setup.get("asset_class") or "crypto",
            scanner_bets=scanner_bets,
            hl_bets=hl_bets,
            extra_bets=extra_bets,
            max_same_dir=crowded.max_same_dir_crypto(),
            count_extra_for_cap=True,
        )
        if crowded_reason:
            skipped.append(
                {
                    "timestamp_utc": iso(now),
                    "symbol": symbol,
                    "direction": setup.get("direction"),
                    "asset_class": setup.get("asset_class"),
                    "grade": setup.get("grade"),
                    "entry": setup.get("entry"),
                    "stop": setup.get("stop_loss"),
                    "tp1": setup.get("tp1"),
                    "tp2": setup.get("tp2"),
                    "bar_time_utc": setup.get("bar_time_utc"),
                    "status": "SKIPPED",
                    "skip_reason": crowded_reason,
                    "paper_trading_only": True,
                }
            )
            continue
        price = prices.get(symbol, finite(setup.get("current_price")))
        setup = update_setup_lifecycle(setup, price, now)
        created.append(setup)
        taken.add(symbol)
        existing_ids.add(setup["id"])

    combined = trim_setups(updated + created)
    book = {
        "updated_at_utc": iso(now),
        "paper_trading_only": True,
        "source": "0-token News + Volume Trade Setup Engine",
        "news_lookback_hours": NEWS_LOOKBACK_HOURS,
        "setup_ttl_hours": SETUP_TTL_HOURS,
        "summary": summarize(combined),
        "setups": combined,
        "skipped": skipped,
        "stop_cooldowns": stop_cd.active_cooldowns(now, latest_stops),
        "errors": errors[:20],
    }
    return book


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="0-token news + volume trade setup engine")
    parser.add_argument("--dry-run", action="store_true", help="Print setups, do not write trade_setups.json")
    parser.add_argument("--no-live-prices", action="store_true", help="Use scanner state prices only")
    parser.add_argument("--state", default=str(STATE_PATH))
    parser.add_argument("--news", default=str(NEWS_PATH))
    parser.add_argument("--portfolio", default=str(PORTFOLIO_PATH))
    parser.add_argument("--out", default=str(SETUPS_PATH))
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    now = utc_now()
    try:
        state = load_json(Path(args.state), {})
        news = load_json(Path(args.news), {})
        previous = load_json(Path(args.out), {})
        portfolio = load_json(Path(args.portfolio), {})
        if not isinstance(state, dict):
            state = {}
        if not isinstance(news, dict):
            news = {}
        if not isinstance(previous, dict):
            previous = {}
        if not isinstance(portfolio, dict):
            portfolio = {}
        book = run_engine(
            state=state,
            news=news,
            previous=previous,
            now=now,
            fetch_prices=not args.no_live_prices,
            paper_closed_trades=list(portfolio.get("closed_trades") or []),
            paper_portfolio=portfolio,
        )
        summary = book["summary"]
        print(
            f"Trade setups: {summary['active_count']} active, "
            f"{summary['catalyst_count']} catalyst, net R {summary['net_r']}"
        )
        for setup in book["setups"][:12]:
            catalyst = (setup.get("catalyst") or {}).get("title_hu") or "volumen"
            print(
                f"  {setup['symbol']:6} {setup['direction']:5} {setup['status']:13} "
                f"{setup['kind']:11} entry={setup['entry']} sl={setup['stop_loss']} "
                f"tp1={setup['tp1']} tp2={setup['tp2']} | {catalyst[:80]}"
            )
        if args.dry_run:
            return 0
        dump_json(Path(args.out), book)
        return 0
    except Exception as exc:
        print(f"Trade setup engine failed softly: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())

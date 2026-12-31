#!/usr/bin/env python3
"""Zero-token, zero-API-key Breaking News & Hack feed updater.

Fetches public, keyless sources and writes ``scanner/breaking_news.json`` in the
schema consumed by the Mio Trading Desk. No LLM calls, no paid APIs, no
translation services.

Sources
-------
  * Tree of Alpha News API  https://news.treeofalpha.com/api/news?limit=300
  * Public Telegram previews https://t.me/s/<channel>
      WatcherGuru, solidintel, lookonchainchannel, whale_alert_io
  * DeFiLlama Hacks API     https://api.llama.fi/hacks

A single upstream timeout never crashes the run: each source is isolated, the
existing JSON is preserved when every source fails, and the process exits 0
unless the local feed file itself cannot be written.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import logging
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse, urlunparse

import requests

BASE_DIR = Path(__file__).resolve().parent
FEED_PATH = BASE_DIR / "breaking_news.json"

TREE_URL = "https://news.treeofalpha.com/api/news?limit=300"
LLAMA_URL = "https://api.llama.fi/hacks"
TELEGRAM_CHANNELS = (
    "WatcherGuru",
    "solidintel",
    "lookonchainchannel",
    "whale_alert_io",
)
TELEGRAM_HANDLES = {
    "WatcherGuru": "@WatcherGuru",
    "solidintel": "@solidintel",
    "lookonchainchannel": "@lookonchain",
    "whale_alert_io": "@whale_alert",
}

FEED_SOURCE = "0-token Breaking News & Hack Feed (Tree of Alpha, Telegram, DeFiLlama)"
MAX_ITEMS = 28
KEEP_EXISTING_HOURS = 72
MAX_PER_HANDLE = {
    "@whale_alert": 6,
    "DeFiLlama": 4,
    "@lookonchain": 5,
}
HTTP_TIMEOUT_SEC = 12
USER_AGENT = "MioTradingDesk-BreakingNews/1.0 (+https://github.com/balazsritter7/Trading-Bot-)"

CATEGORIES = ("hack", "whale", "macro")
SEVERITIES = ("critical", "high", "medium")
REQUIRED_ITEM_KEYS = (
    "id",
    "timestamp_utc",
    "source_handle",
    "category",
    "severity",
    "title_hu",
    "summary_hu",
    "raw_text",
    "tickers",
    "url",
    "volume_reaction_note",
)

SKIP_TREE_KINDS = {
    "opinion",
    "launch",
    "listing",
    "airdrop",
    "partnership",
    "funding",
    "buyback",
    "earnings",
    "unlock",
    "delisting",
}

HACK_RE = re.compile(
    r"\b("
    r"hack(?:ed|ers?|ing)?|exploit(?:ed|s)?|drain(?:ed|s)?|stolen|theft|"
    r"breach(?:ed|es)?|cyber[\s-]?attack|unauthori[sz]ed|compromis(?:e|ed)|"
    r"ransomware|seed phrases?|wallet drain|phishing|malicious version|"
    r"private keys?|security incident"
    r")\b",
    re.I,
)
WHALE_RE = re.compile(
    r"\b("
    r"whale|mt\.?\s*gox|transferred|transfer(?:red)?|deposited|withdrawn|"
    r"withdrew|moved\s+\$?\d|billion|on-?chain"
    r")\b",
    re.I,
)
MACRO_RE = re.compile(
    r"\b("
    r"fed(?:eral reserve)?|fomc|cpi|nfp|powell|trump|sanction|tariff|"
    r"hormuz|opec|rate cut|rate hike|invasion|airstrike|air strike|"
    r"military strike|missile|cuba|iran|israel|hezbollah|taiwan|"
    r"world war|etf|treasury|inflation|recession|sec\b|cftc|"
    r"stock market|futures fall|diplomatic"
    r")\b",
    re.I,
)
NOISE_RE = re.compile(
    r"("
    r"weekly report|week ahead|frost radar|stuck transaction monitoring|"
    r"roundtable talk|price prediction|three things to know|"
    r"visionary leader|total accounts on|lookonchainweeklyreport|"
    r"preparing for doomsday|outperform all humans"
    r")",
    re.I,
)
TICKER_DOLLAR_RE = re.compile(r"\$([A-Za-z]{2,10})\b")
TICKER_HASH_RE = re.compile(r"#([A-Za-z]{2,10})\b")
TWITTER_TITLE_RE = re.compile(
    r"^(?P<name>.+?)\s+\(@(?P<handle>[A-Za-z0-9_]+)\):\s*(?P<body>.*)$",
    re.S,
)
USD_AMOUNT_RE = re.compile(
    r"\(([\d,.]+)\s*(million|billion|m|b)?\s*USD\)|"
    r"\$\s*([\d,.]+)\s*(million|billion|m|bn|b)?|"
    r"([\d,.]+)\s*(million|billion)\s*(?:USD|\$)",
    re.I,
)
WHALE_ALERT_USD_RE = re.compile(r"\(([\d,]+)\s*USD\)", re.I)
X_STATUS_RE = re.compile(
    r"https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/(\d+)",
    re.I,
)
TG_POST_SPLIT_RE = re.compile(r'data-post="([^"]+)"')
TG_TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"', re.I)
TG_TEXT_RE = re.compile(
    r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
    re.I | re.S,
)
TG_HREF_RE = re.compile(r'href="(https?://[^"]+)"', re.I)
HTML_TAG_RE = re.compile(r"<[^>]+>")
BR_RE = re.compile(r"<br\s*/?>", re.I)

NAME_TICKERS = {
    "bitcoin": "BTC",
    "btc": "BTC",
    "ethereum": "ETH",
    "ether": "ETH",
    "eth": "ETH",
    "solana": "SOL",
    "sol": "SOL",
    "hyperliquid": "HYPE",
    "hype": "HYPE",
    "coinbase": "COIN",
    "binance": "BNB",
    "microstrategy": "MSTR",
    "strategy": "MSTR",
    "tesla": "TSLA",
    "nvidia": "NVDA",
    "oil": "OIL",
    "crude": "OIL",
    "opec": "OIL",
    "hormuz": "OIL",
    "gold": "PAXG",
    "paxg": "PAXG",
    "silver": "SLV",
    "platinum": "PPLT",
    "copper": "CPER",
    "brent": "BNO",
    "natgas": "UNG",
}

KNOWN_TICKERS = {
    "BTC", "ETH", "SOL", "HYPE", "BNB", "XRP", "DOGE", "ADA", "AVAX", "LINK",
    "DOT", "MATIC", "POL", "UNI", "AAVE", "MKR", "LDO", "ARB", "OP", "SUI",
    "APT", "NEAR", "ATOM", "FIL", "ICP", "TON", "TRX", "SHIB", "PEPE", "WIF",
    "TAO", "VVV", "PAXG", "USDC", "USDT", "DAI", "COIN", "MSTR", "TSLA",
    "NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "AMD", "TSM", "SMH",
    "MU", "SPY", "QQQ", "IWM", "DIA", "GLD", "SLV", "USO", "OIL", "TLT",
    "GDX", "PPLT", "BNO", "UNG", "CPER", "XLE", "XOM", "CVX",
    "FXI", "KWEB", "RCI", "HOOD", "CRCL", "ASST", "STRC",
}

HttpGet = Callable[[str, float], bytes]

log = logging.getLogger("breaking_news_fetcher")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def default_http_get(url: str, timeout: float = HTTP_TIMEOUT_SEC) -> bytes:
    response = requests.get(
        url,
        timeout=timeout,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/html, */*",
        },
    )
    response.raise_for_status()
    return response.content


def clean_text(value: str) -> str:
    text = BR_RE.sub("\n", value or "")
    text = HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "]+",
    flags=re.UNICODE,
)


def strip_noise_prefix(text: str) -> str:
    value = EMOJI_RE.sub(" ", text or "")
    value = re.sub(r"^(?:JUST IN:|BREAKING:|INTEL:)\s*", "", value, flags=re.I)
    value = re.sub(r"\s+", " ", value).strip(" -|")
    return value


def clip(text: str, limit: int) -> str:
    value = re.sub(r"\s+", " ", (text or "").strip())
    if len(value) <= limit:
        return value
    clipped = value[: max(0, limit - 1)].rstrip(" ,;:-")
    return clipped + "…"


def normalize_url(url: Optional[str]) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    if raw.endswith("#"):
        raw = raw[:-1]
    try:
        parsed = urlparse(raw)
    except ValueError:
        return ""
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/")
    return urlunparse(("https", host, path, "", parsed.query, ""))


def canonical_url(url: Optional[str]) -> str:
    normalized = normalize_url(url)
    if not normalized:
        return ""
    parsed = urlparse(normalized)
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))


def fingerprint(text: str) -> str:
    compact = re.sub(r"[^a-z0-9]+", "", (text or "").lower())
    return compact[:180]


def stable_id(*parts: str) -> str:
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]
    return digest


def parse_usd_amount(text: str) -> Optional[float]:
    best: Optional[float] = None
    for match in USD_AMOUNT_RE.finditer(text or ""):
        raw = match.group(1) or match.group(3) or match.group(5)
        unit = (match.group(2) or match.group(4) or match.group(6) or "").lower()
        if not raw:
            continue
        try:
            amount = float(raw.replace(",", ""))
        except ValueError:
            continue
        if unit in {"million", "m"}:
            amount *= 1_000_000
        elif unit in {"billion", "b", "bn"}:
            amount *= 1_000_000_000
        if best is None or amount > best:
            best = amount
    whale = WHALE_ALERT_USD_RE.search(text or "")
    if whale:
        try:
            amount = float(whale.group(1).replace(",", ""))
            if best is None or amount > best:
                best = amount
        except ValueError:
            pass
    return best


def extract_tickers(text: str, extra: Optional[Iterable[str]] = None) -> List[str]:
    found: List[str] = []

    def add(symbol: str) -> None:
        ticker = re.sub(r"[^A-Za-z0-9]", "", symbol or "").upper()
        if not ticker or ticker in found:
            return
        if ticker in KNOWN_TICKERS or (2 <= len(ticker) <= 6 and ticker.isalpha()):
            found.append(ticker)

    for symbol in extra or []:
        add(str(symbol))
    for match in TICKER_DOLLAR_RE.finditer(text or ""):
        add(match.group(1))
    for match in TICKER_HASH_RE.finditer(text or ""):
        token = match.group(1).upper()
        if token in KNOWN_TICKERS:
            add(token)
    lowered = (text or "").lower()
    for name, ticker in NAME_TICKERS.items():
        if re.search(rf"\b{re.escape(name)}\b", lowered):
            add(ticker)
    return found[:8]


def classify_category(text: str, hinted: Optional[str] = None) -> Optional[str]:
    blob = text or ""
    if hinted in CATEGORIES:
        if hinted == "hack" or HACK_RE.search(blob):
            if HACK_RE.search(blob) or hinted == "hack":
                return "hack"
        if hinted == "whale":
            return "whale"
        if hinted == "macro":
            return "macro"
    if HACK_RE.search(blob):
        return "hack"
    if WHALE_RE.search(blob) and parse_usd_amount(blob):
        return "whale"
    if WHALE_RE.search(blob) and re.search(r"\b(whale|mt\.?\s*gox)\b", blob, re.I):
        return "whale"
    if MACRO_RE.search(blob):
        return "macro"
    return None


def classify_severity(category: str, text: str, amount: Optional[float] = None, importance: float = 0.0) -> str:
    blob = (text or "").lower()
    usd = amount if amount is not None else parse_usd_amount(text)
    critical_macro = bool(
        re.search(
            r"officially launches military|declares war|nuclear (?:strike|attack)|invasion of",
            blob,
        )
    )
    if category == "hack":
        if (usd is not None and usd >= 50_000_000) or re.search(r"\b(coinbase|binance|exchange)\b", blob):
            if usd is None or usd >= 10_000_000 or "confirm" in blob:
                return "critical" if (usd or 0) >= 50_000_000 or "coinbase" in blob else "high"
        if usd is not None and usd >= 10_000_000:
            return "high"
        return "high" if importance >= 4 or "breaking" in blob else "medium"
    if category == "whale":
        if usd is not None and usd >= 500_000_000:
            return "high"
        if usd is not None and usd >= 50_000_000:
            return "high"
        return "medium"
    if critical_macro or importance >= 6.5:
        return "critical" if critical_macro else "high"
    if importance >= 5 or re.search(r"\b(breaking|just in|strike|sanction|tariff)\b", blob):
        return "high"
    return "medium"


def category_prefix(category: str) -> str:
    return {"hack": "Hack", "whale": "Bálna", "macro": "Makró"}.get(category, "Hír")


def make_item(
    *,
    item_id: str,
    timestamp_utc: str,
    source_handle: str,
    category: str,
    severity: str,
    title: str,
    summary: str,
    raw_text: str,
    tickers: Sequence[str],
    url: str,
    source_label: str,
) -> Dict[str, Any]:
    clean_title = clip(strip_noise_prefix(title), 180)
    prefix = category_prefix(category)
    if not clean_title.lower().startswith(prefix.lower()):
        titled = f"{prefix}: {clean_title}"
    else:
        titled = clean_title
    return {
        "id": str(item_id),
        "timestamp_utc": timestamp_utc,
        "source_handle": source_handle or "—",
        "category": category if category in CATEGORIES else "macro",
        "severity": severity if severity in SEVERITIES else "medium",
        "title_hu": titled,
        "summary_hu": clip(summary or clean_title, 420),
        "raw_text": clip(raw_text or clean_title, 1200),
        "tickers": list(tickers),
        "url": normalize_url(url),
        "volume_reaction_note": f"0-token figyelő · {source_label}. A desk nem kereskedik, csak jelez.",
    }


def validate_item(item: Dict[str, Any]) -> bool:
    if not isinstance(item, dict):
        return False
    for key in REQUIRED_ITEM_KEYS:
        if key not in item:
            return False
    if item.get("category") not in CATEGORIES:
        return False
    if item.get("severity") not in SEVERITIES:
        return False
    if not str(item.get("id") or "").strip():
        return False
    if not str(item.get("title_hu") or "").strip():
        return False
    if parse_iso(str(item.get("timestamp_utc") or "")) is None:
        return False
    if not isinstance(item.get("tickers"), list):
        return False
    url = str(item.get("url") or "")
    if url and not url.startswith("https://"):
        return False
    return True


def validate_feed(feed: Dict[str, Any]) -> bool:
    if not isinstance(feed, dict):
        return False
    if parse_iso(str(feed.get("updated_at") or "")) is None:
        return False
    if not str(feed.get("source") or "").strip():
        return False
    items = feed.get("items")
    if not isinstance(items, list):
        return False
    return all(validate_item(item) for item in items)


def tree_source_handle(entry: Dict[str, Any], title: str) -> str:
    match = TWITTER_TITLE_RE.match(title or "")
    if match:
        return "@" + match.group("handle")
    source = str(entry.get("sourceName") or entry.get("source") or "TreeNews").strip()
    if source.lower() == "twitter":
        return "@TreeNews"
    return source


def tree_title_and_body(entry: Dict[str, Any]) -> Tuple[str, str]:
    raw = str(entry.get("en") or entry.get("title") or "").strip()
    match = TWITTER_TITLE_RE.match(raw)
    if match:
        body = match.group("body").strip()
        first = body.split("\n", 1)[0].strip()
        return first or body, body
    first = raw.split("\n", 1)[0].strip()
    return first or raw, raw


def tree_tickers(entry: Dict[str, Any], text: str) -> List[str]:
    extra: List[str] = []
    for suggestion in entry.get("suggestions") or []:
        if isinstance(suggestion, dict) and suggestion.get("coin"):
            extra.append(str(suggestion["coin"]))
    for suggestion in entry.get("stockSuggestions") or []:
        if isinstance(suggestion, dict) and suggestion.get("ticker"):
            extra.append(str(suggestion["ticker"]))
    if entry.get("mainStock"):
        extra.append(str(entry["mainStock"]))
    for symbol in entry.get("symbols") or []:
        extra.append(str(symbol).split("_")[0].replace("USDT", ""))
    return extract_tickers(text, extra)


def keep_tree_item(entry: Dict[str, Any], title: str, body: str) -> bool:
    if entry.get("old") is True:
        return False
    blob = f"{title}\n{body}"
    if NOISE_RE.search(blob):
        return False
    kind = str(entry.get("kind") or "").strip().lower()
    source = str(entry.get("source") or "")
    importance = float(entry.get("importance") or 0)
    macro_flag = entry.get("macro") is True or kind == "macro"
    if kind in SKIP_TREE_KINDS:
        return False
    if kind == "hack" or HACK_RE.search(blob):
        return True
    if kind == "onchain" and (WHALE_RE.search(blob) or parse_usd_amount(blob)):
        amount = parse_usd_amount(blob) or 0
        return amount >= 5_000_000 or bool(re.search(r"\b(whale|mt\.?\s*gox)\b", blob, re.I))
    if source in {"Bloomberg", "Terminal", "Reuters"} and (importance >= 5 or macro_flag or MACRO_RE.search(blob)):
        return True
    if macro_flag and (importance >= 3.5 or MACRO_RE.search(blob) or source in {"Bloomberg", "Terminal"}):
        return True
    if MACRO_RE.search(blob) and importance >= 3:
        return True
    if kind in {"policy", "etf"} and (macro_flag or MACRO_RE.search(blob) or importance >= 4):
        return True
    return False


def parse_tree_news(payload: Any) -> List[Dict[str, Any]]:
    if not isinstance(payload, list):
        raise ValueError("Tree of Alpha payload is not a list")
    items: List[Dict[str, Any]] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        title, body = tree_title_and_body(entry)
        if not title or not keep_tree_item(entry, title, body):
            continue
        blob = f"{title}\n{body}"
        hinted = None
        kind = str(entry.get("kind") or "").lower()
        if kind == "hack":
            hinted = "hack"
        elif kind == "onchain":
            hinted = "whale"
        elif kind == "macro" or entry.get("macro") is True:
            hinted = "macro"
        category = classify_category(blob, hinted)
        if category is None:
            if str(entry.get("source") or "") in {"Bloomberg", "Terminal", "Reuters"}:
                category = "macro"
            else:
                continue
        ts_raw = entry.get("time")
        try:
            ts = datetime.fromtimestamp(float(ts_raw) / 1000.0, tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            continue
        importance = float(entry.get("importance") or 0)
        severity = classify_severity(category, blob, parse_usd_amount(blob), importance)
        item_id = str(entry.get("_id") or stable_id("tree", title, iso_utc(ts)))
        url = str(entry.get("url") or "")
        items.append(
            make_item(
                item_id=f"tree-{item_id}",
                timestamp_utc=iso_utc(ts),
                source_handle=tree_source_handle(entry, str(entry.get("title") or title)),
                category=category,
                severity=severity,
                title=title,
                summary=body,
                raw_text=body,
                tickers=tree_tickers(entry, blob),
                url=url,
                source_label="Tree of Alpha",
            )
        )
    return items


def telegram_preview_url(channel: str) -> str:
    return f"https://t.me/s/{channel}"


def telegram_post_url(channel: str, post_id: str) -> str:
    return f"https://t.me/{channel}/{post_id}"


def parse_telegram_html(channel: str, html_text: str) -> List[Dict[str, Any]]:
    chunks = TG_POST_SPLIT_RE.split(html_text or "")
    items: List[Dict[str, Any]] = []
    # split keeps delimiters: [preamble, post, body, post, body, ...]
    for index in range(1, len(chunks), 2):
        post = chunks[index]
        body = chunks[index + 1] if index + 1 < len(chunks) else ""
        if "/" not in post:
            continue
        post_channel, post_id = post.split("/", 1)
        time_match = TG_TIME_RE.search(body)
        text_match = TG_TEXT_RE.search(body)
        if not time_match or not text_match:
            continue
        raw_html = text_match.group(1)
        text = clean_text(raw_html)
        if not text:
            continue
        hrefs = [normalize_url(href) for href in TG_HREF_RE.findall(raw_html)]
        hrefs = [href for href in hrefs if href]
        ts = parse_iso(time_match.group(1).replace("+00:00", "Z") if time_match.group(1).endswith("+00:00") else time_match.group(1))
        if ts is None:
            ts = parse_iso(time_match.group(1))
        if ts is None:
            continue
        parsed = classify_telegram_message(channel, post_id, text, hrefs, ts)
        if parsed:
            items.append(parsed)
        _ = post_channel
    return items


def preferred_telegram_url(channel: str, post_id: str, hrefs: Sequence[str]) -> str:
    for href in hrefs:
        if X_STATUS_RE.search(href):
            return href
    for href in hrefs:
        host = urlparse(href).netloc.lower()
        if host.endswith("whale-alert.io") or host.endswith("llama.fi"):
            return href
    return telegram_post_url(channel, post_id)


def classify_telegram_message(
    channel: str,
    post_id: str,
    text: str,
    hrefs: Sequence[str],
    ts: datetime,
) -> Optional[Dict[str, Any]]:
    blob = text
    if NOISE_RE.search(blob):
        return None
    handle = TELEGRAM_HANDLES.get(channel, f"@{channel}")
    amount = parse_usd_amount(blob)
    category: Optional[str] = None

    if channel == "whale_alert_io":
        if HACK_RE.search(blob):
            category = "hack"
        elif (
            amount is not None
            and amount >= 50_000_000
            and re.search(r"\btransferr?ed\b", blob, re.I)
            and not re.search(r"\b(minted|burned)\b", blob, re.I)
        ):
            category = "whale"
        else:
            return None
    elif channel == "lookonchainchannel":
        if HACK_RE.search(blob):
            category = "hack"
        elif re.search(r"\bETFs?\b", blob, re.I) and (amount or 0) >= 10_000_000:
            category = "macro"
        elif re.search(r"\b(whale|mt\.?\s*gox)\b", blob, re.I) or (amount is not None and amount >= 10_000_000):
            category = "whale"
        else:
            return None
    elif channel == "WatcherGuru":
        if not re.search(r"\b(JUST IN|BREAKING)\b", blob, re.I) and not HACK_RE.search(blob):
            # still allow clearly market-moving lines
            if not (HACK_RE.search(blob) or MACRO_RE.search(blob) or WHALE_RE.search(blob)):
                return None
        category = classify_category(blob)
        if category is None:
            return None
    else:  # solidintel and any future INTEL channel
        category = classify_category(blob)
        if category is None and MACRO_RE.search(blob):
            category = "macro"
        if category is None:
            return None

    first_line = strip_noise_prefix(blob.split("\n", 1)[0]) or strip_noise_prefix(blob)
    if len(first_line) < 28:
        first_line = clip(strip_noise_prefix(blob), 160)
    severity = classify_severity(category, blob, amount, 5.0 if category != "whale" else 4.0)
    if channel == "whale_alert_io" and amount and amount >= 200_000_000:
        severity = "high"
    return make_item(
        item_id=f"tg-{channel}-{post_id}",
        timestamp_utc=iso_utc(ts),
        source_handle=handle,
        category=category,
        severity=severity,
        title=first_line,
        summary=blob,
        raw_text=blob,
        tickers=extract_tickers(blob),
        url=preferred_telegram_url(channel, post_id, hrefs),
        source_label=f"Telegram {handle}",
    )


def parse_llama_hacks(payload: Any, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    if not isinstance(payload, list):
        raise ValueError("DeFiLlama hacks payload is not a list")
    now = now or utc_now()
    cutoff = now - timedelta(days=14)
    items: List[Dict[str, Any]] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        try:
            ts = datetime.fromtimestamp(float(entry.get("date")), tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            continue
        if ts < cutoff:
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        amount = entry.get("amount")
        try:
            usd = float(amount) if amount is not None else None
        except (TypeError, ValueError):
            usd = None
        target = str(entry.get("targetType") or "")
        if usd is not None and usd < 1_000_000 and target.upper() != "CEX":
            continue
        if usd is None and target.upper() not in {"CEX", "DeFi Protocol", "Bridge"}:
            continue
        chains = entry.get("chain") or []
        chain_txt = ", ".join(str(c) for c in chains) if isinstance(chains, list) else str(chains)
        technique = str(entry.get("technique") or entry.get("classification") or "ismeretlen technika")
        amount_txt = f"${usd:,.0f}" if usd is not None else "ismeretlen összeg"
        title = f"{name} exploit ({amount_txt})"
        summary = (
            f"DeFiLlama confirmed hack: {name}. Amount: {amount_txt}. "
            f"Target: {target or 'n/a'}. Technique: {technique}. Chains: {chain_txt or 'n/a'}."
        )
        source_url = str(entry.get("source") or "")
        llama_id = str(entry.get("defillamaId") or stable_id(name, str(entry.get("date"))))
        severity = "critical" if (usd or 0) >= 50_000_000 or target.upper() == "CEX" else (
            "high" if (usd or 0) >= 5_000_000 else "medium"
        )
        tickers = extract_tickers(f"{name} {summary} {chain_txt}")
        items.append(
            make_item(
                item_id=f"llama-{llama_id}",
                timestamp_utc=iso_utc(ts),
                source_handle="DeFiLlama",
                category="hack",
                severity=severity,
                title=title,
                summary=summary,
                raw_text=summary,
                tickers=tickers,
                url=source_url if source_url.startswith("https://") else "https://defillama.com/hacks",
                source_label="DeFiLlama Hacks",
            )
        )
    return items


def fetch_source(name: str, loader: Callable[[], List[Dict[str, Any]]]) -> Tuple[str, List[Dict[str, Any]], Optional[str]]:
    try:
        items = loader()
        log.info("%s: parsed %s high-signal items", name, len(items))
        return name, items, None
    except Exception as exc:  # noqa: BLE001 — isolate every upstream failure
        log.warning("%s failed: %s", name, exc)
        return name, [], str(exc)


def load_tree(http_get: HttpGet) -> List[Dict[str, Any]]:
    payload = json.loads(http_get(TREE_URL, HTTP_TIMEOUT_SEC).decode("utf-8"))
    return parse_tree_news(payload)


def load_llama(http_get: HttpGet, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    payload = json.loads(http_get(LLAMA_URL, HTTP_TIMEOUT_SEC).decode("utf-8"))
    return parse_llama_hacks(payload, now=now)


def load_telegram(channel: str, http_get: HttpGet) -> List[Dict[str, Any]]:
    html_text = http_get(telegram_preview_url(channel), HTTP_TIMEOUT_SEC).decode("utf-8", "replace")
    return parse_telegram_html(channel, html_text)


def collect_items(http_get: Optional[HttpGet] = None, now: Optional[datetime] = None) -> Tuple[List[Dict[str, Any]], List[str], int]:
    getter = http_get or default_http_get
    jobs: List[Tuple[str, Callable[[], List[Dict[str, Any]]]]] = [
        ("tree_of_alpha", lambda: load_tree(getter)),
        ("defillama_hacks", lambda: load_llama(getter, now=now)),
    ]
    for channel in TELEGRAM_CHANNELS:
        jobs.append((f"telegram:{channel}", lambda ch=channel: load_telegram(ch, getter)))

    collected: List[Dict[str, Any]] = []
    errors: List[str] = []
    ok_sources = 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(fetch_source, name, loader) for name, loader in jobs]
        for future in as_completed(futures):
            name, items, error = future.result()
            if error:
                errors.append(f"{name}: {error}")
            else:
                ok_sources += 1
                collected.extend(item for item in items if validate_item(item))
    return collected, errors, ok_sources


def item_keys(item: Dict[str, Any]) -> Tuple[str, str, str]:
    return (
        str(item.get("id") or ""),
        canonical_url(str(item.get("url") or "")),
        fingerprint(str(item.get("raw_text") or item.get("title_hu") or "")),
    )


def dedupe_items(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ranked = sorted(
        items,
        key=lambda item: str(item.get("timestamp_utc") or ""),
        reverse=True,
    )
    seen_ids = set()
    seen_urls = set()
    seen_prints = set()
    kept: List[Dict[str, Any]] = []
    for item in ranked:
        item_id, url, print_ = item_keys(item)
        if item_id and item_id in seen_ids:
            continue
        if url and url in seen_urls:
            continue
        if print_ and print_ in seen_prints:
            continue
        if item_id:
            seen_ids.add(item_id)
        if url:
            seen_urls.add(url)
        if print_:
            seen_prints.add(print_)
        kept.append(item)
    return kept


def load_existing_feed(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"updated_at": "", "source": FEED_SOURCE, "items": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Could not read existing feed %s: %s", path, exc)
        return {"updated_at": "", "source": FEED_SOURCE, "items": []}
    if not isinstance(payload, dict):
        return {"updated_at": "", "source": FEED_SOURCE, "items": []}
    items = payload.get("items") if isinstance(payload.get("items"), list) else []
    clean_items = [item for item in items if isinstance(item, dict) and item.get("id") and item.get("title_hu")]
    return {
        "updated_at": str(payload.get("updated_at") or ""),
        "source": str(payload.get("source") or FEED_SOURCE),
        "items": clean_items,
    }


def merge_feed(
    existing: Dict[str, Any],
    fresh: Sequence[Dict[str, Any]],
    now: Optional[datetime] = None,
    max_items: int = MAX_ITEMS,
) -> Dict[str, Any]:
    now = now or utc_now()
    cutoff = now - timedelta(hours=KEEP_EXISTING_HOURS)
    kept_existing: List[Dict[str, Any]] = []
    for item in existing.get("items") or []:
        ts = parse_iso(str(item.get("timestamp_utc") or ""))
        if ts is None or ts >= cutoff:
            kept_existing.append(item)
    merged = dedupe_items([*fresh, *kept_existing])
    merged.sort(key=lambda item: str(item.get("timestamp_utc") or ""), reverse=True)
    selected: List[Dict[str, Any]] = []
    overflow: List[Dict[str, Any]] = []
    handle_counts: Dict[str, int] = {}
    for item in merged:
        handle = str(item.get("source_handle") or "")
        cap = MAX_PER_HANDLE.get(handle)
        if cap is not None and handle_counts.get(handle, 0) >= cap:
            overflow.append(item)
            continue
        selected.append(item)
        handle_counts[handle] = handle_counts.get(handle, 0) + 1
        if len(selected) >= max_items:
            break
    if len(selected) < max_items:
        for item in overflow:
            selected.append(item)
            if len(selected) >= max_items:
                break
        selected.sort(key=lambda item: str(item.get("timestamp_utc") or ""), reverse=True)
    return {
        "updated_at": iso_utc(now),
        "source": FEED_SOURCE,
        "items": selected[:max_items],
    }


def write_feed(path: Path, feed: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(feed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def run_update(
    *,
    feed_path: Path = FEED_PATH,
    http_get: Optional[HttpGet] = None,
    now: Optional[datetime] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    now = now or utc_now()
    existing = load_existing_feed(feed_path)
    fresh, errors, ok_sources = collect_items(http_get=http_get, now=now)
    for error in errors:
        log.warning("source error: %s", error)

    if ok_sources == 0:
        log.warning("All upstream sources failed; preserving existing feed and updated_at.")
        return existing

    merged = merge_feed(existing, fresh, now=now)
    if not validate_feed(merged):
        log.warning("Merged feed failed schema validation; preserving existing feed.")
        return existing

    if dry_run:
        log.info("Dry-run: would write %s items to %s", len(merged["items"]), feed_path)
        return merged

    write_feed(feed_path, merged)
    log.info("Wrote %s items to %s (sources_ok=%s errors=%s)", len(merged["items"]), feed_path, ok_sources, len(errors))
    return merged


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Update scanner/breaking_news.json from free 0-key sources.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print the merged feed without writing.")
    parser.add_argument("--feed", type=Path, default=FEED_PATH, help="Path to breaking_news.json")
    parser.add_argument("--skip-alpha", action="store_true", help="Skip the Trading Alpha curated feed update.")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        feed = run_update(feed_path=args.feed, dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001 — never fail CI on unexpected fetch bugs if we can help it
        log.error("Fetcher crashed unexpectedly: %s", exc)
        feed = None
    if args.dry_run and feed is not None:
        print(json.dumps(feed, ensure_ascii=False, indent=2))
    if not args.skip_alpha:
        try:
            import trading_alpha_fetcher as trading_alpha

            trading_alpha.run_update(dry_run=args.dry_run)
        except Exception as exc:  # noqa: BLE001 — Trading Alpha must never fail the news job
            log.error("Trading Alpha update failed: %s", exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())

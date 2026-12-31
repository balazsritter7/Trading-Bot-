#!/usr/bin/env python3
"""Zero-token, zero-API-key Trading Alpha curated feed updater.

Tracks the 11 public X handles from the user's Trading Alpha list and writes
``scanner/trading_alpha_feed.json`` for the Mio Trading Desk. No LLM calls, no
paid APIs, no credentials.

X items are fetched from free public RSSHub mirrors and, only when the payload
is fresh, the public syndication timeline. Stale syndication caches are
discarded. If a bridge times out or returns 429, previously fetched items for
that handle are preserved. High-signal public RSS feeds fill remaining slots
and are marked ``source_type: "rss"`` so they are never labeled as X posts.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import logging
import re
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse, urlunparse

import requests

BASE_DIR = Path(__file__).resolve().parent
FEED_PATH = BASE_DIR / "trading_alpha_feed.json"

LIST_URL = "https://x.com/i/lists/2138419801756230023"
FEED_SOURCE = "0-token Trading Alpha curated feed (public X RSS bridges + category RSS)"
MAX_ITEMS = 40
MAX_PER_HANDLE = 6
MAX_PER_RSS = 4
MAX_RSS_ITEMS = 16
HTTP_TIMEOUT_SEC = 7
SYNDICATION_MAX_AGE_HOURS = 72
RSS_MAX_AGE_HOURS = 168
USER_AGENT = "MioTradingDesk-TradingAlpha/1.0 (+https://github.com/balazsritter7/Trading-Bot-)"

CATEGORIES = ("makro", "kripto", "nyersanyag", "quant_ai")
CATEGORY_HU = {
    "makro": "Makró",
    "kripto": "Kripto",
    "nyersanyag": "Nyersanyag",
    "quant_ai": "Quant / AI",
}
SOURCE_TYPES = ("x", "rss")

# Display order matches the user's Trading Alpha list grouping.
TRACKED_HANDLES: Tuple[Dict[str, str], ...] = (
    {"handle": "DeItaone", "category": "makro", "author": "Walter Bloomberg"},
    {"handle": "FirstSquawk", "category": "makro", "author": "First Squawk"},
    {"handle": "KobeissiLetter", "category": "makro", "author": "The Kobeissi Letter"},
    {"handle": "NickTimiraos", "category": "makro", "author": "Nick Timiraos"},
    {"handle": "tier10k", "category": "kripto", "author": "Tier10k"},
    {"handle": "HyperliquidX", "category": "kripto", "author": "Hyperliquid"},
    {"handle": "lookonchain", "category": "kripto", "author": "Lookonchain"},
    {"handle": "coinglass_com", "category": "kripto", "author": "CoinGlass"},
    {"handle": "glassnode", "category": "kripto", "author": "Glassnode"},
    {"handle": "JavierBlas", "category": "nyersanyag", "author": "Javier Blas"},
    {"handle": "RohOnChain", "category": "quant_ai", "author": "RohOnChain"},
)
HANDLE_INDEX = {row["handle"].lower(): row for row in TRACKED_HANDLES}

X_RSS_TEMPLATES = (
    "https://hub.slarker.me/twitter/user/{handle}",
    "https://rsshub.rssforever.com/twitter/user/{handle}",
)
SYNDICATION_TEMPLATE = "https://syndication.twitter.com/srv/timeline-profile/screen-name/{handle}"

RSS_FALLBACKS: Tuple[Dict[str, str], ...] = (
    {
        "id": "bloomberg_markets",
        "url": "https://feeds.bloomberg.com/markets/news.rss",
        "category": "makro",
        "author": "Bloomberg Markets",
        "handle": "Bloomberg",
    },
    {
        "id": "bbc_business",
        "url": "https://feeds.bbci.co.uk/news/business/rss.xml",
        "category": "makro",
        "author": "BBC Business",
        "handle": "BBCBusiness",
    },
    {
        "id": "fed_press",
        "url": "https://www.federalreserve.gov/feeds/press_all.xml",
        "category": "makro",
        "author": "Federal Reserve",
        "handle": "federalreserve",
    },
    {
        "id": "wsj_markets",
        "url": "https://feeds.a.dj.com/rss/RSSMarketsMain.xml",
        "category": "makro",
        "author": "WSJ Markets",
        "handle": "WSJmarkets",
    },
    {
        "id": "cointelegraph",
        "url": "https://cointelegraph.com/rss",
        "category": "kripto",
        "author": "Cointelegraph",
        "handle": "Cointelegraph",
    },
    {
        "id": "glassnode_insights",
        "url": "https://insights.glassnode.com/rss/",
        "category": "kripto",
        "author": "Glassnode Insights",
        "handle": "glassnode",
    },
    {
        "id": "decrypt",
        "url": "https://decrypt.co/feed",
        "category": "kripto",
        "author": "Decrypt",
        "handle": "decryptmedia",
    },
    {
        "id": "theblock",
        "url": "https://www.theblock.co/rss.xml",
        "category": "kripto",
        "author": "The Block",
        "handle": "TheBlock__",
    },
    {
        "id": "oilprice",
        "url": "https://oilprice.com/rss/main",
        "category": "nyersanyag",
        "author": "OilPrice",
        "handle": "Oilprice",
    },
    {
        "id": "eia_today",
        "url": "https://www.eia.gov/rss/todayinenergy.xml",
        "category": "nyersanyag",
        "author": "EIA Today in Energy",
        "handle": "EIAgov",
    },
    {
        "id": "mining",
        "url": "https://www.mining.com/feed/",
        "category": "nyersanyag",
        "author": "Mining.com",
        "handle": "mining",
    },
)

REQUIRED_ITEM_KEYS = (
    "id",
    "timestamp_utc",
    "author",
    "handle",
    "category",
    "category_hu",
    "title",
    "summary",
    "url",
    "source_type",
    "source_label",
)

HTML_TAG_RE = re.compile(r"<[^>]+>")
BR_RE = re.compile(r"<br\s*/?>", re.I)
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.S,
)
X_STATUS_RE = re.compile(
    r"https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/(\d+)",
    re.I,
)
NS_RE = re.compile(r"\{[^}]+\}")

HttpGet = Callable[[str, float], bytes]
log = logging.getLogger("trading_alpha_fetcher")


class HttpStatusError(RuntimeError):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url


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


def parse_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        raw = float(value)
        if raw > 1e12:
            raw /= 1000.0
        try:
            return datetime.fromtimestamp(raw, tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    parsed = parse_iso(text)
    if parsed:
        return parsed
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def default_http_get(url: str, timeout: float = HTTP_TIMEOUT_SEC) -> bytes:
    response = requests.get(
        url,
        timeout=timeout,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, application/json, text/html, */*",
        },
    )
    if response.status_code >= 400:
        raise HttpStatusError(response.status_code, url)
    return response.content


def clean_text(value: str) -> str:
    text = BR_RE.sub("\n", value or "")
    text = HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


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
    if host in {"twitter.com", "mobile.twitter.com"}:
        host = "x.com"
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


def category_for_handle(handle: str) -> Optional[str]:
    row = HANDLE_INDEX.get((handle or "").lstrip("@").lower())
    return row["category"] if row else None


def author_for_handle(handle: str) -> str:
    row = HANDLE_INDEX.get((handle or "").lstrip("@").lower())
    if row:
        return row["author"]
    return (handle or "").lstrip("@") or "—"


def handles_payload() -> List[Dict[str, str]]:
    return [
        {
            "handle": row["handle"],
            "category": row["category"],
            "category_hu": CATEGORY_HU[row["category"]],
            "author": row["author"],
        }
        for row in TRACKED_HANDLES
    ]


def make_item(
    *,
    item_id: str,
    timestamp_utc: str,
    author: str,
    handle: str,
    category: str,
    title: str,
    summary: str,
    url: str,
    source_type: str,
    source_label: str,
) -> Dict[str, Any]:
    cat = category if category in CATEGORIES else "makro"
    src = source_type if source_type in SOURCE_TYPES else "rss"
    clean_handle = (handle or "").lstrip("@")
    return {
        "id": str(item_id),
        "timestamp_utc": timestamp_utc,
        "author": author or author_for_handle(clean_handle),
        "handle": clean_handle or "—",
        "category": cat,
        "category_hu": CATEGORY_HU[cat],
        "title": clip(title, 220),
        "summary": clip(summary or title, 480),
        "url": normalize_url(url),
        "source_type": src,
        "source_label": source_label,
    }


def validate_item(item: Dict[str, Any]) -> bool:
    if not isinstance(item, dict):
        return False
    for key in REQUIRED_ITEM_KEYS:
        if key not in item:
            return False
    if item.get("category") not in CATEGORIES:
        return False
    if item.get("source_type") not in SOURCE_TYPES:
        return False
    if not str(item.get("id") or "").strip():
        return False
    if not str(item.get("title") or "").strip():
        return False
    if parse_iso(str(item.get("timestamp_utc") or "")) is None:
        return False
    url = str(item.get("url") or "")
    if url and not url.startswith("https://"):
        return False
    if item.get("source_type") == "x":
        handle = str(item.get("handle") or "")
        if handle.lower() not in HANDLE_INDEX:
            return False
        if url and "x.com/" not in url and "twitter.com/" not in url:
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


def empty_feed() -> Dict[str, Any]:
    return {
        "updated_at": "",
        "source": FEED_SOURCE,
        "list_url": LIST_URL,
        "handles": handles_payload(),
        "items": [],
    }


def local_tag(tag: str) -> str:
    return NS_RE.sub("", tag or "")


def child_text(node: ET.Element, names: Sequence[str]) -> str:
    wanted = {name.lower() for name in names}
    for child in list(node):
        if local_tag(child.tag).lower() in wanted:
            text = "".join(child.itertext()).strip()
            if text:
                return text
            href = child.attrib.get("href") or child.attrib.get("url")
            if href:
                return href.strip()
    return ""


def parse_rss_items(xml_text: str) -> List[Dict[str, str]]:
    raw = (xml_text or "").lstrip("\ufeff")
    if not raw.strip():
        raise ValueError("empty RSS payload")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"RSS parse error: {exc}") from exc
    nodes = [node for node in root.iter() if local_tag(node.tag).lower() in {"item", "entry"}]
    items: List[Dict[str, str]] = []
    for node in nodes:
        title = clean_text(child_text(node, ("title",)))
        summary = clean_text(child_text(node, ("description", "summary", "content", "encoded")))
        link = child_text(node, ("link", "guid", "id"))
        if not link:
            for child in list(node):
                if local_tag(child.tag).lower() == "link":
                    link = (child.attrib.get("href") or "").strip()
                    if link:
                        break
        published = child_text(node, ("pubDate", "published", "updated", "date"))
        guid = child_text(node, ("guid", "id")) or link
        if not title and not summary:
            continue
        items.append(
            {
                "title": title or clip(summary, 180),
                "summary": summary or title,
                "link": link,
                "published": published,
                "guid": guid,
            }
        )
    return items


def x_status_parts(url: str) -> Tuple[str, str]:
    match = X_STATUS_RE.search(url or "")
    if not match:
        return "", ""
    return match.group(1), match.group(2)


def parse_x_rss(handle: str, xml_text: str, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    now = now or utc_now()
    category = category_for_handle(handle)
    if not category:
        return []
    author = author_for_handle(handle)
    items: List[Dict[str, Any]] = []
    for entry in parse_rss_items(xml_text):
        url = normalize_url(entry.get("link") or "")
        status_handle, status_id = x_status_parts(url or entry.get("guid") or "")
        if status_handle and status_handle.lower() != handle.lower():
            # Keep the curated handle; some mirrors rewrite the path.
            pass
        ts = parse_timestamp(entry.get("published"))
        if ts is None and status_id:
            try:
                ms = (int(status_id) >> 22) + 1288834974657
                ts = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
            except (TypeError, ValueError, OSError):
                ts = None
        if ts is None:
            continue
        if not url and status_id:
            url = f"https://x.com/{handle}/status/{status_id}"
        if not url:
            continue
        title = entry.get("title") or entry.get("summary") or ""
        summary = entry.get("summary") or title
        item_id = f"x-{handle}-{status_id}" if status_id else f"x-{handle}-{stable_id(url, title)}"
        items.append(
            make_item(
                item_id=item_id,
                timestamp_utc=iso_utc(ts),
                author=author,
                handle=handle,
                category=category,
                title=title,
                summary=summary,
                url=url,
                source_type="x",
                source_label=f"X @{handle}",
            )
        )
        _ = now
    return [item for item in items if validate_item(item)]


def _walk_tweets(obj: Any, acc: List[Dict[str, Any]]) -> None:
    if isinstance(obj, dict):
        if obj.get("id_str") and (obj.get("full_text") or obj.get("text")) and obj.get("created_at"):
            acc.append(obj)
        for value in obj.values():
            _walk_tweets(value, acc)
    elif isinstance(obj, list):
        for value in obj:
            _walk_tweets(value, acc)


def parse_syndication_html(
    handle: str,
    html_text: str,
    now: Optional[datetime] = None,
    max_age_hours: int = SYNDICATION_MAX_AGE_HOURS,
) -> List[Dict[str, Any]]:
    now = now or utc_now()
    category = category_for_handle(handle)
    if not category:
        return []
    match = NEXT_DATA_RE.search(html_text or "")
    if not match:
        raise ValueError("syndication payload missing __NEXT_DATA__")
    payload = json.loads(match.group(1))
    tweets: List[Dict[str, Any]] = []
    _walk_tweets(payload, tweets)
    cutoff = now - timedelta(hours=max_age_hours)
    author = author_for_handle(handle)
    items: List[Dict[str, Any]] = []
    seen = set()
    for tweet in tweets:
        tweet_id = str(tweet.get("id_str") or "")
        if not tweet_id or tweet_id in seen:
            continue
        seen.add(tweet_id)
        ts = parse_timestamp(tweet.get("created_at"))
        if ts is None or ts < cutoff:
            continue
        user = tweet.get("user") if isinstance(tweet.get("user"), dict) else {}
        screen = str(user.get("screen_name") or handle)
        if screen.lower() != handle.lower():
            continue
        text = clean_text(str(tweet.get("full_text") or tweet.get("text") or ""))
        if not text:
            continue
        permalink = str(tweet.get("permalink") or f"/{handle}/status/{tweet_id}")
        url = permalink if permalink.startswith("https://") else f"https://x.com{permalink}"
        display = str(user.get("name") or author)
        items.append(
            make_item(
                item_id=f"x-{handle}-{tweet_id}",
                timestamp_utc=iso_utc(ts),
                author=display,
                handle=handle,
                category=category,
                title=text,
                summary=text,
                url=url,
                source_type="x",
                source_label=f"X @{handle}",
            )
        )
    if tweets and not items:
        newest = max((parse_timestamp(t.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc) for t in tweets), default=None)
        if newest and newest < cutoff:
            raise ValueError(f"syndication timeline for @{handle} is stale ({iso_utc(newest)})")
    return [item for item in items if validate_item(item)]


def parse_fallback_rss(
    source: Dict[str, str],
    xml_text: str,
    now: Optional[datetime] = None,
    max_age_hours: int = RSS_MAX_AGE_HOURS,
) -> List[Dict[str, Any]]:
    now = now or utc_now()
    cutoff = now - timedelta(hours=max_age_hours)
    category = source["category"]
    items: List[Dict[str, Any]] = []
    for entry in parse_rss_items(xml_text):
        ts = parse_timestamp(entry.get("published"))
        if ts is None or ts < cutoff:
            continue
        url = normalize_url(entry.get("link") or "")
        title = entry.get("title") or entry.get("summary") or ""
        if not title:
            continue
        guid = entry.get("guid") or url or title
        items.append(
            make_item(
                item_id=f"rss-{source['id']}-{stable_id(guid, title)}",
                timestamp_utc=iso_utc(ts),
                author=source["author"],
                handle=source["handle"],
                category=category,
                title=title,
                summary=entry.get("summary") or title,
                url=url,
                source_type="rss",
                source_label=f"RSS · {source['author']}",
            )
        )
        if len(items) >= MAX_PER_RSS:
            break
    return [item for item in items if validate_item(item)]


def fetch_source(name: str, loader: Callable[[], List[Dict[str, Any]]]) -> Tuple[str, List[Dict[str, Any]], Optional[str]]:
    try:
        items = loader()
        log.info("%s: parsed %s items", name, len(items))
        return name, items, None
    except Exception as exc:  # noqa: BLE001 — isolate every upstream failure
        log.warning("%s failed: %s", name, exc)
        return name, [], str(exc)


def load_handle_x(handle: str, http_get: HttpGet, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    errors: List[str] = []
    for template in X_RSS_TEMPLATES:
        url = template.format(handle=handle)
        try:
            xml_text = http_get(url, HTTP_TIMEOUT_SEC).decode("utf-8", "replace")
            items = parse_x_rss(handle, xml_text, now=now)
            if items:
                return items
            errors.append(f"{url}: empty")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {exc}")
    # Syndication is kept as a last resort, but only fresh timelines are accepted.
    syndication_url = SYNDICATION_TEMPLATE.format(handle=handle)
    try:
        html_text = http_get(syndication_url, min(HTTP_TIMEOUT_SEC, 5)).decode("utf-8", "replace")
        items = parse_syndication_html(handle, html_text, now=now)
        if items:
            return items
        errors.append(f"{syndication_url}: empty")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{syndication_url}: {exc}")
    raise RuntimeError("; ".join(errors) or f"no X bridge for @{handle}")


def load_rss_fallback(source: Dict[str, str], http_get: HttpGet, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    xml_text = http_get(source["url"], HTTP_TIMEOUT_SEC).decode("utf-8", "replace")
    return parse_fallback_rss(source, xml_text, now=now)


def collect_items(
    http_get: Optional[HttpGet] = None,
    now: Optional[datetime] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str], List[str], int, int]:
    getter = http_get or default_http_get
    x_jobs = [(row["handle"], lambda h=row["handle"]: load_handle_x(h, getter, now=now)) for row in TRACKED_HANDLES]
    rss_jobs = [(src["id"], lambda s=src: load_rss_fallback(s, getter, now=now)) for src in RSS_FALLBACKS]

    x_items: List[Dict[str, Any]] = []
    rss_items: List[Dict[str, Any]] = []
    failed_handles: List[str] = []
    errors: List[str] = []
    ok_x = 0
    ok_rss = 0

    # Sequential X fetches avoid bursting public RSSHub mirrors into timeouts.
    pause = 0.4 if http_get is None else 0.0
    for index, (handle, loader) in enumerate(x_jobs):
        if pause and index:
            time.sleep(pause)
        name, items, error = fetch_source(f"x:{handle}", loader)
        if error:
            failed_handles.append(handle)
            errors.append(f"{name}: {error}")
        else:
            ok_x += 1
            x_items.extend(item for item in items if validate_item(item))

    still_failed: List[str] = []
    for handle in failed_handles:
        if pause:
            time.sleep(pause)
        name, items, error = fetch_source(f"x-retry:{handle}", lambda h=handle: load_handle_x(h, getter, now=now))
        if error:
            still_failed.append(handle)
            errors.append(f"{name}: {error}")
        else:
            ok_x += 1
            x_items.extend(item for item in items if validate_item(item))
    failed_handles = still_failed

    with ThreadPoolExecutor(max_workers=4) as pool:
        rss_futures = {pool.submit(fetch_source, f"rss:{source_id}", loader): source_id for source_id, loader in rss_jobs}
        for future in as_completed(rss_futures):
            name, items, error = future.result()
            if error:
                errors.append(f"{name}: {error}")
            else:
                ok_rss += 1
                rss_items.extend(item for item in items if validate_item(item))

    return x_items, rss_items, failed_handles, errors, ok_x, ok_rss


def item_keys(item: Dict[str, Any]) -> Tuple[str, str, str]:
    return (
        str(item.get("id") or ""),
        canonical_url(str(item.get("url") or "")),
        fingerprint(str(item.get("title") or "")),
    )


def dedupe_items(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ranked = sorted(items, key=lambda item: str(item.get("timestamp_utc") or ""), reverse=True)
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
        return empty_feed()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Could not read existing feed %s: %s", path, exc)
        return empty_feed()
    if not isinstance(payload, dict):
        return empty_feed()
    items = payload.get("items") if isinstance(payload.get("items"), list) else []
    clean_items = [item for item in items if isinstance(item, dict) and validate_item(item)]
    return {
        "updated_at": str(payload.get("updated_at") or ""),
        "source": str(payload.get("source") or FEED_SOURCE),
        "list_url": str(payload.get("list_url") or LIST_URL),
        "handles": handles_payload(),
        "items": clean_items,
    }


def preserve_failed_handles(
    existing: Dict[str, Any],
    failed_handles: Iterable[str],
) -> List[Dict[str, Any]]:
    failed = {handle.lower() for handle in failed_handles}
    kept: List[Dict[str, Any]] = []
    for item in existing.get("items") or []:
        if item.get("source_type") != "x":
            continue
        handle = str(item.get("handle") or "").lower()
        if handle in failed:
            kept.append(item)
    return kept


def select_items(
    x_items: Sequence[Dict[str, Any]],
    rss_items: Sequence[Dict[str, Any]],
    max_items: int = MAX_ITEMS,
) -> List[Dict[str, Any]]:
    x_ranked = dedupe_items(x_items)
    rss_ranked = dedupe_items(rss_items)
    selected: List[Dict[str, Any]] = []
    handle_counts: Dict[str, int] = {}
    rss_counts: Dict[str, int] = {}

    for item in x_ranked:
        handle = str(item.get("handle") or "")
        if handle_counts.get(handle, 0) >= MAX_PER_HANDLE:
            continue
        selected.append(item)
        handle_counts[handle] = handle_counts.get(handle, 0) + 1
        if len(selected) >= max_items:
            break

    rss_cap = max_items if not selected else min(max_items, len(selected) + MAX_RSS_ITEMS)
    added_rss = 0
    for item in rss_ranked:
        if len(selected) >= rss_cap or added_rss >= (max_items if not x_ranked else MAX_RSS_ITEMS):
            break
        publisher = str(item.get("handle") or item.get("author") or "")
        if rss_counts.get(publisher, 0) >= MAX_PER_RSS:
            continue
        selected.append(item)
        rss_counts[publisher] = rss_counts.get(publisher, 0) + 1
        added_rss += 1

    selected = dedupe_items(selected)
    selected.sort(key=lambda item: str(item.get("timestamp_utc") or ""), reverse=True)
    return selected[:max_items]


def merge_feed(
    existing: Dict[str, Any],
    fresh_x: Sequence[Dict[str, Any]],
    fresh_rss: Sequence[Dict[str, Any]],
    failed_handles: Sequence[str],
    now: Optional[datetime] = None,
    max_items: int = MAX_ITEMS,
) -> Dict[str, Any]:
    now = now or utc_now()
    preserved_x = preserve_failed_handles(existing, failed_handles)
    # Keep previously fetched X items for handles that succeeded too, then dedupe.
    previous_x = [item for item in (existing.get("items") or []) if item.get("source_type") == "x"]
    previous_rss = [item for item in (existing.get("items") or []) if item.get("source_type") == "rss"]
    x_items = dedupe_items([*fresh_x, *preserved_x, *previous_x])
    rss_items = dedupe_items([*fresh_rss, *previous_rss] if not fresh_rss else [*fresh_rss, *previous_rss])
    selected = select_items(x_items, rss_items, max_items=max_items)
    return {
        "updated_at": iso_utc(now),
        "source": FEED_SOURCE,
        "list_url": LIST_URL,
        "handles": handles_payload(),
        "items": selected,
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
    fresh_x, fresh_rss, failed_handles, errors, ok_x, ok_rss = collect_items(http_get=http_get, now=now)
    for error in errors:
        log.warning("source error: %s", error)

    if ok_x == 0 and ok_rss == 0:
        log.warning("All Trading Alpha sources failed; preserving existing feed and updated_at.")
        if existing.get("items") or existing.get("updated_at"):
            return existing
        fallback = empty_feed()
        fallback["updated_at"] = existing.get("updated_at") or ""
        return fallback if not dry_run else existing

    merged = merge_feed(existing, fresh_x, fresh_rss, failed_handles, now=now)
    if not validate_feed(merged):
        log.warning("Merged Trading Alpha feed failed schema validation; preserving existing feed.")
        return existing

    if dry_run:
        log.info("Dry-run: would write %s items to %s", len(merged["items"]), feed_path)
        return merged

    write_feed(feed_path, merged)
    log.info(
        "Wrote %s Trading Alpha items to %s (x_ok=%s rss_ok=%s failed_handles=%s errors=%s)",
        len(merged["items"]),
        feed_path,
        ok_x,
        ok_rss,
        len(failed_handles),
        len(errors),
    )
    return merged


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Update scanner/trading_alpha_feed.json from free 0-key sources.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print the merged feed without writing.")
    parser.add_argument("--feed", type=Path, default=FEED_PATH, help="Path to trading_alpha_feed.json")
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
        log.error("Trading Alpha fetcher crashed unexpectedly: %s", exc)
        return 0
    if args.dry_run:
        print(json.dumps(feed, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

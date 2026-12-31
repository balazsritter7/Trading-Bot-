"""Unit tests for the 0-token Trading Alpha curated feed."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import trading_alpha_fetcher as ta  # noqa: E402

NOW = datetime(2026, 12, 30, 23, 50, tzinfo=timezone.utc)

RSSHUB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Twitter @First Squawk</title>
    <item>
      <title>ECB'S SCHNABEL: INFLATION RISKS ARE TILTED TO THE UPSIDE</title>
      <description>ECB'S SCHNABEL: INFLATION RISKS ARE TILTED TO THE UPSIDE</description>
      <link>https://x.com/FirstSquawk/status/2138425436174692568</link>
      <guid>https://x.com/FirstSquawk/status/2138425436174692568</guid>
      <pubDate>Wed, 30 Dec 2026 23:40:08 GMT</pubDate>
    </item>
    <item>
      <title>WOOLWORTHS EXPECTS TO RESTORE ONLINE SHOPPING BEFORE THE END OF JANUARY</title>
      <description>WOOLWORTHS EXPECTS TO RESTORE ONLINE SHOPPING BEFORE THE END OF JANUARY</description>
      <link>https://x.com/FirstSquawk/status/2138425000000000001</link>
      <guid>https://x.com/FirstSquawk/status/2138425000000000001</guid>
      <pubDate>Wed, 30 Dec 2026 23:10:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

LOOKONCHAIN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Twitter @lookonchain</title>
    <item>
      <title>Trader bought 9,487 $wTAO ($1.1M)</title>
      <description>Trader bought 9,487 $wTAO ($1.1M)</description>
      <link>https://twitter.com/lookonchain/status/2138277578188476724</link>
      <guid>https://twitter.com/lookonchain/status/2138277578188476724</guid>
      <pubDate>Wed, 30 Dec 2026 14:14:36 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

STALE_SYNDICATION = """<!DOCTYPE html><html><head></head><body>
<script id="__NEXT_DATA__" type="application/json">
{"props":{"pageProps":{"timeline":{"entries":[{"content":{"tweet":{
  "id_str":"1850985726000972103",
  "created_at":"Mon Oct 28 19:39:21 +0000 2024",
  "full_text":"JUST IN: Police say fires set at ballot boxes",
  "permalink":"/DeItaone/status/1850985726000972103",
  "user":{"screen_name":"DeItaone","name":"Walter Bloomberg"}
}}}]}}}}
</script>
</body></html>
"""

FRESH_SYNDICATION = """<!DOCTYPE html><html><head></head><body>
<script id="__NEXT_DATA__" type="application/json">
{"props":{"pageProps":{"timeline":{"entries":[{"content":{"tweet":{
  "id_str":"2138400000000000001",
  "created_at":"Wed Dec 30 22:15:00 +0000 2026",
  "full_text":"JUST IN: Fed's Williams says policy is well positioned",
  "permalink":"/DeItaone/status/2138400000000000001",
  "user":{"screen_name":"DeItaone","name":"Walter Bloomberg"}
}}}]}}}}
</script>
</body></html>
"""

BLOOMBERG_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Bloomberg Markets</title>
    <item>
      <title>Gold slips as dollar firms</title>
      <description>Gold fell as the dollar strengthened.</description>
      <link>https://www.bloomberg.com/news/articles/2026-12-30/gold-slips</link>
      <guid>bloomberg-gold-1</guid>
      <pubDate>Wed, 30 Dec 2026 21:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

OIL_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>OilPrice</title>
    <item>
      <title>Brent holds above $70</title>
      <description>Brent crude held gains.</description>
      <link>https://oilprice.com/Energy/Oil-Prices/Brent-holds.html</link>
      <guid>oil-1</guid>
      <pubDate>Wed, 30 Dec 2026 20:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


def _http_map(mapping):
    def getter(url, timeout=8):
        if url not in mapping:
            raise TimeoutError(f"unexpected url {url}")
        value = mapping[url]
        if isinstance(value, Exception):
            raise value
        if isinstance(value, bytes):
            return value
        return str(value).encode("utf-8")

    return getter


def _all_bridge_urls(handle: str):
    urls = [template.format(handle=handle) for template in ta.X_RSS_TEMPLATES]
    urls.append(ta.SYNDICATION_TEMPLATE.format(handle=handle))
    return urls


def test_tracked_handles_and_categories():
    handles = [row["handle"] for row in ta.TRACKED_HANDLES]
    assert handles == [
        "DeItaone",
        "FirstSquawk",
        "KobeissiLetter",
        "NickTimiraos",
        "tier10k",
        "HyperliquidX",
        "lookonchain",
        "coinglass_com",
        "glassnode",
        "JavierBlas",
        "RohOnChain",
    ]
    assert ta.category_for_handle("DeItaone") == "makro"
    assert ta.category_for_handle("@lookonchain") == "kripto"
    assert ta.category_for_handle("JavierBlas") == "nyersanyag"
    assert ta.category_for_handle("RohOnChain") == "quant_ai"
    assert ta.CATEGORY_HU["quant_ai"] == "Quant / AI"


def test_parse_x_rss_tags_category_and_source_type():
    items = ta.parse_x_rss("FirstSquawk", RSSHUB_XML, now=NOW)
    assert len(items) == 2
    first = items[0]
    assert first["source_type"] == "x"
    assert first["handle"] == "FirstSquawk"
    assert first["category"] == "makro"
    assert first["category_hu"] == "Makró"
    assert first["url"] == "https://x.com/FirstSquawk/status/2138425436174692568"
    assert first["id"] == "x-FirstSquawk-2138425436174692568"
    assert ta.validate_item(first)


def test_parse_x_rss_normalizes_twitter_host_to_x():
    items = ta.parse_x_rss("lookonchain", LOOKONCHAIN_XML, now=NOW)
    assert items[0]["url"].startswith("https://x.com/lookonchain/status/")
    assert items[0]["category"] == "kripto"
    assert items[0]["source_type"] == "x"


def test_stale_syndication_is_rejected():
    with pytest.raises(ValueError, match="stale"):
        ta.parse_syndication_html("DeItaone", STALE_SYNDICATION, now=NOW)


def test_fresh_syndication_parses_as_x():
    items = ta.parse_syndication_html("DeItaone", FRESH_SYNDICATION, now=NOW)
    assert len(items) == 1
    assert items[0]["source_type"] == "x"
    assert items[0]["handle"] == "DeItaone"
    assert items[0]["category"] == "makro"
    assert "Fed" in items[0]["title"]


def test_fallback_rss_is_marked_rss_not_x():
    source = next(row for row in ta.RSS_FALLBACKS if row["id"] == "bloomberg_markets")
    items = ta.parse_fallback_rss(source, BLOOMBERG_RSS, now=NOW)
    assert len(items) == 1
    assert items[0]["source_type"] == "rss"
    assert items[0]["category"] == "makro"
    assert items[0]["source_label"].startswith("RSS")
    oil = next(row for row in ta.RSS_FALLBACKS if row["id"] == "oilprice")
    oil_items = ta.parse_fallback_rss(oil, OIL_RSS, now=NOW)
    assert oil_items[0]["category"] == "nyersanyag"
    assert oil_items[0]["source_type"] == "rss"


def test_dedupe_by_url_and_id():
    items = ta.parse_x_rss("FirstSquawk", RSSHUB_XML, now=NOW)
    clone = dict(items[0])
    clone["id"] = "other-id"
    merged = ta.dedupe_items([*items, items[0], clone])
    urls = [item["url"] for item in merged]
    assert urls.count(items[0]["url"]) == 1
    assert len(merged) == 2


def test_timeout_and_429_preserve_previous_handle_items(tmp_path: Path):
    feed_path = tmp_path / "trading_alpha_feed.json"
    existing_item = ta.make_item(
        item_id="x-FirstSquawk-111",
        timestamp_utc="2026-12-30T18:00:00Z",
        author="First Squawk",
        handle="FirstSquawk",
        category="makro",
        title="PRESERVED SQUAWK HEADLINE",
        summary="PRESERVED SQUAWK HEADLINE",
        url="https://x.com/FirstSquawk/status/111",
        source_type="x",
        source_label="X @FirstSquawk",
    )
    feed_path.write_text(
        json.dumps(
            {
                "updated_at": "2026-12-30T18:05:00Z",
                "source": ta.FEED_SOURCE,
                "list_url": ta.LIST_URL,
                "handles": ta.handles_payload(),
                "items": [existing_item],
            }
        ),
        encoding="utf-8",
    )

    mapping = {}
    for row in ta.TRACKED_HANDLES:
        handle = row["handle"]
        for url in _all_bridge_urls(handle):
            if handle == "FirstSquawk":
                mapping[url] = ta.HttpStatusError(429, url)
            elif handle == "lookonchain":
                mapping[url] = TimeoutError("bridge timeout")
            elif handle == "DeItaone":
                mapping[url] = FRESH_SYNDICATION if "syndication.twitter.com" in url else TimeoutError("rsshub down")
            else:
                mapping[url] = TimeoutError("offline")
    mapping[ta.X_RSS_TEMPLATES[0].format(handle="DeItaone")] = TimeoutError("rsshub down")
    mapping[ta.X_RSS_TEMPLATES[1].format(handle="DeItaone")] = TimeoutError("rsshub down")
    mapping[ta.SYNDICATION_TEMPLATE.format(handle="DeItaone")] = FRESH_SYNDICATION
    for source in ta.RSS_FALLBACKS:
        if source["id"] == "bloomberg_markets":
            mapping[source["url"]] = BLOOMBERG_RSS
        elif source["id"] == "oilprice":
            mapping[source["url"]] = OIL_RSS
        else:
            mapping[source["url"]] = TimeoutError("rss down")

    feed = ta.run_update(feed_path=feed_path, http_get=_http_map(mapping), now=NOW, dry_run=False)
    written = json.loads(feed_path.read_text(encoding="utf-8"))
    ids = {item["id"] for item in written["items"]}
    titles = {item["title"] for item in written["items"]}
    assert "x-FirstSquawk-111" in ids
    assert "PRESERVED SQUAWK HEADLINE" in titles
    assert any(item["handle"] == "DeItaone" and item["source_type"] == "x" for item in written["items"])
    assert any(item["source_type"] == "rss" and item["category"] == "makro" for item in written["items"])
    assert any(item["source_type"] == "rss" and item["category"] == "nyersanyag" for item in written["items"])
    assert all(item["source_type"] in {"x", "rss"} for item in written["items"])
    assert written["updated_at"] == "2026-12-30T23:50:00Z"
    assert ta.validate_feed(written)
    assert feed["items"]


def test_all_sources_fail_preserves_existing_updated_at(tmp_path: Path):
    feed_path = tmp_path / "trading_alpha_feed.json"
    existing_item = ta.make_item(
        item_id="x-JavierBlas-222",
        timestamp_utc="2026-12-28T07:53:34Z",
        author="Javier Blas",
        handle="JavierBlas",
        category="nyersanyag",
        title="Existing oil note",
        summary="Existing oil note",
        url="https://x.com/JavierBlas/status/222",
        source_type="x",
        source_label="X @JavierBlas",
    )
    original = {
        "updated_at": "2026-12-30T12:00:00Z",
        "source": "old-source",
        "list_url": ta.LIST_URL,
        "handles": ta.handles_payload(),
        "items": [existing_item],
    }
    feed_path.write_text(json.dumps(original), encoding="utf-8")

    def boom(url, timeout=8):
        raise TimeoutError("offline")

    feed = ta.run_update(feed_path=feed_path, http_get=boom, now=NOW, dry_run=False)
    written = json.loads(feed_path.read_text(encoding="utf-8"))
    assert written["updated_at"] == "2026-12-30T12:00:00Z"
    assert written["source"] == "old-source"
    assert written["items"][0]["id"] == "x-JavierBlas-222"
    assert feed["updated_at"] == "2026-12-30T12:00:00Z"


def test_main_never_exits_nonzero_on_upstream_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    feed_path = tmp_path / "trading_alpha_feed.json"
    feed_path.write_text(json.dumps(ta.empty_feed()), encoding="utf-8")

    def boom(url, timeout=8):
        raise ta.HttpStatusError(429, url)

    monkeypatch.setattr(ta, "default_http_get", boom)
    assert ta.main(["--feed", str(feed_path)]) == 0


def test_select_items_keeps_about_forty_and_caps_rss():
    x_items = []
    for index in range(30):
        x_items.append(
            ta.make_item(
                item_id=f"x-FirstSquawk-{index}",
                timestamp_utc=f"2026-12-30T{10 + (index % 10):02d}:{index:02d}:00Z",
                author="First Squawk",
                handle="FirstSquawk" if index < 10 else "DeItaone",
                category="makro",
                title=f"X headline {index}",
                summary=f"X headline {index}",
                url=f"https://x.com/FirstSquawk/status/{1000 + index}",
                source_type="x",
                source_label="X @FirstSquawk",
            )
        )
    rss_items = []
    for index in range(20):
        rss_items.append(
            ta.make_item(
                item_id=f"rss-bloomberg-{index}",
                timestamp_utc=f"2026-12-30T20:{index:02d}:00Z",
                author="Bloomberg Markets",
                handle="Bloomberg",
                category="makro",
                title=f"RSS headline {index}",
                summary=f"RSS headline {index}",
                url=f"https://www.bloomberg.com/news/{index}",
                source_type="rss",
                source_label="RSS · Bloomberg Markets",
            )
        )
    selected = ta.select_items(x_items, rss_items, max_items=40)
    assert len(selected) <= 40
    assert sum(1 for item in selected if item["source_type"] == "rss") <= ta.MAX_RSS_ITEMS
    assert any(item["source_type"] == "x" for item in selected)

"""Unit tests for the 0-token breaking news fetcher."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import breaking_news_fetcher as bn  # noqa: E402

NOW = datetime(2026, 12, 28, 15, 30, tzinfo=timezone.utc)

TREE_PAYLOAD = [
    {
        "_id": "hack-1",
        "title": "Watcher.Guru (@WatcherGuru): JUST IN: Coinbase confirms $80 million hack",
        "en": "Watcher.Guru (@WatcherGuru): JUST IN: Coinbase confirms $80 million hack",
        "url": "https://x.com/WatcherGuru/status/111#",
        "time": 1798460000000,
        "source": "Twitter",
        "kind": "hack",
        "importance": 4.6,
        "macro": False,
        "suggestions": [{"coin": "BTC"}],
        "stockSuggestions": [{"ticker": "COIN"}],
        "mainStock": "COIN",
    },
    {
        "_id": "macro-1",
        "title": "CUBA SEVERS DIPLOMATIC TIES WITH US: RODRIGUEZ",
        "en": "CUBA SEVERS DIPLOMATIC TIES WITH US: RODRIGUEZ",
        "url": "",
        "time": 1798466422382,
        "source": "Bloomberg",
        "kind": None,
        "importance": 7.3,
        "macro": None,
        "suggestions": [],
        "stockSuggestions": [],
    },
    {
        "_id": "whale-1",
        "title": "Lookonchain (@lookonchain): Whale withdrew 359.3 BTC ($17.68M) from OKX.",
        "en": "Lookonchain (@lookonchain): Whale withdrew 359.3 BTC ($17.68M) from OKX.",
        "url": "https://x.com/lookonchain/status/222",
        "time": 1798450000000,
        "source": "Twitter",
        "kind": "onchain",
        "importance": 3.5,
        "suggestions": [{"coin": "BTC"}],
    },
    {
        "_id": "noise-1",
        "title": "Cardano (@Cardano): Roundtable Talk Shorts: Crypto Protocol Security.",
        "en": "Cardano (@Cardano): Roundtable Talk Shorts: Crypto Protocol Security.",
        "url": "https://x.com/Cardano/status/333",
        "time": 1798468683345,
        "source": "Twitter",
        "kind": "opinion",
        "importance": 2.4,
    },
    {
        "_id": "old-1",
        "title": "BARRONS: Bitcoin Falls After Coinbase Hack",
        "en": "BARRONS: Bitcoin Falls After Coinbase Hack",
        "url": "https://view.tree.news/stories/abc",
        "time": 1798471262442,
        "source": "Blogs",
        "kind": "hack",
        "importance": 3.5,
        "old": True,
    },
    {
        "_id": "launch-1",
        "title": "New token launch party",
        "en": "New token launch party",
        "url": "https://example.com/launch",
        "time": 1798460000000,
        "source": "Blogs",
        "kind": "launch",
        "importance": 2.0,
    },
]

TELEGRAM_HTML = """
<div class="tgme_widget_message" data-post="WatcherGuru/16986">
  <div class="tgme_widget_message_text js-message_text">JUST IN: 🇺🇸🇨🇺 US stock market falls at open after US strikes on Cuba. <br/><br/>@WatcherGuru</div>
  <time datetime="2026-12-28T15:06:57+00:00"></time>
</div>
<div class="tgme_widget_message" data-post="WatcherGuru/16981">
  <div class="tgme_widget_message_text js-message_text">JUST IN: Senator says billionaires are "preparing for doomsday" and building bunkers.</div>
  <time datetime="2026-12-28T01:47:09+00:00"></time>
</div>
"""

SOLIDINTEL_HTML = """
<div class="tgme_widget_message" data-post="solidintel/7242">
  <div class="tgme_widget_message_text js-message_text">INTEL: CUBA CUTS DIPLOMATIC TIES WITH THE US AFTER AIR STRIKES<br/><a href="https://x.com/solidintel_x/status/2137552988931555409">Twitter</a></div>
  <time datetime="2026-12-28T14:15:26+00:00"></time>
</div>
"""

LOOKONCHAIN_HTML = """
<div class="tgme_widget_message" data-post="lookonchainchannel/11798">
  <div class="tgme_widget_message_text js-message_text">BREAKING: Mt. Gox moved 34,358 $BTC ($1.66B) in the past hour!<br/><a href="https://arkm.com/explorer/entity/mt-gox">chart</a></div>
  <time datetime="2026-12-28T05:20:35+00:00"></time>
</div>
<div class="tgme_widget_message" data-post="lookonchainchannel/11799">
  <div class="tgme_widget_message_text js-message_text">The total accounts on #TRON has reached 423.26M.</div>
  <time datetime="2026-12-28T08:59:55+00:00"></time>
</div>
"""

WHALE_HTML = """
<div class="tgme_widget_message" data-post="whale_alert_io/106732">
  <div class="tgme_widget_message_text js-message_text">🚨 7,558 $BTC (366,688,874 USD) transferred from unknown wallet to unknown wallet<br/><a href="https://whale-alert.io/transaction/bitcoin/abc">Details</a></div>
  <time datetime="2026-12-28T15:09:26+00:00"></time>
</div>
<div class="tgme_widget_message" data-post="whale_alert_io/1">
  <div class="tgme_widget_message_text js-message_text">🚨 10 $BTC (480,000 USD) transferred from unknown wallet to unknown wallet</div>
  <time datetime="2026-12-28T15:00:00+00:00"></time>
</div>
<div class="tgme_widget_message" data-post="whale_alert_io/2">
  <div class="tgme_widget_message_text js-message_text">💵 250,000,000 $USDC (249,948,022 USD) minted at USDC Treasury</div>
  <time datetime="2026-12-28T14:23:13+00:00"></time>
</div>
"""

LLAMA_PAYLOAD = [
    {
        "name": "Coinbase",
        "date": 1798156800,
        "amount": 86000000,
        "chain": ["Ethereum"],
        "classification": "Protocol Logic",
        "technique": "Deposit Logic Flaw",
        "targetType": "CEX",
        "defillamaId": "coinbase-1",
        "source": "https://www.coinbase.com/blog/security",
    },
    {
        "name": "TinyFarm",
        "date": 1798243200,
        "amount": 28000,
        "chain": ["Ethereum"],
        "targetType": "DeFi Protocol",
        "defillamaId": "tiny-1",
        "source": "",
    },
    {
        "name": "OldHack",
        "date": 1700000000,
        "amount": 90000000,
        "targetType": "CEX",
        "defillamaId": "old-1",
    },
]


def test_parse_tree_keeps_high_signal_and_schema():
    items = bn.parse_tree_news(TREE_PAYLOAD)
    ids = {item["id"] for item in items}
    assert "tree-hack-1" in ids
    assert "tree-macro-1" in ids
    assert "tree-whale-1" in ids
    assert "tree-noise-1" not in ids
    assert "tree-old-1" not in ids
    assert "tree-launch-1" not in ids
    hack = next(item for item in items if item["id"] == "tree-hack-1")
    assert hack["category"] == "hack"
    assert hack["severity"] in bn.SEVERITIES
    assert "COIN" in hack["tickers"]
    assert hack["url"] == "https://x.com/WatcherGuru/status/111"
    assert hack["source_handle"] == "@WatcherGuru"
    assert all(bn.validate_item(item) for item in items)


def test_parse_telegram_channels():
    watcher = bn.parse_telegram_html("WatcherGuru", TELEGRAM_HTML)
    assert len(watcher) == 1
    assert watcher[0]["category"] == "macro"
    assert watcher[0]["url"] == "https://t.me/WatcherGuru/16986"
    assert "doomsday" not in watcher[0]["raw_text"].lower()

    solid = bn.parse_telegram_html("solidintel", SOLIDINTEL_HTML)
    assert len(solid) == 1
    assert solid[0]["url"] == "https://x.com/solidintel_x/status/2137552988931555409"
    assert solid[0]["source_handle"] == "@solidintel"

    whales = bn.parse_telegram_html("lookonchainchannel", LOOKONCHAIN_HTML)
    assert len(whales) == 1
    assert whales[0]["category"] == "whale"
    assert "BTC" in whales[0]["tickers"]

    alerts = bn.parse_telegram_html("whale_alert_io", WHALE_HTML)
    assert len(alerts) == 1
    assert alerts[0]["category"] == "whale"
    assert alerts[0]["url"].startswith("https://whale-alert.io/")


def test_parse_llama_filters_small_and_old_hacks():
    items = bn.parse_llama_hacks(LLAMA_PAYLOAD, now=NOW)
    assert len(items) == 1
    item = items[0]
    assert item["id"] == "llama-coinbase-1"
    assert item["category"] == "hack"
    assert item["severity"] == "critical"
    assert item["url"].startswith("https://")
    assert bn.validate_item(item)


def test_classify_and_tickers():
    assert bn.classify_category("Coinbase wallet drained after exploit") == "hack"
    assert bn.classify_category("Whale moved 12,000 BTC from Mt. Gox") == "whale"
    assert bn.classify_category("Trump announces military strike on Cuba") == "macro"
    tickers = bn.extract_tickers("Bitcoin and $ETH drop after $COIN hack, oil jumps near Hormuz")
    assert "BTC" in tickers
    assert "ETH" in tickers
    assert "COIN" in tickers
    assert "OIL" in tickers
    assert bn.keep_tree_item(
        {"kind": "opinion", "source": "Twitter", "importance": 2.4},
        "Structure is what an attacker can exploit.",
        "Structure is what an attacker can exploit.",
    ) is False


def test_dedupe_by_id_url_and_text():
    first = bn.make_item(
        item_id="a",
        timestamp_utc="2026-12-28T15:00:00Z",
        source_handle="@a",
        category="hack",
        severity="high",
        title="Same headline",
        summary="Same headline about a hack",
        raw_text="Same headline about a hack",
        tickers=["BTC"],
        url="https://x.com/a/status/1",
        source_label="test",
    )
    dup_id = dict(first)
    dup_url = dict(first)
    dup_url["id"] = "b"
    dup_text = dict(first)
    dup_text["id"] = "c"
    dup_text["url"] = "https://t.me/WatcherGuru/1"
    newer = dict(first)
    newer["id"] = "d"
    newer["url"] = "https://x.com/a/status/9"
    newer["raw_text"] = "Different unique hack headline"
    newer["title_hu"] = "Hack: Different unique hack headline"
    newer["timestamp_utc"] = "2026-12-28T16:00:00Z"
    kept = bn.dedupe_items([first, dup_id, dup_url, dup_text, newer])
    assert {item["id"] for item in kept} == {"d", "a"} or {item["id"] for item in kept} == {"a", "d"}
    assert len(kept) == 2


def test_merge_keeps_newest_and_existing_recent_items():
    existing = {
        "updated_at": "2026-12-28T08:49:00Z",
        "source": "old",
        "items": [
            {
                "id": "old-keep",
                "timestamp_utc": "2026-12-28T08:48:00Z",
                "source_handle": "@FinMarketAlive",
                "category": "macro",
                "severity": "high",
                "title_hu": "Existing recent headline",
                "summary_hu": "keep me",
                "raw_text": "Existing recent headline",
                "tickers": ["BTC"],
                "url": "https://x.com/i/status/1",
                "volume_reaction_note": "note",
            },
            {
                "id": "too-old",
                "timestamp_utc": "2026-12-20T08:48:00Z",
                "source_handle": "@FinMarketAlive",
                "category": "macro",
                "severity": "medium",
                "title_hu": "Ancient headline",
                "summary_hu": "drop me",
                "raw_text": "Ancient headline",
                "tickers": [],
                "url": "https://x.com/i/status/2",
                "volume_reaction_note": "note",
            },
        ],
    }
    fresh = bn.parse_tree_news(TREE_PAYLOAD)
    merged = bn.merge_feed(existing, fresh, now=NOW, max_items=28)
    ids = [item["id"] for item in merged["items"]]
    assert merged["source"] == bn.FEED_SOURCE
    assert merged["updated_at"] == "2026-12-28T15:30:00Z"
    assert "old-keep" in ids
    assert "too-old" not in ids
    timestamps = [item["timestamp_utc"] for item in merged["items"]]
    assert timestamps == sorted(timestamps, reverse=True)
    assert bn.validate_feed(merged)


def test_schema_validation_rejects_bad_items():
    assert bn.validate_item({"id": "x"}) is False
    good = bn.parse_llama_hacks(LLAMA_PAYLOAD, now=NOW)[0]
    assert bn.validate_item(good) is True
    bad = dict(good)
    bad["category"] = "sports"
    assert bn.validate_item(bad) is False
    bad_url = dict(good)
    bad_url["url"] = "http://example.com/hack"
    assert bn.validate_item(bad_url) is False


def _http_map(mapping):
    def getter(url, timeout=12):
        if url not in mapping:
            raise TimeoutError(f"unexpected url {url}")
        value = mapping[url]
        if isinstance(value, Exception):
            raise value
        if isinstance(value, (dict, list)):
            return json.dumps(value).encode("utf-8")
        return str(value).encode("utf-8")

    return getter


def test_source_isolation_and_merge(tmp_path: Path):
    feed_path = tmp_path / "breaking_news.json"
    existing = {
        "updated_at": "2026-12-28T08:49:00Z",
        "source": "old",
        "items": [
            {
                "id": "keep-me",
                "timestamp_utc": "2026-12-28T08:48:00Z",
                "source_handle": "@FinMarketAlive",
                "category": "macro",
                "severity": "high",
                "title_hu": "Existing item",
                "summary_hu": "Existing item",
                "raw_text": "Existing item",
                "tickers": ["BTC"],
                "url": "https://x.com/i/status/99",
                "volume_reaction_note": "note",
            }
        ],
    }
    feed_path.write_text(json.dumps(existing), encoding="utf-8")
    mapping = {
        bn.TREE_URL: TREE_PAYLOAD,
        bn.LLAMA_URL: TimeoutError("llama down"),
        bn.telegram_preview_url("WatcherGuru"): TELEGRAM_HTML,
        bn.telegram_preview_url("solidintel"): TimeoutError("tg down"),
        bn.telegram_preview_url("lookonchainchannel"): LOOKONCHAIN_HTML,
        bn.telegram_preview_url("whale_alert_io"): WHALE_HTML,
    }
    feed = bn.run_update(feed_path=feed_path, http_get=_http_map(mapping), now=NOW, dry_run=False)
    written = json.loads(feed_path.read_text(encoding="utf-8"))
    assert written["updated_at"] == "2026-12-28T15:30:00Z"
    assert written["source"] == bn.FEED_SOURCE
    ids = {item["id"] for item in written["items"]}
    assert "keep-me" in ids
    assert "tree-hack-1" in ids
    assert any(item_id.startswith("tg-WatcherGuru-") for item_id in ids)
    assert bn.validate_feed(written)
    assert feed["items"]


def test_all_sources_fail_preserves_existing(tmp_path: Path):
    feed_path = tmp_path / "breaking_news.json"
    existing = {
        "updated_at": "2026-12-28T08:49:00Z",
        "source": "old-source",
        "items": [
            {
                "id": "keep-me",
                "timestamp_utc": "2026-12-28T08:48:00Z",
                "source_handle": "@FinMarketAlive",
                "category": "macro",
                "severity": "high",
                "title_hu": "Existing item",
                "summary_hu": "Existing item",
                "raw_text": "Existing item",
                "tickers": ["BTC"],
                "url": "https://x.com/i/status/99",
                "volume_reaction_note": "note",
            }
        ],
    }
    feed_path.write_text(json.dumps(existing), encoding="utf-8")

    def boom(url, timeout=12):
        raise TimeoutError("offline")

    feed = bn.run_update(feed_path=feed_path, http_get=boom, now=NOW, dry_run=False)
    written = json.loads(feed_path.read_text(encoding="utf-8"))
    assert written["updated_at"] == "2026-12-28T08:49:00Z"
    assert written["source"] == "old-source"
    assert written["items"][0]["id"] == "keep-me"
    assert feed["updated_at"] == "2026-12-28T08:49:00Z"


def test_main_never_exits_nonzero_on_upstream_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    feed_path = tmp_path / "breaking_news.json"
    feed_path.write_text(
        json.dumps({"updated_at": "2026-12-28T08:49:00Z", "source": "old", "items": []}),
        encoding="utf-8",
    )

    def boom(url, timeout=12):
        raise TimeoutError("offline")

    monkeypatch.setattr(bn, "default_http_get", boom)
    assert bn.main(["--feed", str(feed_path), "--skip-alpha"]) == 0


def test_dry_run_does_not_write(tmp_path: Path):
    feed_path = tmp_path / "breaking_news.json"
    original = {"updated_at": "2026-12-28T08:49:00Z", "source": "old", "items": []}
    feed_path.write_text(json.dumps(original), encoding="utf-8")
    mapping = {
        bn.TREE_URL: TREE_PAYLOAD,
        bn.LLAMA_URL: LLAMA_PAYLOAD,
        bn.telegram_preview_url("WatcherGuru"): TELEGRAM_HTML,
        bn.telegram_preview_url("solidintel"): SOLIDINTEL_HTML,
        bn.telegram_preview_url("lookonchainchannel"): LOOKONCHAIN_HTML,
        bn.telegram_preview_url("whale_alert_io"): WHALE_HTML,
    }
    bn.run_update(feed_path=feed_path, http_get=_http_map(mapping), now=NOW, dry_run=True)
    written = json.loads(feed_path.read_text(encoding="utf-8"))
    assert written == original

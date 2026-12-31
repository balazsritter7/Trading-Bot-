import assert from "node:assert/strict";
import test from "node:test";
import {
  formatRelativeHu,
  isNewsFeedStale,
  isXNewsUrl,
  newsLinkLabel,
  safeNewsUrl,
  TRADING_ALPHA_FILTERS,
  TRADING_ALPHA_LIST_URL,
} from "./news.ts";

test("safeNewsUrl keeps https X, Telegram, and news links", () => {
  assert.equal(safeNewsUrl("https://x.com/WatcherGuru/status/1"), "https://x.com/WatcherGuru/status/1");
  assert.equal(safeNewsUrl("https://t.me/WatcherGuru/16986"), "https://t.me/WatcherGuru/16986");
  assert.equal(
    safeNewsUrl("https://whale-alert.io/transaction/bitcoin/abc"),
    "https://whale-alert.io/transaction/bitcoin/abc",
  );
  assert.equal(safeNewsUrl("http://t.me/WatcherGuru/1"), null);
  assert.equal(safeNewsUrl("https://localhost/news"), null);
  assert.equal(safeNewsUrl("javascript:alert(1)"), null);
});

test("newsLinkLabel distinguishes X posts from other sources", () => {
  assert.equal(newsLinkLabel("https://x.com/i/status/1"), "X poszt megnyitása ↗");
  assert.equal(newsLinkLabel("https://twitter.com/lookonchain/status/1"), "X poszt megnyitása ↗");
  assert.equal(newsLinkLabel("https://t.me/solidintel/7242"), "Forrás megnyitása ↗");
  assert.equal(isXNewsUrl("https://www.x.com/foo"), true);
});

test("isNewsFeedStale flags feeds older than 60 minutes", () => {
  const now = Date.parse("2026-12-28T15:30:00Z");
  assert.equal(isNewsFeedStale("2026-12-28T15:00:00Z", now), false);
  assert.equal(isNewsFeedStale("2026-12-28T14:29:00Z", now), true);
  assert.equal(isNewsFeedStale(null, now), true);
});

test("formatRelativeHu renders compact Hungarian ages", () => {
  const now = Date.parse("2026-12-30T23:50:00Z");
  assert.equal(formatRelativeHu("2026-12-30T23:49:40Z", now), "most");
  assert.equal(formatRelativeHu("2026-12-30T23:40:00Z", now), "10 perce");
  assert.equal(formatRelativeHu("2026-12-30T21:50:00Z", now), "2 órája");
});

test("Trading Alpha filters and list URL stay Hungarian and public", () => {
  assert.deepEqual(
    TRADING_ALPHA_FILTERS.map((item) => item.label),
    ["Összes", "Makró", "Kripto", "Nyersanyag", "Quant / AI"],
  );
  assert.equal(TRADING_ALPHA_LIST_URL, "https://x.com/i/lists/2138419801756230023");
});

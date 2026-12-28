import assert from "node:assert/strict";
import test from "node:test";
import { isNewsFeedStale, isXNewsUrl, newsLinkLabel, safeNewsUrl } from "./news.ts";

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

import assert from "node:assert/strict";
import test from "node:test";
import { emptyTradingAlphaFeed, normalizeTradingAlpha } from "./tradingAlpha.ts";

test("missing Trading Alpha JSON falls back without inventing posts", () => {
  const feed = emptyTradingAlphaFeed();
  assert.equal(feed.items.length, 0);
  assert.equal(feed.handles.length, 11);
  assert.equal(feed.handles[0]?.handle, "DeItaone");
  assert.equal(feed.listUrl, "https://x.com/i/lists/2138419801756230023");
  assert.equal(feed.live, false);
});

test("normalizeTradingAlpha keeps X vs RSS labels and Hungarian categories", () => {
  const feed = normalizeTradingAlpha(
    {
      updated_at: "2026-12-30T23:50:00Z",
      source: "0-token Trading Alpha curated feed",
      list_url: "https://x.com/i/lists/2138419801756230023",
      handles: [{ handle: "FirstSquawk", category: "makro", category_hu: "Makró", author: "First Squawk" }],
      items: [
        {
          id: "x-FirstSquawk-1",
          timestamp_utc: "2026-12-30T23:40:08Z",
          author: "First Squawk",
          handle: "FirstSquawk",
          category: "makro",
          category_hu: "Makró",
          title: "ECB headline",
          summary: "ECB headline",
          url: "https://x.com/FirstSquawk/status/1",
          source_type: "x",
          source_label: "X @FirstSquawk",
        },
        {
          id: "rss-oil-1",
          timestamp_utc: "2026-12-30T20:00:00Z",
          author: "OilPrice",
          handle: "Oilprice",
          category: "nyersanyag",
          category_hu: "Nyersanyag",
          title: "Brent holds",
          summary: "Brent crude held gains.",
          url: "https://oilprice.com/Energy/Oil-Prices/Brent-holds.html",
          source_type: "rss",
          source_label: "RSS · OilPrice",
        },
        {
          id: "bad-source",
          timestamp_utc: "2026-12-30T19:00:00Z",
          title: "Should drop unlabeled source",
          category: "kripto",
          source_type: "bluesky",
        },
      ],
    },
    true,
  );
  assert.equal(feed.items.length, 2);
  assert.equal(feed.items[0]?.sourceType, "x");
  assert.equal(feed.items[0]?.categoryHu, "Makró");
  assert.equal(feed.items[1]?.sourceType, "rss");
  assert.equal(feed.items[1]?.category, "nyersanyag");
  assert.equal(feed.items[1]?.url, "https://oilprice.com/Energy/Oil-Prices/Brent-holds.html");
});

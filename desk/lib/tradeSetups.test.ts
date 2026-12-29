import assert from "node:assert/strict";
import test from "node:test";
import { badgeLabelHu, emptyTradeSetupFeed, filterTradeSetups, normalizeTradeSetups, statusLabelHu } from "./tradeSetups.ts";

test("normalizeTradeSetups falls back when the engine file is missing", () => {
  const feed = normalizeTradeSetups(null, false);
  assert.equal(feed.live, false);
  assert.equal(feed.setups.length, 0);
  assert.equal(feed.summary.activeCount, 0);
  assert.deepEqual(feed.summary, emptyTradeSetupFeed().summary);
});

test("normalizeTradeSetups maps engine JSON into desk cards", () => {
  const feed = normalizeTradeSetups(
    {
      updated_at_utc: "2026-12-28T15:30:00Z",
      paper_trading_only: true,
      summary: { active_count: 1, catalyst_count: 1, net_r: 0 },
      setups: [
        {
          id: "USO-1",
          symbol: "USO",
          asset_class: "stock",
          asset_badge: "oil",
          direction: "SHORT",
          kind: "catalyst",
          status: "WAITING_ENTRY",
          entry: 135.2,
          stop_loss: 137.16,
          tp1: 131.28,
          tp2: 129.33,
          catalyst: {
            title_hu: "Hormuzi-szoros",
            source_handle: "@FinMarketAlive",
            url: "https://x.com/i/status/1",
          },
        },
      ],
    },
    true,
  );
  assert.equal(feed.live, true);
  assert.equal(feed.setups[0]?.symbol, "USO");
  assert.equal(feed.setups[0]?.catalyst?.url, "https://x.com/i/status/1");
  assert.equal(feed.setups[0]?.grade, null);
  assert.equal(statusLabelHu("WAITING_ENTRY"), "BELÉPŐRE VÁR");
  assert.equal(badgeLabelHu("oil"), "Olaj");
});

test("normalizeTradeSetups keeps PASS WAIT FAIL regime fields", () => {
  const feed = normalizeTradeSetups(
    {
      setups: [
        {
          id: "BTC-1",
          symbol: "BTC",
          asset_class: "crypto",
          direction: "LONG",
          status: "ACTIVE",
          grade: "PASS",
          daily_trend: "UP",
          h4_trend: "UP",
          in_mid_range: false,
          grade_reasons: ["Daily: UP", "4H: UP"],
        },
      ],
    },
    true,
  );
  assert.equal(feed.setups[0]?.grade, "PASS");
  assert.equal(feed.setups[0]?.dailyTrend, "UP");
  assert.equal(feed.setups[0]?.h4Trend, "UP");
  assert.equal(feed.setups[0]?.inMidRange, false);
});

test("filterTradeSetups splits catalyst, commodity, crypto, stock, and active rows", () => {
  const feed = normalizeTradeSetups(
    {
      setups: [
        { id: "1", symbol: "USO", asset_class: "stock", asset_badge: "oil", kind: "catalyst", status: "ACTIVE", direction: "SHORT" },
        { id: "2", symbol: "BTC", asset_class: "crypto", asset_badge: "crypto", kind: "volume_only", status: "WAITING_ENTRY", direction: "LONG" },
        { id: "3", symbol: "AAPL", asset_class: "stock", asset_badge: "stock", kind: "volume_only", status: "TP1_HIT", direction: "LONG" },
      ],
    },
    true,
  );
  assert.equal(filterTradeSetups(feed.setups, "catalyst").map((row) => row.symbol).join(), "USO");
  assert.equal(filterTradeSetups(feed.setups, "commodity").map((row) => row.symbol).join(), "USO");
  assert.equal(filterTradeSetups(feed.setups, "crypto").map((row) => row.symbol).join(), "BTC");
  assert.equal(filterTradeSetups(feed.setups, "stock").map((row) => row.symbol).join(), "AAPL");
  assert.equal(filterTradeSetups(feed.setups, "active").length, 2);
});

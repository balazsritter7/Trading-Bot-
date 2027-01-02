import assert from "node:assert/strict";
import test from "node:test";
import { emptyDailyRisk, emptyHyrotraderReadiness, emptyTradeJournalFeed, normalizeDailyRisk, normalizeHyrotraderReadiness, normalizeTradeJournal, skipReasonLabelHu } from "./tradeJournal.ts";

test("normalizeTradeJournal falls back when the journal file is missing", () => {
  const feed = normalizeTradeJournal(null, false);
  assert.equal(feed.live, false);
  assert.equal(feed.entries.length, 0);
  assert.deepEqual(feed.stats.takenCount, emptyTradeJournalFeed().stats.takenCount);
});

test("normalizeDailyRisk exposes the -2% circuit breaker", () => {
  const missing = normalizeDailyRisk(null);
  assert.equal(missing.available, false);
  assert.equal(missing.dailyStopPct, emptyDailyRisk().dailyStopPct);
  const live = normalizeDailyRisk({
    day_utc: "2026-12-29",
    day_start_equity: 10000,
    daily_pnl_usd: -210,
    daily_pnl_pct: -2.1,
    daily_stop_pct: -2,
    daily_stop_triggered: true,
    blocked_today_count: 2,
  });
  assert.equal(live.available, true);
  assert.equal(live.dailyStopTriggered, true);
  assert.equal(live.blockedTodayCount, 2);
});

test("normalizeTradeJournal maps skipped and taken rows", () => {
  const feed = normalizeTradeJournal(
    {
      updated_at_utc: "2026-12-29T16:00:00Z",
      stats: { taken_count: 1, skipped_count: 1, filter_saved_r: 1, resolved_count: 2 },
      learning: { helps_hu: "A PASS segít.", resolved_count: 2 },
      entries: [
        { id: "AAA-1", symbol: "AAA", status: "TAKEN", grade: "PASS", outcome: "TP1", r_multiple: 2 },
        { id: "BBB-1", symbol: "BBB", status: "SKIPPED", grade: "FAIL", skip_reason: "FAIL", hypothetical_r: -1 },
      ],
    },
    true,
  );
  assert.equal(feed.live, true);
  assert.equal(feed.entries[0]?.grade, "PASS");
  assert.equal(feed.entries[1]?.skipReason, "FAIL");
  assert.equal(skipReasonLabelHu("DAILY_STOP"), "Napi -2% stop");
  assert.equal(skipReasonLabelHu("cooldown_after_stop"), "Stop utáni cooldown");
  assert.equal(feed.learning.helpsHu, "A PASS segít.");
});

test("normalizeHyrotraderReadiness falls back without inventing metrics", () => {
  const missing = normalizeHyrotraderReadiness(null);
  assert.equal(missing.available, false);
  assert.equal(missing.status, emptyHyrotraderReadiness().status);
  const live = normalizeHyrotraderReadiness({
    status: "FIGYELEM",
    cumulative_return_pct: 1.2,
    worst_daily_dd_pct: -0.4,
    trading_days: 2,
    open_notional_usd: 1500,
    notional_cap_usd: 20000,
  });
  assert.equal(live.available, true);
  assert.equal(live.status, "FIGYELEM");
  assert.equal(live.tradingDays, 2);
  assert.equal(skipReasonLabelHu("MAX_EXPOSURE_2X"), "2,0× kitettségi plafon");
});

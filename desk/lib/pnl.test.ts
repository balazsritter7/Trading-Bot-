import assert from "node:assert/strict";
import test from "node:test";
import {
  directionalMovePct,
  formatSignedR,
  formatSignedUsd,
  HYRO_R_USD,
  impliedUsdFromR,
  livePnlView,
  rMultipleFromPrices,
  positionPnlView,
  setupPnlBadgeLabel,
  setupPnlView,
} from "./pnl.ts";
import type { TradeSetup } from "./types.ts";

function setup(partial: Partial<TradeSetup> & Pick<TradeSetup, "status" | "direction">): TradeSetup {
  return {
    id: "TEST-1",
    symbol: "TAO",
    assetClass: "crypto",
    assetBadge: "crypto",
    kind: "volume_only",
    createdAtUtc: "2027-01-01T21:00:00Z",
    updatedAtUtc: "2027-01-02T00:00:00Z",
    expiresAtUtc: null,
    barTimeUtc: "2027-01-01T21:00:00Z",
    filledAtUtc: "2027-01-01T21:00:00Z",
    fillPrice: 146.43,
    closedAtUtc: null,
    spikeClose: 146.43,
    atr: 1,
    volRatio: 3,
    barReturnPct: -1,
    entry: 146.43,
    stopLoss: 149.8,
    tp1: 139.69,
    tp2: 136.32,
    riskPct: 2.3,
    tp1Pct: 4.6,
    tp2Pct: 6.9,
    invalidationNoteHu: "",
    currentPrice: 143.025,
    unrealizedR: 1.008,
    realizedR: null,
    catalyst: null,
    grade: "PASS",
    dailyTrend: "DOWN",
    h4Trend: "DOWN",
    inMidRange: false,
    gradeReasons: [],
    regime: null,
    ...partial,
  };
}

test("directionalMovePct is positive for a winning LONG and SHORT", () => {
  assert.equal(directionalMovePct("LONG", 100, 110), 10);
  assert.equal(directionalMovePct("SHORT", 100, 90), 10);
  assert.equal(directionalMovePct("Short", 100, 110), -10);
});

test("directionalMovePct never invents a move when a price is missing", () => {
  assert.equal(directionalMovePct("LONG", 100, null), null);
  assert.equal(directionalMovePct("SHORT", null, 90), null);
  assert.equal(directionalMovePct("LONG", 0, 10), null);
});

test("signed USD and R labels stay high-contrast and explicit", () => {
  assert.equal(formatSignedUsd(12.34), "+$12,34");
  assert.equal(formatSignedUsd(-8.1), "-$8,10");
  assert.equal(formatSignedUsd(0), "$0,00");
  assert.equal(formatSignedUsd(null), "—");
  assert.equal(formatSignedR(0.32), "+0,32R");
  assert.equal(formatSignedR(-1), "-1,00R");
});

test("HyroTrader paper risk unit is $50 per 1R", () => {
  assert.equal(HYRO_R_USD, 50);
  assert.equal(impliedUsdFromR(0.32), 16);
  assert.equal(impliedUsdFromR(-1), -50);
  assert.equal(impliedUsdFromR(null), null);
});

test("position PnL view renders both signed dollars and percent", () => {
  const view = positionPnlView(16, 1.25);
  assert.equal(view.usdLabel, "+$16,00");
  assert.equal(view.pctLabel, "+1,25%");
  assert.equal(view.badgeText, "+$16,00 · +1,25%");
  assert.equal(view.toneClass, "pnl-pos");
  assert.equal(view.missing, false);

  const loss = positionPnlView(-4.76, -0.08);
  assert.equal(loss.badgeText, "-$4,76 · -0,08%");
  assert.equal(loss.toneClass, "pnl-neg");
});

test("ACTIVE setup live PnL uses fill to current, R, and $50 risk unit", () => {
  const view = setupPnlView(setup({ status: "ACTIVE", direction: "SHORT" }));
  assert.equal(view.live, true);
  assert.ok(view.pct !== null && view.pct > 2);
  assert.equal(view.r, 1.008);
  assert.equal(view.usd, 1.008 * 50);
  assert.equal(view.usdLabel, "+$50,40");
  assert.equal(view.rLabel, "+1,01R");
  assert.match(view.pctLabel, /^\+/);
  assert.match(view.badgeText, /\+\$50,40/);
  assert.match(view.badgeText, /%/);
  assert.match(view.badgeText, /\+1,01R/);
  assert.equal(view.riskNote, "(0,5% risk)");
  assert.equal(setupPnlBadgeLabel(setup({ status: "ACTIVE", direction: "SHORT" })), "Élő PnL");
});

test("SHORT setup percent is inverted and missing currentPrice is not invented", () => {
  const live = setupPnlView(
    setup({
      status: "ACTIVE",
      direction: "SHORT",
      fillPrice: 100,
      entry: 100,
      currentPrice: 90,
      unrealizedR: 0.5,
    }),
  );
  assert.equal(live.pct, 10);

  const missing = setupPnlView(
    setup({
      status: "ACTIVE",
      direction: "LONG",
      currentPrice: null,
      unrealizedR: 0.32,
    }),
  );
  assert.equal(missing.pct, null);
  assert.equal(missing.pctLabel, "—");
  assert.equal(missing.usd, 16);
  assert.equal(missing.rLabel, "+0,32R");
});

test("TP1_HIT keeps live PnL from current price and closed setups show realized PnL", () => {
  const tp1 = setupPnlView(
    setup({
      status: "TP1_HIT",
      direction: "SHORT",
      fillPrice: 1568.7,
      entry: 1568.7,
      stopLoss: 1605.4,
      currentPrice: 1494.55,
      unrealizedR: 2,
      realizedR: 2,
      tp1: 1494.55,
    }),
  );
  assert.equal(tp1.live, true);
  assert.ok(tp1.r !== null && tp1.r > 1.9);
  assert.ok(tp1.usd !== null && tp1.usd > 0);
  assert.ok(tp1.pct !== null && tp1.pct > 0);
  assert.equal(setupPnlBadgeLabel(setup({ status: "TP1_HIT", direction: "SHORT" })), "Élő PnL");

  const retrace = setupPnlView(
    setup({
      status: "TP1_HIT",
      direction: "SHORT",
      fillPrice: 2.597,
      entry: 2.597,
      stopLoss: 2.7,
      currentPrice: 2.6063,
      unrealizedR: 2,
      realizedR: 2,
    }),
  );
  assert.ok(retrace.pct !== null && retrace.pct < 0);
  assert.ok(retrace.r !== null && retrace.r < 0);
  assert.ok(retrace.usd !== null && retrace.usd < 0);
  assert.equal(retrace.toneClass, "pnl-neg");

  const stopped = setupPnlView(
    setup({
      status: "STOPPED",
      direction: "LONG",
      fillPrice: 100,
      entry: 100,
      stopLoss: 95,
      currentPrice: 94,
      unrealizedR: -1,
      realizedR: -1,
    }),
  );
  assert.equal(stopped.live, false);
  assert.equal(stopped.r, -1);
  assert.equal(stopped.usd, -50);
  assert.equal(stopped.pct, -5);
  assert.equal(setupPnlBadgeLabel(setup({ status: "STOPPED", direction: "LONG" })), "Realizált PnL");
});

test("WAITING_ENTRY does not invent live PnL", () => {
  const view = setupPnlView(
    setup({
      status: "WAITING_ENTRY",
      direction: "LONG",
      fillPrice: null,
      filledAtUtc: null,
      currentPrice: 150,
      unrealizedR: 0,
    }),
  );
  assert.equal(view.missing, true);
  assert.equal(view.badgeText, "—");
});

test("rMultipleFromPrices uses stop distance and never invents a missing mark", () => {
  assert.equal(rMultipleFromPrices("LONG", 100, 95, 110), 2);
  assert.equal(rMultipleFromPrices("SHORT", 100, 105, 90), 2);
  assert.equal(rMultipleFromPrices("SHORT", 100, 105, null), null);
});

test("livePnlView badge text always includes available signed figures", () => {
  const view = livePnlView({ usd: 42.5, pct: 1.14, r: 0.85, riskNote: "(0,5% risk)" });
  assert.equal(view.usdLabel, "+$42,50");
  assert.match(view.pctLabel, /^\+/);
  assert.equal(view.rLabel, "+0,85R");
  assert.equal(view.badgeText, "+$42,50 · +1,14% · +0,85R");
});

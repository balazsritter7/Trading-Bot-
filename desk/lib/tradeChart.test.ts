import assert from "node:assert/strict";
import test from "node:test";
import { reconstructHlRoundTrips } from "./hlRoundTrip.ts";
import type { HlTrade } from "./types.ts";

function fill(partial: Partial<HlTrade> & Pick<HlTrade, "timestampUtc" | "coin" | "side" | "qty" | "fillPx">): HlTrade {
  return {
    rebalanceDateUtc: "2026-12-22",
    midPx: partial.fillPx,
    spreadBps: 0,
    slippageBps: 0,
    notionalUsd: partial.qty * partial.fillPx,
    feeUsd: 0,
    realizedPnlUsd: 0,
    reason: "OPEN",
    ...partial,
  };
}

test("reconstructHlRoundTrips finds closed SOL rotation and open HYPE", () => {
  const trades: HlTrade[] = [
    fill({ timestampUtc: "2026-12-23T00:28:47Z", coin: "SOL", side: "SELL", qty: 30, fillPx: 60 }),
    fill({ timestampUtc: "2026-12-23T00:28:47Z", coin: "HYPE", side: "BUY", qty: 40, fillPx: 67.65 }),
    fill({
      timestampUtc: "2026-12-26T17:08:42Z",
      coin: "SOL",
      side: "BUY",
      qty: 30,
      fillPx: 60.09,
      realizedPnlUsd: -4.4,
      reason: "CLOSE_ROTATION",
    }),
    fill({
      timestampUtc: "2026-12-24T00:26:36Z",
      coin: "HYPE",
      side: "SELL",
      qty: 1.32,
      fillPx: 68.36,
      realizedPnlUsd: 0.94,
      reason: "REBALANCE",
    }),
  ];
  const sol = reconstructHlRoundTrips(trades, "SOL");
  assert.equal(sol.length, 1);
  assert.equal(sol[0]?.closed, true);
  assert.equal(sol[0]?.side, "SHORT");
  assert.equal(sol[0]?.entryPx, 60);
  assert.equal(sol[0]?.exitPx, 60.09);
  const hype = reconstructHlRoundTrips(trades, "HYPE");
  assert.equal(hype.length, 1);
  assert.equal(hype[0]?.closed, false);
  assert.equal(hype[0]?.side, "LONG");
  assert.equal(hype[0]?.entryAtUtc, "2026-12-23T00:28:47Z");
});

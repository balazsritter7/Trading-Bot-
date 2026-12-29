import assert from "node:assert/strict";
import test from "node:test";
import { buildScannerMoverChartModel, buildScannerSpikeChartModel } from "./scannerChart.ts";
import type { DeskPayload } from "./types.ts";

function scannerDesk(): DeskPayload {
  return {
    scanner: {
      spikes: [
        {
          symbol: "STRK",
          assetClass: "crypto",
          direction: "UP",
          volRatio: 9.18,
          barReturnPct: 5.681,
          price: 0.05711,
          entry: 0.0564957,
          stop: 0.0546529,
          target: 0.0601814,
          barTimeUtc: "2026-12-29T13:00:00Z",
          alertedAtUtc: null,
        },
        {
          symbol: "ASML",
          assetClass: "stock",
          direction: "UP",
          volRatio: 2.17,
          barReturnPct: 1.4,
          price: 1372.53,
          entry: 1368.04,
          stop: 1354.56,
          target: 1395,
          barTimeUtc: "2026-12-28T14:30:00Z",
          alertedAtUtc: "2026-12-28T14:45:29Z",
        },
      ],
      currentSpikes: [],
      historyAlerts: [],
      alerts: [],
      topMovers: [
        { symbol: "MEGA", assetClass: "crypto", volRatio: 49.577, barReturnPct: 5.748 },
        { symbol: "STRK", assetClass: "crypto", volRatio: 9.18, barReturnPct: 5.681 },
        { symbol: "SMH", assetClass: "stock", volRatio: 2.4, barReturnPct: -1.2 },
      ],
      top5: [{ symbol: "MEGA", assetClass: "crypto", volRatio: 49.577, barReturnPct: 5.748 }],
      paperPositions: [],
      paperFills: [],
      paperClosedTrades: [],
    },
  } as unknown as DeskPayload;
}

test("scanner spike chart plots Belépő, Stop and Célár 2R for crypto and stocks", () => {
  const data = scannerDesk();
  const crypto = buildScannerSpikeChartModel(data, "STRK", "2026-12-29T13:00:00Z");
  assert.equal(crypto.strategy, "scanner");
  assert.equal(crypto.assetClass, "crypto");
  assert.equal(crypto.side, "LONG");
  assert.equal(crypto.entryPx, 0.0564957);
  assert.equal(crypto.stopPx, 0.0546529);
  assert.equal(crypto.tp1Px, 0.0601814);
  assert.equal(crypto.stopLabel, "Stop");
  assert.equal(crypto.tp1Label, "Célár 2R");
  assert.equal(crypto.entryPending, false);
  assert.match(crypto.fillNote ?? "", /végrehajtható záróáron/);
  const stock = buildScannerSpikeChartModel(data, "ASML", "2026-12-28T14:30:00Z");
  assert.equal(stock.assetClass, "stock");
  assert.equal(stock.entryPx, 1368.04);
  assert.equal(stock.stopLabel, "Stop");
  assert.equal(stock.tp1Label, "Célár 2R");
});

test("scanner mover chart opens candles and reuses spike levels when present", () => {
  const data = scannerDesk();
  const mega = buildScannerMoverChartModel(data, "MEGA", "crypto");
  assert.equal(mega.strategyName, "Szkenner forgalom");
  assert.equal(mega.assetClass, "crypto");
  assert.equal(mega.side, "LONG");
  assert.equal(mega.entryPx, null);
  assert.equal(mega.stopPx, null);
  const strk = buildScannerMoverChartModel(data, "STRK", "crypto");
  assert.equal(strk.entryPx, 0.0564957);
  assert.equal(strk.stopPx, 0.0546529);
  assert.equal(strk.tp1Px, 0.0601814);
  const smh = buildScannerMoverChartModel(data, "SMH", "stock");
  assert.equal(smh.assetClass, "stock");
  assert.equal(smh.side, "SHORT");
});

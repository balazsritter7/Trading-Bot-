import assert from "node:assert/strict";
import test from "node:test";
import {
  binanceSymbol,
  buildPriceLevels,
  buildTradeMarkers,
  candlePriceFormat,
  classifyMarket,
  defaultInterval,
  nearestCandleTime,
  parseBinanceKlines,
  parseCandleSnapshot,
  parseStooqCsv,
  parseYahooChart,
  resampleCandles,
  tradingViewSymbol,
  tradingViewUrl,
} from "./candles.ts";
import { parseCandleQuery } from "./candles.ts";

test("symbol mapping sends crypto to Hyperliquid and stocks to plain tickers", () => {
  assert.equal(classifyMarket("HYPE"), "crypto");
  assert.equal(classifyMarket("BIL"), "stock");
  assert.equal(classifyMarket("USO", "stock"), "stock");
  assert.equal(classifyMarket("VVV", "crypto"), "crypto");
  assert.equal(tradingViewSymbol("HYPE", "crypto"), "HYPERLIQUID:HYPEUSD");
  assert.equal(tradingViewSymbol("BIL", "stock"), "BIL");
  assert.equal(tradingViewUrl("UUP", "stock"), "https://www.tradingview.com/chart/?symbol=UUP");
  assert.equal(binanceSymbol("DOGE"), "DOGEUSDT");
});

test("candle parsers normalize Hyperliquid, Yahoo, Binance and Stooq payloads", () => {
  assert.equal(parseCandleSnapshot([{ t: 1, o: 1, h: 2, l: 0.5, c: 1.5 }]).length, 1);
  assert.equal(parseCandleSnapshot([{ t: 1, o: 1, h: 2, l: 0, c: 1.5 }]).length, 0);
  assert.equal(parseCandleSnapshot({ bad: true }).length, 0);
  const yahoo = parseYahooChart({
    chart: {
      result: [
        {
          timestamp: [1_700_000_000, 1_700_003_600],
          indicators: { quote: [{ open: [10, 11], high: [12, 13], low: [9, 10], close: [11, 12] }] },
        },
      ],
    },
  });
  assert.equal(yahoo.length, 2);
  assert.equal(yahoo[0]?.t, 1_700_000_000_000);
  assert.equal(parseBinanceKlines([[1_700_000_000_000, "1", "2", "0.5", "1.5"]]).length, 1);
  const stooq = parseStooqCsv("Date,Open,High,Low,Close,Volume\n2026-12-26,91,92,90,91.3,1000\n");
  assert.equal(stooq[0]?.c, 91.3);
});

test("4h resample and default timeframe frame the trade", () => {
  const hourly = [
    { t: Date.parse("2026-12-28T00:00:00Z"), o: 1, h: 2, l: 1, c: 1.5 },
    { t: Date.parse("2026-12-28T01:00:00Z"), o: 1.5, h: 3, l: 1.4, c: 2 },
    { t: Date.parse("2026-12-28T04:00:00Z"), o: 2, h: 2.2, l: 1.8, c: 2.1 },
  ];
  const fourHour = resampleCandles(hourly, "4h");
  assert.equal(fourHour.length, 2);
  assert.equal(fourHour[0]?.h, 3);
  assert.equal(defaultInterval("2026-12-28T08:00:00Z", "2026-12-28T13:45:00Z"), "15m");
  assert.equal(defaultInterval("2026-12-23T00:28:47Z", null, Date.parse("2026-12-28T16:00:00Z")), "1h");
  assert.equal(defaultInterval("2026-12-26T18:10:23Z", null, Date.parse("2026-12-28T16:00:00Z"), "stock"), "1d");
});

test("markers pin entry and exit to the containing candle", () => {
  const candles = [
    { t: Date.parse("2026-12-28T08:00:00Z"), o: 32, h: 33, l: 31.5, c: 32.4 },
    { t: Date.parse("2026-12-28T09:00:00Z"), o: 32.4, h: 33.6, l: 32.2, c: 33.4 },
  ];
  assert.equal(nearestCandleTime(candles, Date.parse("2026-12-28T08:48:54Z")), candles[0]?.t);
  const markers = buildTradeMarkers({
    candles,
    side: "SHORT",
    entryPx: 32.54,
    entryAtUtc: "2026-12-28T08:48:54Z",
    exitPx: 33.48,
    exitAtUtc: "2026-12-28T09:10:00Z",
    exitLabel: "stop",
  });
  assert.equal(markers[0]?.text.startsWith("Belépő @"), true);
  assert.equal(markers[0]?.text.includes("USD"), true);
  assert.equal(markers[0]?.shape, "arrowDown");
  assert.equal(markers[1]?.text.includes("Kilépő @"), true);
  assert.equal(markers[1]?.text.includes("stop"), true);
  const levels = buildPriceLevels({ entryPx: 32.54, exitPx: 33.48, stopPx: 33.46, tp1Px: 30.74, tp2Px: null });
  assert.deepEqual(
    levels.map((level) => level.title),
    ["Belépő", "Kilépő", "SL", "TP1"],
  );
  const scannerLevels = buildPriceLevels({
    entryPx: 0.0565,
    exitPx: null,
    stopPx: 0.0547,
    tp1Px: 0.0602,
    tp2Px: null,
    stopTitle: "Stop",
    tp1Title: "Célár 2R",
  });
  assert.deepEqual(
    scannerLevels.map((level) => level.title),
    ["Belépő", "Stop", "Célár 2R"],
  );
  assert.equal(candlePriceFormat([0.0565, 0.0547, 0.0602]).precision, 4);
  assert.equal(candlePriceFormat([0.0034]).precision, 6);
  assert.equal(candlePriceFormat([1372.53]).precision, 2);
});

test("candle query validation rejects bad symbols and oversized windows", () => {
  const bad = parseCandleQuery(new URL("https://desk.local/api/candles?symbol=???&interval=1h"));
  assert.equal("error" in bad, true);
  const ok = parseCandleQuery(
    new URL("https://desk.local/api/candles?symbol=BIL&market=stock&interval=1h&start=1&end=1000"),
  );
  assert.equal("error" in ok, false);
  if (!("error" in ok)) {
    assert.equal(ok.symbol, "BIL");
    assert.equal(ok.market, "stock");
  }
});

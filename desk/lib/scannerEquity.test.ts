import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { buildScannerEquityCurve, scannerStartingEquityUsd } from "./scannerEquity.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");

test("scanner paper book starts at 10000 and keeps a short equity history", () => {
  const book = JSON.parse(readFileSync(join(root, "scanner/paper_portfolio.json"), "utf8"));
  assert.equal(scannerStartingEquityUsd(book), 10000);
  const curve = buildScannerEquityCurve(book);
  assert.ok(curve.length >= 1);
  assert.equal(curve[0]?.equityUsd, 10000);
  assert.equal(curve[curve.length - 1]?.equityUsd, book.equity_usd);
});

test("one stored point still draws from the 10000 baseline", () => {
  const curve = buildScannerEquityCurve({
    paper_trading_only: true,
    starting_equity_usd: 10000,
    equity_usd: 10000,
    created_at_utc: "2026-12-27T16:40:00Z",
    updated_at_utc: "2026-12-29T13:45:36Z",
    equity_history: [{ timestamp_utc: "2026-12-27T16:40:00Z", equity_usd: 10000 }],
  });
  assert.equal(curve.length, 1);
  assert.equal(curve[0]?.equityUsd, 10000);
  assert.equal(curve[0]?.returnPct, 0);
});

test("live equity is appended when it diverges from the last stored point", () => {
  const curve = buildScannerEquityCurve({
    paper_trading_only: true,
    starting_equity_usd: 10000,
    equity_usd: 9926.59,
    peak_equity_usd: 10000,
    updated_at_utc: "2026-12-29T13:45:36Z",
    equity_history: [{ timestamp_utc: "2026-12-27T16:40:00Z", equity_usd: 10000 }],
  });
  assert.equal(curve.length, 2);
  assert.equal(curve[0]?.equityUsd, 10000);
  assert.equal(curve[1]?.equityUsd, 9926.59);
  assert.ok((curve[1]?.returnPct ?? 0) < 0);
});

test("missing history falls back to starting equity without inventing trades", () => {
  const curve = buildScannerEquityCurve({
    paper_trading_only: true,
    starting_equity_usd: 10000,
    equity_usd: 10000,
    created_at_utc: "2026-12-27T16:40:00Z",
  });
  assert.equal(curve.length, 1);
  assert.equal(curve[0]?.timestampUtc, "2026-12-27T16:40:00Z");
  assert.equal(curve[0]?.equityUsd, 10000);
});

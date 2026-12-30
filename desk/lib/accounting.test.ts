import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { equityIdentity, reconstructLedger, type LedgerFill } from "./hlLedger.ts";
import { decisionRiskOff, ewmaZ, MODEL_VERSION } from "./macroMath.ts";
import { currentEntryFill, parseCandleSnapshot, tradingViewSymbol } from "./positionEntry.ts";

import { detectEquityBreaks, evaluateBrokerSnapshot, reconstructFilledPositions, reconcileAccount } from "./vmasterReconcile.ts";
import { PAPER_START, PAPER_TARGET, targetDaysBetween } from "./goLive.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");

function parseCsv(text: string): Record<string, string>[] {
  const lines = text.trim().split(/\r?\n/);
  const headers = lines[0].split(",");
  return lines.slice(1).map((line) => {
    const cols = line.split(",");
    return Object.fromEntries(headers.map((header, index) => [header, cols[index] ?? ""]));
  });
}

test("frozen HL sample has 4 closes, 6 open positions, 27 fills", () => {
  const rows = parseCsv(readFileSync(join(root, "tests/fixtures/hl_trades_2026-12-27T053120Z.csv"), "utf8"));
  const fills: LedgerFill[] = rows.map((row) => ({
    timestampUtc: row.timestamp_utc,
    coin: row.coin,
    side: row.side,
    qty: Number(row.qty),
    fillPx: Number(row.fill_px),
    feeUsd: Number(row.fee_usd),
    realizedPnlUsd: Number(row.realized_pnl_usd),
    reason: row.reason,
  }));
  const ledger = reconstructLedger(fills);
  assert.equal(ledger.executionCount, 27);
  assert.equal(ledger.nonzeroRealizationCount, 17);
  assert.equal(ledger.closedTrades.length, 4);
  assert.equal(Object.keys(ledger.openPositions).length, 6);
  assert.equal(ledger.winningClosed, 0);
  assert.equal(ledger.sampleNote, "kis minta");
  assert.equal(ledger.profitFactor, null);
});

test("equity identity holds on frozen portfolio", () => {
  const portfolio = JSON.parse(readFileSync(join(root, "tests/fixtures/hl_portfolio_2026-12-27T053120Z.json"), "utf8"));
  const equity = equityIdentity(
    portfolio.starting_capital_usd,
    portfolio.realized_pnl_usd,
    portfolio.cumulative_fees_usd,
    portfolio.cumulative_funding_usd,
    portfolio.unrealized_pnl_usd,
  );
  assert.ok(Math.abs(equity - portfolio.equity_usd) < 0.01);
});

test("macro sine sample stays below 60 at full precision", () => {
  const values = Array.from({ length: 252 }, (_, i) => 100 + 4 * Math.sin(i / 9 + 0.838));
  const z = ewmaZ(values, 10, 126, 60, 4);
  const last = z[z.length - 1];
  assert.ok(Math.abs(last - -0.2305032409824472) < 1e-9);
  const logits = [1, 1, -1, -1].map((growth) => (last * growth) / 1.15);
  const peak = Math.max(...logits);
  const exps = logits.map((value) => Math.exp(value - peak));
  const total = exps.reduce((sum, value) => sum + value, 0);
  const riskOff = ((exps[2] + exps[3]) / total) * 100;
  assert.ok(riskOff < 60);
  assert.equal(decisionRiskOff(riskOff, true), false);
  assert.equal(MODEL_VERSION, "macro-ewma-pandas-unbiased-v1");
});

test("submitted vmaster journal rows are not fills", () => {
  const rows = parseCsv(readFileSync(join(root, "tests/fixtures/vmaster_journal_2026-12-27.csv"), "utf8"));
  const positions = reconstructFilledPositions(
    rows.map((row) => ({ symbol: row.symbol, side: row.side, qty: Number(row.qty) })),
  );
  assert.deepEqual(positions, {});
});

test("unexplained vmaster break is flagged, confirmed loss is not", () => {
  const state = JSON.parse(readFileSync(join(root, "tests/fixtures/vmaster_state_2026-12-27.json"), "utf8"));
  const breaks = detectEquityBreaks(state.equity_history);
  assert.ok(breaks.some((item) => item.reason === "unexplained_breakpoint"));
  const confirmed = detectEquityBreaks([
    { date: "2026-12-22", equity: 10000 },
    { date: "2026-12-23", equity: 4000, brokerConfirmedLoss: true },
  ]);
  assert.equal(confirmed.length, 0);
});

test("missing broker data needs reconciliation", () => {
  const result = reconcileAccount({ brokerEquity: null, cash: null, positionsValue: null });
  assert.equal(result.equityUsd, null);
  assert.equal(result.status, "Egyeztetés szükséges");
});

test("verified broker snapshot reconciles cash plus positions", () => {
  const state = JSON.parse(readFileSync(join(root, "vmaster/state.json"), "utf8"));
  const breaks = detectEquityBreaks(state.equity_history);
  const result = evaluateBrokerSnapshot(state.broker_snapshot);
  assert.equal(breaks.length, 0);
  assert.equal(result.ok, true);
  assert.equal(typeof result.equityUsd, "number");
  assert.equal((result.equityUsd ?? 0) > 0, true);
  assert.equal((result.cashUsd ?? -1) >= 0, true);
  assert.equal(Math.abs((result.cashUsd ?? 0) + (result.positionsValue ?? 0) - (result.equityUsd ?? 0)) <= 1, true);
  assert.equal(state.starting_equity_usd, 10000);
  assert.equal(state.equity_history[0].equity, 10000);
});

test("three paper strategies each start at 10000", () => {
  const vmaster = JSON.parse(readFileSync(join(root, "vmaster/state.json"), "utf8"));
  const hyperliquid = JSON.parse(readFileSync(join(root, "hyperliquid_bot/state/portfolio.json"), "utf8"));
  const scanner = JSON.parse(readFileSync(join(root, "scanner/paper_portfolio.json"), "utf8"));
  const journal = parseCsv(readFileSync(join(root, "vmaster/paper_journal.csv"), "utf8"));
  assert.equal(vmaster.starting_equity_usd, 10000);
  assert.equal(hyperliquid.starting_capital_usd, 10000);
  assert.equal(scanner.starting_equity_usd, 10000);
  assert.equal(vmaster.starting_equity_usd + hyperliquid.starting_capital_usd + scanner.starting_equity_usd, 30000);
  assert.ok(journal.every((row) => Number(row.notional) < 10000));
});

test("invalid broker snapshot stays unreconciled", () => {
  const missing = evaluateBrokerSnapshot(null);
  assert.equal(missing.ok, false);
  assert.equal(missing.equityUsd, null);
  const mismatch = evaluateBrokerSnapshot({
    source: "alpaca_paper",
    equity_usd: 10000.91,
    cash_usd: 66.38,
    buying_power_usd: 10067.29,
    last_equity_usd: 10000.0,
    reconciled_at_utc: "2026-12-28T15:42:07Z",
    positions: [{ symbol: "BIL", qty: 68, market_value_usd: 1000, unrealized_pnl_usd: 0, side: "Long" }],
  });
  assert.equal(mismatch.ok, false);
  assert.equal(mismatch.equityUsd, null);
  assert.equal(mismatch.status, "Egyeztetés szükséges");
});

test("hyperliquid entry fill is the open that started the current position", () => {
  const entry = currentEntryFill(
    [
      {
        timestampUtc: "2026-12-23T00:28:47Z",
        rebalanceDateUtc: "2026-12-22",
        coin: "SUI",
        side: "SELL",
        qty: 10,
        fillPx: 1,
        midPx: 1,
        spreadBps: 0,
        slippageBps: 0,
        notionalUsd: 10,
        feeUsd: 0,
        realizedPnlUsd: 0,
        reason: "OPEN",
      },
      {
        timestampUtc: "2026-12-24T00:26:36Z",
        rebalanceDateUtc: "2026-12-23",
        coin: "SUI",
        side: "BUY",
        qty: 10,
        fillPx: 1.1,
        midPx: 1.1,
        spreadBps: 0,
        slippageBps: 0,
        notionalUsd: 11,
        feeUsd: 0,
        realizedPnlUsd: -1,
        reason: "CLOSE_ROTATION",
      },
      {
        timestampUtc: "2026-12-26T17:08:42Z",
        rebalanceDateUtc: "2026-12-25",
        coin: "SUI",
        side: "SELL",
        qty: 8,
        fillPx: 0.9,
        midPx: 0.9,
        spreadBps: 0,
        slippageBps: 0,
        notionalUsd: 7.2,
        feeUsd: 0,
        realizedPnlUsd: 0,
        reason: "OPEN",
      },
    ],
    "SUI",
  );
  assert.equal(entry?.timestampUtc, "2026-12-26T17:08:42Z");
  assert.equal(entry?.fillPx, 0.9);
  assert.equal(tradingViewSymbol("BIL", "stock"), "BIL");
  assert.equal(parseCandleSnapshot([{ t: 1, o: 1, h: 2, l: 0.5, c: 1.5 }]).length, 1);
  assert.equal(parseCandleSnapshot({ bad: true }).length, 0);
});

test("target window is 182 calendar days to 22 June 2027", () => {
  assert.equal(targetDaysBetween(PAPER_START, PAPER_TARGET), 182);
});

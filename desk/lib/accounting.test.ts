import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { equityIdentity, reconstructLedger, type LedgerFill } from "./hlLedger.ts";
import { decisionRiskOff, ewmaZ, MODEL_VERSION } from "./macroMath.ts";
import { detectEquityBreaks, reconstructFilledPositions, reconcileAccount } from "./vmasterReconcile.ts";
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
    { date: "2026-12-22", equity: 100000 },
    { date: "2026-12-23", equity: 40000, brokerConfirmedLoss: true },
  ]);
  assert.equal(confirmed.length, 0);
});

test("missing broker data needs reconciliation", () => {
  const result = reconcileAccount({ brokerEquity: null, cash: null, positionsValue: null });
  assert.equal(result.equityUsd, null);
  assert.equal(result.status, "Egyeztetés szükséges");
});

test("target window is 182 calendar days to 22 June 2027", () => {
  assert.equal(targetDaysBetween(PAPER_START, PAPER_TARGET), 182);
});

import assert from "node:assert/strict";
import test from "node:test";
import {
  attackerSummaryHu,
  countdownHu,
  emptyBacktestLedger,
  emptyEventRadar,
  emptyNightWatch,
  exposureLabelHu,
  nightWatchLabelHu,
  nightWatchNeedsAttention,
  normalizeBacktestLedger,
  normalizeDriftCheck,
  normalizeEventRadar,
  normalizeNightWatch,
  overfitGateLabelHu,
  planLabelHu,
  driftStatusLabelHu,
  driftStripText,
  emptyDriftCheck,
} from "./deskModules.ts";
import { readFile } from "node:fs/promises";
import path from "node:path";

test("missing module JSON falls back without inventing metrics", () => {
  assert.equal(normalizeEventRadar(null).available, false);
  assert.equal(emptyEventRadar().nextEvents.length, 0);
  assert.equal(normalizeNightWatch(null).available, false);
  assert.equal(emptyNightWatch().status, null);
  assert.equal(normalizeBacktestLedger(undefined).entries.length, 0);
  assert.equal(emptyBacktestLedger().available, false);
});

test("normalizeEventRadar maps upcoming FOMC/CPI rows", () => {
  const feed = normalizeEventRadar({
    updated_at_utc: "2026-12-30T18:00:00Z",
    exposure: "HIGH",
    plan: "PAUSE_NEW_ENTRIES",
    within_24h: true,
    next_events: [
      {
        id: "NFP-2027-01-08",
        kind: "NFP",
        title: "US NFP munkaerőpiac",
        date: "2027-01-08",
        release_at_utc: "2027-01-08T13:30:00Z",
        unconfirmed: false,
        hours_until: 20,
        within_24h: true,
        within_7d: true,
      },
    ],
  });
  assert.equal(feed.available, true);
  assert.equal(feed.exposure, "HIGH");
  assert.equal(feed.nextEvents[0]?.kind, "NFP");
  assert.equal(exposureLabelHu(feed.exposure), "MAGAS");
  assert.equal(planLabelHu(feed.plan), "ÚJ BELÉPÉS SZÜNET");
});

test("normalizeNightWatch surfaces KILL and Hungarian alerts", () => {
  const feed = normalizeNightWatch(
    {
      status: "CRITICAL",
      kill_switch_active: true,
      alerts: [{ code: "KILL_SWITCH", severity: "CRITICAL", message_hu: "A KILL kapcsoló aktív." }],
    },
    false,
  );
  assert.equal(feed.killSwitchActive, true);
  assert.equal(nightWatchLabelHu(feed.status, feed.killSwitchActive), "KILL AKTÍV");
  assert.equal(feed.alerts[0]?.messageHu, "A KILL kapcsoló aktív.");
});

test("normalizeBacktestLedger keeps PASS/KILL verdicts and empty state", () => {
  const empty = normalizeBacktestLedger({ entries: [] });
  assert.equal(empty.available, true);
  assert.equal(empty.entries.length, 0);
  const feed = normalizeBacktestLedger({
    updated_at_utc: "2026-12-30T18:00:00Z",
    entries: [
      {
        strategy_id: "momentum",
        version: "v1",
        verdict: "KILL",
        failed_gates: ["min_sample_size"],
        metrics: { trades: 12, t_stat: 1.1, sharpe: 0.2 },
        locked_oos: { sharpe: -0.1, total_return_pct: -1.2 },
      },
    ],
  });
  assert.equal(feed.entries[0]?.verdict, "KILL");
  assert.equal(feed.entries[0]?.failedGates[0], "min_sample_size");
  assert.equal(feed.entries[0]?.attacker, null);
  assert.equal(countdownHu(5), "5 óra múlva");
});

test("normalizeBacktestLedger reads Attacker gates and Hungarian labels", () => {
  const feed = normalizeBacktestLedger({
    entries: [
      {
        strategy_id: "robust",
        version: "v2",
        verdict: "KILL",
        failed_gates: ["drop_top_5_trades", "delayed_entry_1bar"],
        metrics: { trades: 40, t_stat: 2.2, sharpe: 0.4 },
        locked_oos: { sharpe: 0.1, total_return_pct: 1.4 },
        attacker: {
          drop_top_5_trades: { passed: false, total_return: -0.02, sharpe: -0.1 },
          delayed_entry_1bar: { passed: false, total_return: -0.01, sharpe: -0.05 },
          shifted_start_date: {
            passed: true,
            windows: [
              { drop_fraction: 0.1, total_return: 0.04, sharpe: 0.2, passed: true },
              { drop_fraction: 0.2, total_return: 0.03, sharpe: 0.18, passed: true },
            ],
          },
        },
      },
    ],
  });
  const entry = feed.entries[0];
  assert.equal(entry?.attacker?.dropTop5Trades?.passed, false);
  assert.equal(entry?.attacker?.shiftedStartDate?.windows.length, 2);
  assert.equal(overfitGateLabelHu("drop_top_5_trades"), "top 5 ügylet nélkül");
  assert.equal(overfitGateLabelHu("delayed_entry_1bar"), "1 gyertyás késleltetés");
  assert.equal(overfitGateLabelHu("shifted_start_date"), "eltolt kezdődátum");
  assert.equal(
    attackerSummaryHu(entry?.attacker ?? null),
    "top 5 ügylet nélkül KILL · 1 gyertyás késleltetés KILL · eltolt kezdődátum PASS",
  );
});

test("normalizeBacktestLedger exposes trial count and adjusted t-stat hurdle", () => {
  const feed = normalizeBacktestLedger({
    updated_at_utc: "2026-12-30T18:00:00Z",
    totalTrials: 7,
    adjustedTStatHurdle: 3.21,
    entries: [],
  });
  assert.equal(feed.totalTrials, 7);
  assert.equal(feed.adjustedTStatHurdle, 3.21);
  assert.equal(overfitGateLabelHu("3x_cost_stress"), "3× költségstressz");
});

test("normalizeDriftCheck maps OK / Kevés minta / WATCH / RETIRE without inventing rows", () => {
  assert.equal(normalizeDriftCheck(null).available, false);
  assert.equal(emptyDriftCheck().strategies.length, 0);
  const feed = normalizeDriftCheck({
    updatedAtUtc: "2027-01-02T12:00:00Z",
    overallStatus: "WATCH",
    strategies: {
      scanner: {
        id: "scanner",
        name: "Volume Spike Scanner papírkönyv",
        status: "OK",
        sampleLabel: null,
        reasonHu: "A stratégia a HyroTrader limiteken belül van.",
        metrics: { drawdownPct: 1.9, closedTrades: 14, profitFactor: 1.2 },
      },
      hyperliquid: {
        id: "hyperliquid",
        name: "Hyperliquid RS Long/Short",
        status: "WATCH",
        reasonHu: "A statikus visszaesés -4.50% elérte a −4% figyelmeztető szintet.",
        metrics: { drawdownPct: -4.5, closedTrades: 0 },
      },
      vmaster: {
        id: "vmaster",
        name: "V-Master Turbo",
        status: "OK",
        sampleLabel: "Kevés minta",
        reasonHu: "Kevés minta: csak 0 lezárt ügylet van (minimum 10).",
        metrics: { closedTrades: 0, drawdownPct: 0.4 },
      },
    },
  });
  assert.equal(feed.available, true);
  assert.equal(feed.overallStatus, "WATCH");
  assert.equal(feed.strategies.length, 3);
  assert.equal(driftStatusLabelHu("OK", "Kevés minta"), "KEVÉS MINTA");
  assert.equal(driftStatusLabelHu("RETIRE", null), "RETIRE");
  assert.match(driftStripText(feed), /WATCH/);
  assert.match(driftStripText(feed), /KEVÉS MINTA/);
});

test("desk overview keeps Strategy Cards above the Hungarian drift strip", async () => {
  const deskApp = await readFile(path.join(import.meta.dirname, "..", "components", "DeskApp.tsx"), "utf8");
  const loadDesk = await readFile(path.join(import.meta.dirname, "loadDesk.ts"), "utf8");
  const strip = await readFile(path.join(import.meta.dirname, "..", "components", "DriftCheckStrip.tsx"), "utf8");
  const cardsAt = deskApp.indexOf("<StrategyCards");
  const driftAt = deskApp.indexOf("<DriftCheckStrip");
  assert.ok(cardsAt >= 0 && driftAt > cardsAt);
  assert.match(loadDesk, /driftCheck/);
  assert.match(loadDesk, /scanner\/drift_check\.json/);
  assert.match(strip, /Stratégia Drift-figyelő/);
  const ledgerPanel = await readFile(path.join(import.meta.dirname, "..", "components", "BacktestLedgerPanel.tsx"), "utf8");
  assert.match(ledgerPanel, /Próbák összesen/);
  assert.match(ledgerPanel, /trialSummary\(ledger\)/);
});

test("nightWatchNeedsAttention expands only for warning, critical, or KILL", () => {
  assert.equal(nightWatchNeedsAttention("OK", false), false);
  assert.equal(nightWatchNeedsAttention(null, false), false);
  assert.equal(nightWatchNeedsAttention("WARNING", false), true);
  assert.equal(nightWatchNeedsAttention("CRITICAL", false), true);
  assert.equal(nightWatchNeedsAttention("OK", true), true);
  assert.equal(nightWatchLabelHu("OK", false), "OK");
});

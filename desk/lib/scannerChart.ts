import type { TradeChartModel } from "./tradeChart";
import type { DeskPayload, ScannerMover, ScannerSpike } from "./types";

function classifyFallback(symbol: string): "crypto" | "stock" {
  return symbol.length <= 5 && /^[A-Z]+$/.test(symbol) && !["BTC", "ETH", "SOL"].includes(symbol) ? "stock" : "crypto";
}

export function scannerAssetClass(assetClass: string | null | undefined, symbol: string): "crypto" | "stock" {
  if (assetClass === "crypto") return "crypto";
  if (assetClass === "stock" || assetClass === "etf") return "stock";
  return classifyFallback(symbol);
}

export function scannerSideFromSignal(
  direction: string | null | undefined,
  barReturnPct: number | null | undefined,
): "LONG" | "SHORT" {
  const raw = String(direction ?? "").toUpperCase();
  if (raw.includes("SHORT") || raw.includes("DOWN") || raw === "SELL") return "SHORT";
  if (raw.includes("LONG") || raw.includes("UP") || raw === "BUY") return "LONG";
  if (barReturnPct !== null && barReturnPct !== undefined && barReturnPct < 0) return "SHORT";
  return "LONG";
}

function pnlPctFromPrices(side: "LONG" | "SHORT", entry: number | null, exit: number | null): number | null {
  if (entry === null || exit === null || entry === 0) return null;
  const raw = ((exit - entry) / entry) * 100;
  return side === "SHORT" ? -raw : raw;
}

function rrLabel(entry: number | null, stop: number | null, target: number | null): string | null {
  if (entry === null || stop === null) return target !== null ? "1:2" : null;
  const risk = Math.abs(entry - stop);
  if (risk <= 0) return target !== null ? "1:2" : null;
  if (target === null) return null;
  return `1:${(Math.abs(target - entry) / risk).toFixed(1).replace(/\.0$/, "")}`;
}

export function findScannerSpike(data: DeskPayload, symbol: string, barTimeUtc: string | null): ScannerSpike | null {
  const spikes = data.scanner.spikes;
  const exact = spikes.find((item) => item.symbol === symbol && (barTimeUtc === null || item.barTimeUtc === barTimeUtc));
  if (exact) return exact;
  const bySymbol = spikes.find((item) => item.symbol === symbol);
  if (bySymbol) return bySymbol;
  const alerts = [...data.scanner.currentSpikes, ...data.scanner.alerts, ...data.scanner.historyAlerts];
  const alert =
    alerts.find((item) => item.symbol === symbol && (barTimeUtc === null || item.barTimeUtc === barTimeUtc)) ??
    alerts.find((item) => item.symbol === symbol);
  if (!alert) return null;
  return {
    symbol: alert.symbol,
    assetClass: alert.assetClass ?? classifyFallback(alert.symbol),
    direction: alert.direction,
    volRatio: alert.volRatio,
    barReturnPct: alert.barReturnPct,
    price: alert.price,
    entry: alert.entry,
    stop: alert.stop,
    target: alert.target,
    barTimeUtc: alert.barTimeUtc,
    alertedAtUtc: alert.alertedAtUtc,
    grade: null,
    dailyTrend: null,
    h4Trend: null,
    inMidRange: null,
    gradeReasons: [],
    regime: null,
  };
}

export function findScannerMover(data: DeskPayload, symbol: string, assetClass: string): ScannerMover | null {
  return (
    data.scanner.topMovers.find((item) => item.symbol === symbol && item.assetClass === assetClass) ??
    data.scanner.top5.find((item) => item.symbol === symbol && item.assetClass === assetClass) ??
    data.scanner.topMovers.find((item) => item.symbol === symbol) ??
    data.scanner.top5.find((item) => item.symbol === symbol) ??
    null
  );
}

function scannerSignalModel(input: {
  strategyName: string;
  symbol: string;
  assetClass: "crypto" | "stock";
  side: "LONG" | "SHORT";
  statusLabel: string;
  entryPx: number | null;
  currentPx: number | null;
  stopPx: number | null;
  targetPx: number | null;
  entryAtUtc: string | null;
  fillNote: string | null;
}): TradeChartModel {
  return {
    strategy: "scanner",
    strategyName: input.strategyName,
    symbol: input.symbol,
    side: input.side,
    assetClass: input.assetClass,
    status: "SIGNAL",
    statusLabel: input.statusLabel,
    entryPx: input.entryPx,
    currentPx: input.currentPx,
    exitPx: null,
    entryAtUtc: input.entryAtUtc,
    exitAtUtc: null,
    qty: 0,
    valueUsd: null,
    pnlUsd: null,
    pnlPct: pnlPctFromPrices(input.side, input.entryPx, input.currentPx),
    pnlR: null,
    stopPx: input.stopPx,
    tp1Px: input.targetPx,
    tp2Px: null,
    stopLabel: input.stopPx !== null ? "Stop" : null,
    tp1Label: input.targetPx !== null ? "Célár 2R" : null,
    tp2Label: null,
    rrLabel: rrLabel(input.entryPx, input.stopPx, input.targetPx),
    outcomeLabel: null,
    entryPending: false,
    fills: [],
    fillNote: input.fillNote,
  };
}

export function buildScannerSpikeChartModel(
  data: DeskPayload,
  symbol: string,
  barTimeUtc: string | null,
): TradeChartModel {
  const spike = findScannerSpike(data, symbol, barTimeUtc);
  return scannerSignalModel({
    strategyName: "Szkenner volumen-kiugrás",
    symbol,
    assetClass: scannerAssetClass(spike?.assetClass, symbol),
    side: scannerSideFromSignal(spike?.direction, spike?.barReturnPct ?? null),
    statusLabel: "JELZÉS",
    entryPx: spike?.entry ?? null,
    currentPx: spike?.price ?? null,
    stopPx: spike?.stop ?? null,
    targetPx: spike?.target ?? null,
    entryAtUtc: spike?.barTimeUtc ?? spike?.alertedAtUtc ?? barTimeUtc,
    fillNote:
      spike?.entry == null && spike?.stop == null && spike?.target == null
        ? "Belépő, stop és célár csak akkor jelenik meg, ha a mentett scan eltárolta."
        : "A kiugrás szintjei a mentett scanből jönnek. Az új jelzés a detektáláskori végrehajtható záróáron lép be.",
  });
}

export function buildScannerMoverChartModel(data: DeskPayload, symbol: string, assetClass: string): TradeChartModel {
  const mover = findScannerMover(data, symbol, assetClass);
  const spike = findScannerSpike(data, symbol, null);
  return scannerSignalModel({
    strategyName: "Szkenner forgalom",
    symbol,
    assetClass: scannerAssetClass(mover?.assetClass ?? assetClass, symbol),
    side: scannerSideFromSignal(spike?.direction, mover?.barReturnPct ?? spike?.barReturnPct ?? null),
    statusLabel: "FORGALOM",
    entryPx: spike?.entry ?? null,
    currentPx: spike?.price ?? null,
    stopPx: spike?.stop ?? null,
    targetPx: spike?.target ?? null,
    entryAtUtc: spike?.barTimeUtc ?? spike?.alertedAtUtc ?? null,
    fillNote: spike
      ? "Ez a legnagyobb forgalmú lista egyik sora. A kiugrás szintjei a mentett scanből látszanak, ha volt riasztás."
      : "A legnagyobb forgalmú lista, nem feltétlenül riasztási jel. Belépő, stop és célár csak kiugrásnál jelenik meg.",
  });
}

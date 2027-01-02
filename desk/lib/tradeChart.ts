import { hlRoundTripAt, reconstructHlRoundTrips } from "./hlRoundTrip";
import { currentEntryFill } from "./positionEntry";
import { directionalMovePct, setupPnlView } from "./pnl";
import { buildScannerMoverChartModel, buildScannerSpikeChartModel } from "./scannerChart";
import { statusLabelHu } from "./tradeSetups";
import type { DeskPayload, Side, TradeSetup } from "./types";

export type ChartSelection =
  | { kind: "hl-position"; symbol: string }
  | { kind: "hl-fill"; symbol: string; timestampUtc: string }
  | { kind: "vmaster-position"; symbol: string }
  | { kind: "vmaster-order"; orderId: string }
  | { kind: "scanner-position"; symbol: string }
  | { kind: "scanner-closed"; symbol: string; closedAtUtc: string | null }
  | { kind: "scanner-spike"; symbol: string; barTimeUtc: string | null }
  | { kind: "scanner-mover"; symbol: string; assetClass: string }
  | { kind: "setup"; id: string };

export type ChartFill = {
  timestampUtc: string | null;
  side: string;
  qty: number;
  price: number | null;
  reason: string;
};

export type TradeChartModel = {
  strategy: "hyperliquid" | "vmaster" | "scanner" | "setup";
  strategyName: string;
  symbol: string;
  side: "LONG" | "SHORT";
  assetClass: "crypto" | "stock";
  status: string;
  statusLabel: string;
  entryPx: number | null;
  currentPx: number | null;
  exitPx: number | null;
  entryAtUtc: string | null;
  exitAtUtc: string | null;
  qty: number;
  valueUsd: number | null;
  pnlUsd: number | null;
  pnlPct: number | null;
  pnlR: number | null;
  stopPx: number | null;
  tp1Px: number | null;
  tp2Px: number | null;
  stopLabel: string | null;
  tp1Label: string | null;
  tp2Label: string | null;
  rrLabel: string | null;
  outcomeLabel: string | null;
  entryPending: boolean;
  fills: ChartFill[];
  fillNote: string | null;
};

function sideFromDesk(side: Side | string | null | undefined): "LONG" | "SHORT" {
  const raw = String(side ?? "").toUpperCase();
  return raw === "SHORT" || raw === "SELL" ? "SHORT" : "LONG";
}

export { hlRoundTripAt, reconstructHlRoundTrips };
export type { HlRoundTrip } from "./hlRoundTrip";

function pnlPctFromPrices(side: "LONG" | "SHORT", entry: number | null, exit: number | null): number | null {
  return directionalMovePct(side, entry, exit);
}

function rrLabel(entry: number | null, stop: number | null, tp1: number | null, tp2: number | null): string | null {
  if (entry === null || stop === null) {
    if (tp1 !== null && tp2 !== null) return "1:2 / 1:3";
    return null;
  }
  const risk = Math.abs(entry - stop);
  if (risk <= 0) return tp1 !== null || tp2 !== null ? "1:2 / 1:3" : null;
  const parts: string[] = [];
  if (tp1 !== null) parts.push(`1:${(Math.abs(tp1 - entry) / risk).toFixed(1).replace(/\.0$/, "")}`);
  if (tp2 !== null) parts.push(`1:${(Math.abs(tp2 - entry) / risk).toFixed(1).replace(/\.0$/, "")}`);
  return parts.length ? parts.join(" / ") : null;
}

function setupExitPx(setup: TradeSetup): number | null {
  if (setup.status === "STOPPED") return setup.stopLoss;
  if (setup.status === "TP1_HIT") return setup.tp1;
  if (setup.status === "TP2_HIT") return setup.tp2;
  if (setup.status === "EXPIRED") return setup.currentPrice;
  return null;
}

export function buildTradeChartModel(data: DeskPayload, selection: ChartSelection): TradeChartModel {
  if (selection.kind === "hl-position" || selection.kind === "hl-fill") {
    const symbol = selection.symbol;
    const pos = data.hyperliquid.positions.find((item) => item.symbol === symbol);
    const trip =
      selection.kind === "hl-fill"
        ? hlRoundTripAt(data.hyperliquid.trades, symbol, selection.timestampUtc)
        : reconstructHlRoundTrips(data.hyperliquid.trades, symbol).find((item) => !item.closed) ??
          hlRoundTripAt(data.hyperliquid.trades, symbol, currentEntryFill(data.hyperliquid.trades, symbol)?.timestampUtc ?? "");
    const closed = Boolean(trip?.closed) && !pos;
    const side = trip?.side ?? (pos ? sideFromDesk(pos.side) : "LONG");
    const entryPx = !closed && pos ? pos.avgEntryPx : (trip?.entryPx ?? null);
    const currentPx = closed ? (trip?.exitPx ?? null) : (pos?.livePx ?? trip?.exitPx ?? null);
    const exitPx = trip?.closed ? trip.exitPx : null;
    const pnlUsd = closed ? (trip?.pnlUsd ?? null) : (pos?.unrealizedPnlUsd ?? trip?.pnlUsd ?? null);
    const pnlPct = closed
      ? pnlPctFromPrices(side, entryPx, exitPx)
      : (pos?.unrealizedPnlPct ?? pnlPctFromPrices(side, entryPx, currentPx));
    return {
      strategy: "hyperliquid",
      strategyName: "Hyperliquid RS",
      symbol,
      side,
      assetClass: "crypto",
      status: closed ? "CLOSED" : "OPEN",
      statusLabel: closed ? "LEZÁRT" : "NYITOTT",
      entryPx,
      currentPx,
      exitPx,
      entryAtUtc: trip?.entryAtUtc ?? currentEntryFill(data.hyperliquid.trades, symbol)?.timestampUtc ?? null,
      exitAtUtc: trip?.closed ? trip.exitAtUtc : null,
      qty: Math.abs(pos?.qty ?? trip?.qty ?? 0),
      valueUsd: pos && !closed ? Math.abs(pos.valueUsd) : null,
      pnlUsd,
      pnlPct,
      pnlR: null,
      stopPx: null,
      tp1Px: null,
      tp2Px: null,
      stopLabel: null,
      tp1Label: null,
      tp2Label: null,
      rrLabel: null,
      outcomeLabel: closed ? (trip && trip.pnlUsd >= 0 ? "nyereség" : "veszteség") : null,
      entryPending: false,
      fills: (trip?.fills ?? data.hyperliquid.trades.filter((trade) => trade.coin === symbol)).map((trade) => ({
        timestampUtc: trade.timestampUtc,
        side: trade.side,
        qty: trade.qty,
        price: trade.fillPx,
        reason: trade.reason,
      })),
      fillNote: closed ? "Lezárt Hyperliquid papírkötés a naplóból." : null,
    };
  }

  if (selection.kind === "vmaster-position" || selection.kind === "vmaster-order") {
    const order =
      selection.kind === "vmaster-order"
        ? data.vmaster.journal.find((item) => item.orderId === selection.orderId)
        : null;
    const symbol = selection.kind === "vmaster-position" ? selection.symbol : (order?.symbol ?? selection.orderId);
    const pos = data.vmaster.positions.find((item) => item.symbol === symbol);
    const fills = data.vmaster.journal
      .filter((item) => item.symbol === symbol)
      .slice()
      .sort((a, b) => a.timestamp.localeCompare(b.timestamp));
    const firstBuy = fills.find((item) => item.side.toLowerCase() === "buy") ?? fills[0] ?? null;
    const lastSell = [...fills].reverse().find((item) => item.side.toLowerCase() === "sell") ?? null;
    const closed = !pos && Boolean(lastSell);
    const side = pos ? sideFromDesk(pos.side) : order?.side.toLowerCase() === "sell" ? "SHORT" : "LONG";
    const entryPx = pos?.avgEntryPx ?? firstBuy?.estPx ?? order?.estPx ?? null;
    const exitPx = closed ? (lastSell?.estPx ?? null) : null;
    const currentPx = pos?.livePx ?? exitPx;
    return {
      strategy: "vmaster",
      strategyName: "V-Master Turbo",
      symbol,
      side,
      assetClass: "stock",
      status: closed ? "CLOSED" : "OPEN",
      statusLabel: closed ? "LEZÁRT" : "NYITOTT",
      entryPx,
      currentPx,
      exitPx,
      entryAtUtc: firstBuy?.timestamp ?? order?.timestamp ?? null,
      exitAtUtc: closed ? (lastSell?.timestamp ?? null) : null,
      qty: pos?.qty ?? order?.qty ?? 0,
      valueUsd: pos?.marketValueUsd ?? order?.notional ?? null,
      pnlUsd: pos?.unrealizedPnlUsd ?? null,
      pnlPct: pos?.unrealizedPnlPct ?? pnlPctFromPrices(side, entryPx, currentPx),
      pnlR: null,
      stopPx: null,
      tp1Px: null,
      tp2Px: null,
      stopLabel: null,
      tp1Label: null,
      tp2Label: null,
      rrLabel: null,
      outcomeLabel: null,
      entryPending: false,
      fills: fills.map((item) => ({
        timestampUtc: item.timestamp,
        side: item.side,
        qty: item.qty,
        price: item.estPx,
        reason: "beküldött megbízás",
      })),
      fillNote:
        "A napló beküldött megbízásokat mutat. A belépési ár az egyeztetett Alpaca pillanatképből származik, nem a napló becsült árából.",
    };
  }

  if (selection.kind === "scanner-position" || selection.kind === "scanner-closed") {
    if (selection.kind === "scanner-closed") {
      const trade = data.scanner.paperClosedTrades.find(
        (item) => item.symbol === selection.symbol && (selection.closedAtUtc === null || item.closedAtUtc === selection.closedAtUtc),
      );
      const side = sideFromDesk(trade?.side);
      return {
        strategy: "scanner",
        strategyName: "Szkenner stratégia #3",
        symbol: selection.symbol,
        side,
        assetClass: trade?.assetClass === "crypto" ? "crypto" : "stock",
        status: "CLOSED",
        statusLabel: "LEZÁRT",
        entryPx: trade?.entryPx ?? null,
        currentPx: trade?.exitPx ?? null,
        exitPx: trade?.exitPx ?? null,
        entryAtUtc: trade?.openedAtUtc ?? null,
        exitAtUtc: trade?.closedAtUtc ?? null,
        qty: trade?.qty ?? 0,
        valueUsd: null,
        pnlUsd: trade?.pnlUsd ?? null,
        pnlPct: trade?.pnlPct ?? pnlPctFromPrices(side, trade?.entryPx ?? null, trade?.exitPx ?? null),
        pnlR: null,
        stopPx: trade?.stopPx ?? null,
        tp1Px: trade?.targetPx ?? null,
        tp2Px: null,
        stopLabel: trade?.stopPx != null ? "Stop" : null,
        tp1Label: trade?.targetPx != null ? "Célár 2R" : null,
        tp2Label: null,
        rrLabel: rrLabel(trade?.entryPx ?? null, trade?.stopPx ?? null, trade?.targetPx ?? null, null),
        outcomeLabel: trade?.reason ?? "zárás",
        entryPending: false,
        fills: data.scanner.paperFills
          .filter((fill) => fill.symbol === selection.symbol)
          .map((fill) => ({
            timestampUtc: fill.timestampUtc,
            side: fill.side,
            qty: fill.qty,
            price: fill.price,
            reason: fill.reason,
          })),
        fillNote: null,
      };
    }
    const pos = data.scanner.paperPositions.find((item) => item.symbol === selection.symbol);
    const fills = data.scanner.paperFills
      .filter((fill) => fill.symbol === selection.symbol)
      .map((fill) => ({
        timestampUtc: fill.timestampUtc,
        side: fill.side,
        qty: fill.qty,
        price: fill.price,
        reason: fill.reason,
      }));
    const side = sideFromDesk(pos?.side);
    return {
      strategy: "scanner",
      strategyName: "Szkenner stratégia #3",
      symbol: selection.symbol,
      side,
      assetClass: pos?.assetClass === "crypto" ? "crypto" : pos?.assetClass === "stock" ? "stock" : classifyFallback(selection.symbol),
      status: pos ? "OPEN" : "CLOSED",
      statusLabel: pos ? "NYITOTT" : "LEZÁRT",
      entryPx: pos?.entryPx ?? null,
      currentPx: pos?.currentPx ?? null,
      exitPx: null,
      entryAtUtc: pos?.openedAtUtc ?? null,
      exitAtUtc: null,
      qty: pos?.qty ?? 0,
      valueUsd: pos?.marketValueUsd ?? null,
      pnlUsd: pos?.unrealizedPnlUsd ?? null,
      pnlPct: pos?.unrealizedPnlPct ?? null,
      pnlR: null,
      stopPx: pos?.stopPx ?? null,
      tp1Px: pos?.targetPx ?? null,
      tp2Px: null,
      stopLabel: pos?.stopPx != null ? "Stop" : null,
      tp1Label: pos?.targetPx != null ? "Célár 2R" : null,
      tp2Label: null,
      rrLabel: rrLabel(pos?.entryPx ?? null, pos?.stopPx ?? null, pos?.targetPx ?? null, null),
      outcomeLabel: null,
      entryPending: false,
      fills,
      fillNote: pos?.currentPx === null ? "Aktuális ár nincs mentve a papírkönyvben, ezért nem jelenik meg." : null,
    };
  }

  if (selection.kind === "scanner-spike") {
    return buildScannerSpikeChartModel(data, selection.symbol, selection.barTimeUtc);
  }

  if (selection.kind === "scanner-mover") {
    return buildScannerMoverChartModel(data, selection.symbol, selection.assetClass);
  }

  const setup = selection.kind === "setup" ? data.tradeSetups.setups.find((item) => item.id === selection.id) : undefined;
  const side = setup?.direction === "SHORT" ? "SHORT" : "LONG";
  const closed = setup ? !["WAITING_ENTRY", "ACTIVE"].includes(setup.status) : false;
  const pending = setup?.status === "WAITING_ENTRY";
  const entryPx = setup?.fillPrice ?? setup?.entry ?? null;
  const exitPx = setup ? setupExitPx(setup) : null;
  const currentPx = setup?.currentPrice ?? (closed ? exitPx : null);
  const setupPnl = setup ? setupPnlView(setup) : null;
  return {
    strategy: "setup",
    strategyName: "Hír + volumen setup",
    symbol: setup?.symbol ?? (selection.kind === "setup" ? selection.id : ""),
    side,
    assetClass: setup?.assetClass === "crypto" ? "crypto" : "stock",
    status: setup?.status ?? "WAITING_ENTRY",
    statusLabel: setup ? statusLabelHu(setup.status) : "SETUP",
    entryPx,
    currentPx,
    exitPx: closed ? exitPx : null,
    entryAtUtc: setup?.filledAtUtc ?? setup?.barTimeUtc ?? setup?.createdAtUtc ?? null,
    exitAtUtc: closed ? (setup?.closedAtUtc ?? setup?.updatedAtUtc ?? null) : null,
    qty: 0,
    valueUsd: null,
    pnlUsd: setupPnl?.usd ?? null,
    pnlPct: setupPnl?.pct ?? (setup ? null : pnlPctFromPrices(side, entryPx, currentPx)),
    pnlR: setupPnl?.r ?? null,
    stopPx: setup?.stopLoss ?? null,
    tp1Px: setup?.tp1 ?? null,
    tp2Px: setup?.tp2 ?? null,
    stopLabel: setup?.stopLoss != null ? "SL" : null,
    tp1Label: setup?.tp1 != null ? "TP1" : null,
    tp2Label: setup?.tp2 != null ? "TP2" : null,
    rrLabel: "1:2 / 1:3",
    outcomeLabel: closed && setup ? statusLabelHu(setup.status) : null,
    entryPending: pending,
    fills: [],
    fillNote: setup?.invalidationNoteHu || null,
  };
}

function classifyFallback(symbol: string): "crypto" | "stock" {
  return symbol.length <= 5 && /^[A-Z]+$/.test(symbol) && !["BTC", "ETH", "SOL"].includes(symbol) ? "stock" : "crypto";
}

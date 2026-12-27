import type { HlTrade } from "./types";

export type CandlePoint = {
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
};

export function currentEntryFill(trades: HlTrade[], coin: string): HlTrade | null {
  const rows = trades
    .filter((trade) => trade.coin === coin)
    .slice()
    .sort((a, b) => a.timestampUtc.localeCompare(b.timestampUtc));
  let qty = 0;
  let entry: HlTrade | null = null;
  for (const trade of rows) {
    const signed = trade.side.toUpperCase() === "SELL" ? -Math.abs(trade.qty) : Math.abs(trade.qty);
    const next = qty + signed;
    if (Math.abs(qty) < 1e-12 && Math.abs(next) > 1e-12) entry = trade;
    if (Math.abs(next) < 1e-12) entry = null;
    qty = next;
  }
  return entry;
}

export function tradingViewSymbol(symbol: string, assetClass?: string | null): string {
  const clean = symbol.replace("/", "").toUpperCase();
  if (assetClass === "stock" || clean === "BIL" || clean === "UUP" || clean === "IEF" || clean === "GLD") {
    return clean;
  }
  return `HYPERLIQUID:${clean}USD`;
}

export function tradingViewUrl(symbol: string, assetClass?: string | null): string {
  return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(tradingViewSymbol(symbol, assetClass))}`;
}

export function parseCandleSnapshot(raw: unknown): CandlePoint[] {
  if (!Array.isArray(raw)) return [];
  const candles: CandlePoint[] = [];
  for (const row of raw) {
    if (!row || typeof row !== "object") continue;
    const item = row as Record<string, unknown>;
    const t = Number(item.t);
    const o = Number(item.o);
    const h = Number(item.h);
    const l = Number(item.l);
    const c = Number(item.c);
    if (![t, o, h, l, c].every((value) => Number.isFinite(value))) continue;
    candles.push({ t, o, h, l, c });
  }
  return candles.sort((a, b) => a.t - b.t);
}

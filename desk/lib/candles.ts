export type CandlePoint = {
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
};

export type CandleInterval = "15m" | "1h" | "4h" | "1d";
export type CandleMarket = "crypto" | "stock";

export const CANDLE_INTERVALS: CandleInterval[] = ["15m", "1h", "4h", "1d"];

export const INTERVAL_LABEL_HU: Record<CandleInterval, string> = {
  "15m": "15p",
  "1h": "1ó",
  "4h": "4ó",
  "1d": "1N",
};

const INTERVAL_MS: Record<CandleInterval, number> = {
  "15m": 15 * 60_000,
  "1h": 60 * 60_000,
  "4h": 4 * 60 * 60_000,
  "1d": 24 * 60 * 60_000,
};

const MAX_RANGE_MS: Record<CandleInterval, number> = {
  "15m": 10 * 24 * 60 * 60_000,
  "1h": 60 * 24 * 60 * 60_000,
  "4h": 180 * 24 * 60 * 60_000,
  "1d": 730 * 24 * 60 * 60_000,
};

const DEFAULT_LOOKBACK_MS: Record<CandleInterval, number> = {
  "15m": 3 * 24 * 60 * 60_000,
  "1h": 10 * 24 * 60 * 60_000,
  "4h": 30 * 24 * 60 * 60_000,
  "1d": 180 * 24 * 60 * 60_000,
};

const SYMBOL_RE = /^[A-Z0-9][A-Z0-9.-]{0,15}$/;

const STOCK_HINTS = new Set([
  "BIL",
  "UUP",
  "IEF",
  "GLD",
  "SLV",
  "USO",
  "UNG",
  "SMH",
  "TSLA",
  "ASML",
  "MU",
  "INTC",
  "SPY",
  "QQQ",
  "QLD",
  "SSO",
  "UGL",
  "EFA",
  "EEM",
  "AGG",
  "TLT",
]);

export type ChartMarkerSpec = {
  time: number;
  position: "aboveBar" | "belowBar";
  shape: "arrowUp" | "arrowDown" | "circle";
  color: string;
  text: string;
};

export type PriceLevelSpec = {
  price: number;
  title: string;
  color: string;
  dashed: boolean;
};

export function isCandleInterval(value: string | null | undefined): value is CandleInterval {
  return value === "15m" || value === "1h" || value === "4h" || value === "1d";
}

export type CandleQuery = {
  symbol: string;
  interval: CandleInterval;
  market: CandleMarket;
  start: number;
  end: number;
};

export function parseCandleQuery(url: URL, nowMs = Date.now()): CandleQuery | { error: string } {
  const symbol = normalizeSymbol(url.searchParams.get("symbol") ?? url.searchParams.get("coin") ?? "");
  const intervalRaw = url.searchParams.get("interval") ?? "1h";
  if (!isValidCandleSymbol(symbol) || !isCandleInterval(intervalRaw)) {
    return { error: "Érvénytelen gyertya-kérés." };
  }
  const marketParam = (url.searchParams.get("market") ?? url.searchParams.get("assetClass") ?? "").trim();
  const market = classifyMarket(symbol, marketParam || null);
  const endParam = url.searchParams.get("end");
  const startParam = url.searchParams.get("start");
  const end = endParam === null ? nowMs : Number(endParam);
  const requestedStart = startParam === null ? Number.NaN : Number(startParam);
  const window = candleWindow(intervalRaw, null, null, Number.isFinite(end) ? end : nowMs);
  const endTime = Number.isFinite(end) ? end : nowMs;
  const startTime = Number.isFinite(requestedStart) ? requestedStart : window.start;
  if (endTime <= startTime || endTime - startTime > maxRangeMs(intervalRaw)) {
    return { error: "A gyertyaablak érvénytelen." };
  }
  return { symbol, interval: intervalRaw, market, start: startTime, end: endTime };
}

export function normalizeSymbol(symbol: string): string {
  return symbol.replace("/", "").replace("-USD", "").trim().toUpperCase();
}

export function isValidCandleSymbol(symbol: string): boolean {
  return SYMBOL_RE.test(normalizeSymbol(symbol));
}

export function classifyMarket(symbol: string, assetClass?: string | null): CandleMarket {
  const clean = normalizeSymbol(symbol);
  const kind = (assetClass ?? "").trim().toLowerCase();
  if (kind === "crypto" || kind === "perp" || kind === "hyperliquid") return "crypto";
  if (kind === "stock" || kind === "etf" || kind === "equity") return "stock";
  if (STOCK_HINTS.has(clean)) return "stock";
  if (clean.includes(".")) return "stock";
  return "crypto";
}

export function tradingViewSymbol(symbol: string, assetClass?: string | null): string {
  const clean = normalizeSymbol(symbol);
  if (classifyMarket(clean, assetClass) === "stock") return clean;
  return `HYPERLIQUID:${clean}USD`;
}

export function tradingViewUrl(symbol: string, assetClass?: string | null): string {
  return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(tradingViewSymbol(symbol, assetClass))}`;
}

export function yahooTicker(symbol: string): string {
  return normalizeSymbol(symbol).replace(".", "-");
}

export function stooqTicker(symbol: string): string {
  return `${normalizeSymbol(symbol).toLowerCase()}.us`;
}

export function binanceSymbol(symbol: string): string {
  const clean = normalizeSymbol(symbol);
  if (clean.endsWith("USDT")) return clean;
  if (clean.endsWith("USD")) return `${clean.slice(0, -3)}USDT`;
  return `${clean}USDT`;
}

export function intervalMs(interval: CandleInterval): number {
  return INTERVAL_MS[interval];
}

export function maxRangeMs(interval: CandleInterval): number {
  return MAX_RANGE_MS[interval];
}

export function supportedIntervals(market: CandleMarket): CandleInterval[] {
  return market === "stock" ? ["15m", "1h", "4h", "1d"] : ["15m", "1h", "4h", "1d"];
}

export function parseIsoMs(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : null;
}

export function defaultInterval(
  entryAtUtc: string | null | undefined,
  exitAtUtc: string | null | undefined,
  nowMs = Date.now(),
  market: CandleMarket = "crypto",
): CandleInterval {
  const entry = parseIsoMs(entryAtUtc);
  const exit = parseIsoMs(exitAtUtc) ?? nowMs;
  if (entry === null) return market === "stock" ? "1d" : "1h";
  const span = Math.max(exit - entry, 0);
  if (market === "stock") {
    if (span <= 8 * 60 * 60_000) return "15m";
    return "1d";
  }
  if (span <= 18 * 60 * 60_000) return "15m";
  if (span <= 6 * 24 * 60 * 60_000) return "1h";
  if (span <= 28 * 24 * 60 * 60_000) return "4h";
  return "1d";
}

export function candleWindow(
  interval: CandleInterval,
  entryAtUtc: string | null | undefined,
  exitAtUtc: string | null | undefined,
  nowMs = Date.now(),
): { start: number; end: number } {
  const pad = intervalMs(interval) * (interval === "1d" ? 20 : 16);
  const entry = parseIsoMs(entryAtUtc);
  const exit = parseIsoMs(exitAtUtc);
  const end = Math.min(nowMs, Math.max(exit ?? nowMs, entry ?? nowMs) + pad);
  let start = entry !== null ? entry - pad : end - DEFAULT_LOOKBACK_MS[interval];
  if (exit !== null) start = Math.min(start, exit - pad);
  const max = maxRangeMs(interval);
  if (end - start > max) start = end - max;
  if (end <= start) start = end - DEFAULT_LOOKBACK_MS[interval];
  return { start: Math.max(0, start), end };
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
  return dedupeCandles(candles);
}

export function parseYahooChart(raw: unknown): CandlePoint[] {
  if (!raw || typeof raw !== "object") return [];
  const chart = (raw as { chart?: { result?: unknown } }).chart;
  const result = Array.isArray(chart?.result) ? chart.result[0] : null;
  if (!result || typeof result !== "object") return [];
  const payload = result as {
    timestamp?: unknown;
    indicators?: { quote?: Array<{ open?: unknown; high?: unknown; low?: unknown; close?: unknown }> };
  };
  const timestamps = Array.isArray(payload.timestamp) ? payload.timestamp : [];
  const quote = payload.indicators?.quote?.[0];
  if (!quote) return [];
  const opens = Array.isArray(quote.open) ? quote.open : [];
  const highs = Array.isArray(quote.high) ? quote.high : [];
  const lows = Array.isArray(quote.low) ? quote.low : [];
  const closes = Array.isArray(quote.close) ? quote.close : [];
  const candles: CandlePoint[] = [];
  for (let i = 0; i < timestamps.length; i += 1) {
    const tSec = Number(timestamps[i]);
    const o = Number(opens[i]);
    const h = Number(highs[i]);
    const l = Number(lows[i]);
    const c = Number(closes[i]);
    if (![tSec, o, h, l, c].every((value) => Number.isFinite(value))) continue;
    candles.push({ t: tSec * 1000, o, h, l, c });
  }
  return dedupeCandles(candles);
}

export function parseBinanceKlines(raw: unknown): CandlePoint[] {
  if (!Array.isArray(raw)) return [];
  const candles: CandlePoint[] = [];
  for (const row of raw) {
    if (!Array.isArray(row) || row.length < 5) continue;
    const t = Number(row[0]);
    const o = Number(row[1]);
    const h = Number(row[2]);
    const l = Number(row[3]);
    const c = Number(row[4]);
    if (![t, o, h, l, c].every((value) => Number.isFinite(value))) continue;
    candles.push({ t, o, h, l, c });
  }
  return dedupeCandles(candles);
}

export function parseStooqCsv(text: string): CandlePoint[] {
  const lines = text.trim().split(/\r?\n/);
  if (lines.length < 2) return [];
  const candles: CandlePoint[] = [];
  for (const line of lines.slice(1)) {
    const cols = line.split(",");
    if (cols.length < 5) continue;
    const day = cols[0]?.trim();
    const o = Number(cols[1]);
    const h = Number(cols[2]);
    const l = Number(cols[3]);
    const c = Number(cols[4]);
    const t = Date.parse(`${day}T00:00:00Z`);
    if (!day || ![t, o, h, l, c].every((value) => Number.isFinite(value))) continue;
    candles.push({ t, o, h, l, c });
  }
  return dedupeCandles(candles);
}

export function resampleCandles(candles: CandlePoint[], interval: CandleInterval): CandlePoint[] {
  const bucket = intervalMs(interval);
  const groups = new Map<number, CandlePoint[]>();
  for (const candle of candles) {
    const key = Math.floor(candle.t / bucket) * bucket;
    const list = groups.get(key);
    if (list) list.push(candle);
    else groups.set(key, [candle]);
  }
  return [...groups.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([t, rows]) => ({
      t,
      o: rows[0].o,
      h: Math.max(...rows.map((row) => row.h)),
      l: Math.min(...rows.map((row) => row.l)),
      c: rows[rows.length - 1].c,
    }));
}

export function filterCandleRange(candles: CandlePoint[], start: number, end: number): CandlePoint[] {
  return candles.filter((candle) => candle.t >= start - intervalMs("1d") && candle.t <= end + intervalMs("1d"));
}

export function nearestCandleTime(candles: CandlePoint[], tsMs: number | null): number | null {
  if (candles.length === 0 || tsMs === null || !Number.isFinite(tsMs)) return null;
  let chosen = candles[0];
  for (const candle of candles) {
    if (candle.t <= tsMs) chosen = candle;
    else break;
  }
  if (tsMs < candles[0].t) chosen = candles[0];
  return chosen.t;
}

export function toChartTime(tsMs: number): number {
  return Math.floor(tsMs / 1000);
}

export function formatMarkerPrice(price: number): string {
  const abs = Math.abs(price);
  const digits = abs >= 1000 ? 2 : abs >= 1 ? 4 : 6;
  return `${price.toFixed(digits).replace(".", ",")} USD`;
}

export function candlePriceFormat(prices: Array<number | null | undefined>): { type: "price"; precision: number; minMove: number } {
  const finite = prices.filter((value): value is number => value !== null && value !== undefined && Number.isFinite(value) && value !== 0);
  const minAbs = finite.length > 0 ? Math.min(...finite.map((value) => Math.abs(value))) : 1;
  if (minAbs < 0.0001) return { type: "price", precision: 8, minMove: 0.00000001 };
  if (minAbs < 0.01) return { type: "price", precision: 6, minMove: 0.000001 };
  if (minAbs < 1) return { type: "price", precision: 4, minMove: 0.0001 };
  if (minAbs < 1000) return { type: "price", precision: 2, minMove: 0.01 };
  return { type: "price", precision: 2, minMove: 0.01 };
}

export function buildTradeMarkers(input: {
  candles: CandlePoint[];
  side: "LONG" | "SHORT";
  entryPx: number | null;
  entryAtUtc: string | null;
  exitPx: number | null;
  exitAtUtc: string | null;
  exitLabel?: string | null;
  entryPending?: boolean;
}): ChartMarkerSpec[] {
  const markers: ChartMarkerSpec[] = [];
  const long = input.side === "LONG";
  if (input.entryPx !== null && Number.isFinite(input.entryPx)) {
    const t = nearestCandleTime(input.candles, parseIsoMs(input.entryAtUtc) ?? input.candles[0]?.t ?? null);
    if (t !== null) {
      markers.push({
        time: toChartTime(t),
        position: long ? "belowBar" : "aboveBar",
        shape: long ? "arrowUp" : "arrowDown",
        color: long ? "#22c55e" : "#ef4444",
        text: `${input.entryPending ? "Tervezett belépő" : "Belépő"} @ ${formatMarkerPrice(input.entryPx)}`,
      });
    }
  }
  if (input.exitPx !== null && Number.isFinite(input.exitPx) && input.exitAtUtc) {
    const t = nearestCandleTime(input.candles, parseIsoMs(input.exitAtUtc));
    if (t !== null) {
      const outcome = input.exitLabel ? ` · ${input.exitLabel}` : "";
      markers.push({
        time: toChartTime(t),
        position: long ? "aboveBar" : "belowBar",
        shape: long ? "arrowDown" : "arrowUp",
        color: "#fafafa",
        text: `Kilépő @ ${formatMarkerPrice(input.exitPx)}${outcome}`,
      });
    }
  }
  return markers.sort((a, b) => a.time - b.time);
}

export function buildPriceLevels(input: {
  entryPx: number | null;
  exitPx: number | null;
  stopPx: number | null;
  tp1Px: number | null;
  tp2Px: number | null;
  stopTitle?: string | null;
  tp1Title?: string | null;
  tp2Title?: string | null;
}): PriceLevelSpec[] {
  const levels: PriceLevelSpec[] = [];
  if (input.entryPx !== null && Number.isFinite(input.entryPx)) {
    levels.push({ price: input.entryPx, title: "Belépő", color: "#fafafa", dashed: false });
  }
  if (input.exitPx !== null && Number.isFinite(input.exitPx)) {
    levels.push({ price: input.exitPx, title: "Kilépő", color: "#a1a1aa", dashed: false });
  }
  if (input.stopPx !== null && Number.isFinite(input.stopPx)) {
    levels.push({ price: input.stopPx, title: input.stopTitle || "SL", color: "#ef4444", dashed: true });
  }
  if (input.tp1Px !== null && Number.isFinite(input.tp1Px)) {
    levels.push({ price: input.tp1Px, title: input.tp1Title || "TP1", color: "#22c55e", dashed: true });
  }
  if (input.tp2Px !== null && Number.isFinite(input.tp2Px)) {
    levels.push({ price: input.tp2Px, title: input.tp2Title || "TP2", color: "#4ade80", dashed: true });
  }
  return levels;
}

function isValidCandle(candle: CandlePoint): boolean {
  const { o, h, l, c } = candle;
  if (![o, h, l, c].every((value) => Number.isFinite(value) && value > 0)) return false;
  if (h < l) return false;
  if (h + 1e-12 < Math.max(o, c)) return false;
  if (l - 1e-12 > Math.min(o, c)) return false;
  return true;
}

function dedupeCandles(candles: CandlePoint[]): CandlePoint[] {
  const byTime = new Map<number, CandlePoint>();
  for (const candle of candles) {
    if (!isValidCandle(candle)) continue;
    byTime.set(candle.t, candle);
  }
  return [...byTime.values()].sort((a, b) => a.t - b.t);
}

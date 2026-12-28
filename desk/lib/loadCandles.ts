import {
  binanceSymbol,
  filterCandleRange,
  parseBinanceKlines,
  parseCandleQuery,
  parseCandleSnapshot,
  parseStooqCsv,
  parseYahooChart,
  resampleCandles,
  stooqTicker,
  yahooTicker,
  type CandleInterval,
  type CandleMarket,
  type CandlePoint,
  type CandleQuery,
} from "./candles";

export { parseCandleQuery, type CandleQuery };

const FETCH_TIMEOUT_MS = 12_000;
const CACHE_TTL_MS = 45_000;
const YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart";
const STOOQ_CSV = "https://stooq.com/q/d/l/";
const HL_INFO = "https://api.hyperliquid.xyz/info";
const BINANCE_KLINES = "https://api.binance.com/api/v3/klines";

type CacheEntry = { at: number; candles: CandlePoint[]; source: string };
const cache = new Map<string, CacheEntry>();

export type CandlePayload = {
  ok: boolean;
  symbol: string;
  interval: CandleInterval;
  market: CandleMarket;
  source: string | null;
  candles: CandlePoint[];
  error?: string;
};

export async function loadCandles(query: CandleQuery): Promise<CandlePayload> {
  const key = `${query.market}:${query.symbol}:${query.interval}:${Math.floor(query.start / 60_000)}:${Math.floor(query.end / 60_000)}`;
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < CACHE_TTL_MS) {
    return {
      ok: hit.candles.length > 0,
      symbol: query.symbol,
      interval: query.interval,
      market: query.market,
      source: hit.source,
      candles: hit.candles,
    };
  }

  try {
    const loaded =
      query.market === "crypto" ? await loadCryptoCandles(query) : await loadStockCandles(query);
    if (loaded.candles.length > 0) {
      cache.set(key, { at: Date.now(), candles: loaded.candles, source: loaded.source });
    }
    return {
      ok: loaded.candles.length > 0,
      symbol: query.symbol,
      interval: query.interval,
      market: query.market,
      source: loaded.source,
      candles: loaded.candles,
      error: loaded.candles.length > 0 ? undefined : "A gyertyák most nem érhetők el.",
    };
  } catch (error) {
    console.error("candle load failed", error instanceof Error ? error.message : "unknown");
    return {
      ok: false,
      symbol: query.symbol,
      interval: query.interval,
      market: query.market,
      source: null,
      candles: [],
      error: "A gyertyák most nem érhetők el.",
    };
  }
}

async function loadCryptoCandles(query: CandleQuery): Promise<{ candles: CandlePoint[]; source: string }> {
  try {
    const candles = await fetchHyperliquid(query);
    if (candles.length > 0) return { candles, source: "hyperliquid" };
  } catch (error) {
    console.error("hyperliquid candles failed", error instanceof Error ? error.message : "unknown");
  }
  try {
    const candles = await fetchBinance(query);
    if (candles.length > 0) return { candles, source: "binance" };
  } catch (error) {
    console.error("binance candles failed", error instanceof Error ? error.message : "unknown");
  }
  return { candles: [], source: "none" };
}

async function loadStockCandles(query: CandleQuery): Promise<{ candles: CandlePoint[]; source: string }> {
  try {
    const candles = await fetchYahoo(query);
    if (candles.length > 0) return { candles, source: "yahoo" };
  } catch (error) {
    console.error("yahoo candles failed", error instanceof Error ? error.message : "unknown");
  }
  if (query.interval === "1d") {
    try {
      const candles = await fetchStooq(query);
      if (candles.length > 0) return { candles, source: "stooq" };
    } catch (error) {
      console.error("stooq candles failed", error instanceof Error ? error.message : "unknown");
    }
  }
  return { candles: [], source: "none" };
}

async function fetchHyperliquid(query: CandleQuery): Promise<CandlePoint[]> {
  const response = await fetch(HL_INFO, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({
      type: "candleSnapshot",
      req: { coin: query.symbol, interval: query.interval, startTime: query.start, endTime: query.end },
    }),
    cache: "no-store",
    signal: timeoutSignal(),
  });
  if (!response.ok) throw new Error(`hyperliquid candles ${response.status}`);
  return parseCandleSnapshot(await response.json());
}

async function fetchBinance(query: CandleQuery): Promise<CandlePoint[]> {
  const url = new URL(BINANCE_KLINES);
  url.searchParams.set("symbol", binanceSymbol(query.symbol));
  url.searchParams.set("interval", query.interval);
  url.searchParams.set("startTime", String(Math.floor(query.start)));
  url.searchParams.set("endTime", String(Math.floor(query.end)));
  url.searchParams.set("limit", "1000");
  const response = await fetch(url, {
    cache: "no-store",
    headers: { Accept: "application/json" },
    signal: timeoutSignal(),
  });
  if (!response.ok) throw new Error(`binance candles ${response.status}`);
  return parseBinanceKlines(await response.json());
}

async function fetchYahoo(query: CandleQuery): Promise<CandlePoint[]> {
  const yahooInterval = query.interval === "4h" ? "1h" : query.interval === "1h" ? "60m" : query.interval;
  const url = new URL(`${YAHOO_CHART}/${encodeURIComponent(yahooTicker(query.symbol))}`);
  url.searchParams.set("interval", yahooInterval);
  url.searchParams.set("period1", String(Math.floor(query.start / 1000)));
  url.searchParams.set("period2", String(Math.floor(query.end / 1000)));
  url.searchParams.set("includePrePost", "false");
  url.searchParams.set("events", "div,split");
  const response = await fetch(url, {
    cache: "no-store",
    headers: {
      Accept: "application/json",
      "User-Agent": "Mozilla/5.0 (compatible; MioTradingDesk/1.0)",
    },
    signal: timeoutSignal(),
  });
  if (!response.ok) throw new Error(`yahoo candles ${response.status}`);
  const parsed = parseYahooChart(await response.json());
  const ranged = filterCandleRange(parsed, query.start, query.end);
  return query.interval === "4h" ? resampleCandles(ranged, "4h") : ranged;
}

async function fetchStooq(query: CandleQuery): Promise<CandlePoint[]> {
  const url = `${STOOQ_CSV}?s=${encodeURIComponent(stooqTicker(query.symbol))}&i=d`;
  const response = await fetch(url, {
    cache: "no-store",
    headers: {
      Accept: "text/csv, */*",
      "User-Agent": "Mozilla/5.0 (compatible; MioTradingDesk/1.0)",
    },
    signal: timeoutSignal(),
  });
  if (!response.ok) throw new Error(`stooq candles ${response.status}`);
  return filterCandleRange(parseStooqCsv(await response.text()), query.start, query.end);
}

function timeoutSignal(): AbortSignal {
  const controller = new AbortController();
  setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  return controller.signal;
}

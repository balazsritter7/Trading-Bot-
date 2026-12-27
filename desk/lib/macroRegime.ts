const YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart";
const STOOQ_CSV = "https://stooq.com/q/d/l/";
const FETCH_TIMEOUT_MS = 12_000;
const CACHE_TTL_MS = 15 * 60_000;
const SMOOTH_SPAN = 10;
const Z_SPAN = 126;
const Z_MIN_PERIODS = 60;
const SOFTMAX_TEMPERATURE = 1.15;
const Z_CLIP = 4;
const MOMENTUM_DAYS = 63;
const HISTORY_DAYS = 365 * 5 + 20;

export const REGIME_KEYS = [
  "risk_on_inflation",
  "risk_on_disinflation",
  "risk_off_inflation",
  "risk_off_disinflation",
] as const;

export type RegimeKey = (typeof REGIME_KEYS)[number];

export const REGIME_META: Record<
  RegimeKey,
  { label: string; labelHu: string; color: string; growth: number; inflation: number }
> = {
  risk_on_inflation: {
    label: "Risk-On Inflation",
    labelHu: "Kockázatvállaló infláció",
    color: "#22c55e",
    growth: 1,
    inflation: 1,
  },
  risk_on_disinflation: {
    label: "Risk-On Disinflation",
    labelHu: "Kockázatvállaló dezinfláció",
    color: "#60a5fa",
    growth: 1,
    inflation: -1,
  },
  risk_off_inflation: {
    label: "Risk-Off Inflation",
    labelHu: "Kockázatkerülő infláció",
    color: "#ef4444",
    growth: -1,
    inflation: 1,
  },
  risk_off_disinflation: {
    label: "Risk-Off Disinflation",
    labelHu: "Kockázatkerülő dezinfláció",
    color: "#8b5cf6",
    growth: -1,
    inflation: -1,
  },
};

const YAHOO_TICKERS = [
  "SPY",
  "TLT",
  "HYG",
  "IEF",
  "CPER",
  "GLD",
  "^VIX",
  "TIP",
  "DBC",
  "^TNX",
  "XLI",
  "XLU",
  "GSG",
  "USO",
] as const;

const STOOQ_SYMBOLS: Record<string, string> = {
  SPY: "spy.us",
  TLT: "tlt.us",
  HYG: "hyg.us",
  IEF: "ief.us",
  CPER: "cper.us",
  GLD: "gld.us",
  "^VIX": "^vix",
  TIP: "tip.us",
  DBC: "dbc.us",
  "^TNX": "^tnx",
  XLI: "xli.us",
  XLU: "xlu.us",
  GSG: "gsg.us",
  USO: "uso.us",
};

export type MacroHistoryPoint = {
  date: string;
  growthZ: number;
  inflationZ: number;
  riskOnInflation: number;
  riskOnDisinflation: number;
  riskOffInflation: number;
  riskOffDisinflation: number;
};

export type MacroProxy = {
  name: string;
  axis: "growth" | "inflation";
  last: number | null;
  z: number | null;
  note: string;
};

export type MacroPayload = {
  ok: boolean;
  fetchedAtUtc: string;
  cacheTtlSec: number;
  asOf: string | null;
  growthZ: number;
  inflationZ: number;
  dominant: RegimeKey;
  dominantLabel: string;
  dominantLabelHu: string;
  probabilities: Record<RegimeKey, number>;
  riskOffProbability: number;
  riskOnProbability: number;
  inflationProbability: number;
  history: MacroHistoryPoint[];
  proxies: MacroProxy[];
  warnings: string[];
  error?: string;
  guidance: {
    title: string;
    body: string;
    vmaster: string;
    hyperliquid: string;
  };
};

type CacheEntry = { at: number; payload: MacroPayload };
let cache: CacheEntry | null = null;
let inflight: Promise<MacroPayload> | null = null;

type SeriesMap = Record<string, Map<string, number>>;

async function fetchText(url: string): Promise<string> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const response = await fetch(url, {
      signal: controller.signal,
      cache: "no-store",
      headers: {
        Accept: "application/json, text/csv, */*",
        "User-Agent": "Mozilla/5.0 (compatible; MioMacroRegime/1.0)",
      },
    });
    if (!response.ok) {
      throw new Error(`${response.status} ${url}`);
    }
    return await response.text();
  } finally {
    clearTimeout(timer);
  }
}

function utcDay(tsSeconds: number): string {
  return new Date(tsSeconds * 1000).toISOString().slice(0, 10);
}

async function seriesFromYahoo(ticker: string): Promise<Map<string, number> | null> {
  const url = `${YAHOO_CHART}/${encodeURIComponent(ticker)}?interval=1d&range=5y&events=div%2Csplit`;
  const payload = JSON.parse(await fetchText(url)) as {
    chart?: {
      result?: Array<{
        timestamp?: number[];
        indicators?: {
          adjclose?: Array<{ adjclose?: Array<number | null> }>;
          quote?: Array<{ close?: Array<number | null> }>;
        };
      }>;
    };
  };
  const result = payload.chart?.result?.[0];
  const timestamps = result?.timestamp ?? [];
  const closes = result?.indicators?.adjclose?.[0]?.adjclose ?? result?.indicators?.quote?.[0]?.close ?? [];
  const series = new Map<string, number>();
  for (let i = 0; i < timestamps.length; i += 1) {
    const close = closes[i];
    if (close === null || close === undefined || !Number.isFinite(close) || close <= 0) continue;
    series.set(utcDay(timestamps[i]), close);
  }
  return series.size >= 80 ? series : null;
}

async function seriesFromStooq(ticker: string): Promise<Map<string, number> | null> {
  const symbol = STOOQ_SYMBOLS[ticker];
  if (!symbol) return null;
  const text = (await fetchText(`${STOOQ_CSV}?s=${encodeURIComponent(symbol)}&i=d`)).trim();
  if (!text || text.toLowerCase().startsWith("<html") || !text.split("\n")[0]?.includes("Date")) {
    return null;
  }
  const lines = text.split(/\r?\n/).slice(1);
  const cutoff = Date.now() - HISTORY_DAYS * 86_400_000;
  const series = new Map<string, number>();
  for (const line of lines) {
    const [date, , , , closeRaw] = line.split(",");
    const close = Number(closeRaw);
    if (!date || !Number.isFinite(close) || close <= 0) continue;
    if (Date.parse(`${date}T00:00:00Z`) < cutoff) continue;
    series.set(date, close);
  }
  return series.size >= 80 ? series : null;
}

async function fetchCloseHistory(): Promise<{ closes: SeriesMap; warnings: string[] }> {
  const warnings: string[] = [];
  const closes: SeriesMap = {};
  await Promise.all(
    YAHOO_TICKERS.map(async (ticker) => {
      let series: Map<string, number> | null = null;
      try {
        series = await seriesFromYahoo(ticker);
      } catch (error) {
        warnings.push(`Yahoo ${ticker}: ${error instanceof Error ? error.message : "hiba"}`);
      }
      if (!series) {
        try {
          series = await seriesFromStooq(ticker);
          if (series) warnings.push(`${ticker}: Yahoo hiányzott, Stooq tartalékot használtam`);
        } catch (error) {
          warnings.push(`Stooq ${ticker}: ${error instanceof Error ? error.message : "hiba"}`);
        }
      }
      if (!series) {
        warnings.push(`${ticker}: nincs használható napi árfolyam`);
        return;
      }
      closes[ticker] = series;
    }),
  );
  return { closes, warnings };
}

function unionDates(closes: SeriesMap): string[] {
  const dates = new Set<string>();
  for (const series of Object.values(closes)) {
    for (const date of series.keys()) dates.add(date);
  }
  return [...dates].sort();
}

function aligned(series: Map<string, number> | undefined, dates: string[]): number[] {
  const out = new Array<number>(dates.length).fill(Number.NaN);
  if (!series) return out;
  let last = Number.NaN;
  for (let i = 0; i < dates.length; i += 1) {
    const value = series.get(dates[i]);
    if (value !== undefined) last = value;
    out[i] = last;
  }
  return out;
}

function ewma(values: number[], span: number, minPeriods: number): number[] {
  const alpha = 2 / (span + 1);
  const out = new Array<number>(values.length).fill(Number.NaN);
  let prev = Number.NaN;
  let seen = 0;
  for (let i = 0; i < values.length; i += 1) {
    const x = values[i];
    if (!Number.isFinite(x)) {
      out[i] = prev;
      continue;
    }
    seen += 1;
    prev = Number.isFinite(prev) ? alpha * x + (1 - alpha) * prev : x;
    out[i] = seen >= minPeriods ? prev : Number.NaN;
  }
  return out;
}

function ewmaStd(values: number[], span: number, minPeriods: number): number[] {
  const alpha = 2 / (span + 1);
  const out = new Array<number>(values.length).fill(Number.NaN);
  let mean = Number.NaN;
  let variance = 0;
  let seen = 0;
  for (let i = 0; i < values.length; i += 1) {
    const x = values[i];
    if (!Number.isFinite(x)) {
      out[i] = seen >= minPeriods && Number.isFinite(mean) ? Math.sqrt(Math.max(variance, 0)) : Number.NaN;
      continue;
    }
    seen += 1;
    if (!Number.isFinite(mean)) {
      mean = x;
      variance = 0;
    } else {
      const delta = x - mean;
      mean += alpha * delta;
      variance = (1 - alpha) * (variance + alpha * delta * delta);
    }
    out[i] = seen >= minPeriods ? Math.sqrt(Math.max(variance, 0)) : Number.NaN;
  }
  return out;
}

function ewmaZ(values: number[]): number[] {
  const smooth = ewma(values, SMOOTH_SPAN, 5);
  const mu = ewma(smooth, Z_SPAN, Z_MIN_PERIODS);
  const sd = ewmaStd(smooth, Z_SPAN, Z_MIN_PERIODS);
  return smooth.map((value, index) => {
    if (!Number.isFinite(value) || !Number.isFinite(mu[index]) || !Number.isFinite(sd[index]) || sd[index] <= 1e-12) {
      return Number.NaN;
    }
    const z = (value - mu[index]) / sd[index];
    return Math.max(-Z_CLIP, Math.min(Z_CLIP, z));
  });
}

function logRatio(numer: number[], denom: number[]): number[] {
  return numer.map((value, index) => {
    const d = denom[index];
    if (!Number.isFinite(value) || !Number.isFinite(d) || value <= 0 || d <= 0) return Number.NaN;
    return Math.log(value / d);
  });
}

function pctChange(values: number[], lag: number): number[] {
  return values.map((value, index) => {
    const prev = values[index - lag];
    if (index < lag || !Number.isFinite(value) || !Number.isFinite(prev) || prev === 0) return Number.NaN;
    return value / prev - 1;
  });
}

function diffLag(values: number[], lag: number): number[] {
  return values.map((value, index) => {
    const prev = values[index - lag];
    if (index < lag || !Number.isFinite(value) || !Number.isFinite(prev)) return Number.NaN;
    return value - prev;
  });
}

function meanAvailable(columns: number[][], length: number): number[] {
  return Array.from({ length }, (_, index) => {
    let sum = 0;
    let count = 0;
    for (const column of columns) {
      const value = column[index];
      if (Number.isFinite(value)) {
        sum += value;
        count += 1;
      }
    }
    return count > 0 ? sum / count : Number.NaN;
  });
}

function softmaxQuadrants(growthZ: number, inflationZ: number): Record<RegimeKey, number> {
  const logits = REGIME_KEYS.map((key) => {
    const meta = REGIME_META[key];
    return (growthZ * meta.growth + inflationZ * meta.inflation) / SOFTMAX_TEMPERATURE;
  });
  const peak = Math.max(...logits);
  const exps = logits.map((value) => Math.exp(value - peak));
  const total = exps.reduce((sum, value) => sum + value, 0) || 1;
  const raw = Object.fromEntries(REGIME_KEYS.map((key, index) => [key, (exps[index] / total) * 100])) as Record<
    RegimeKey,
    number
  >;
  const rounded = Object.fromEntries(REGIME_KEYS.map((key) => [key, Math.round(raw[key] * 10) / 10])) as Record<
    RegimeKey,
    number
  >;
  const drift = Math.round((100 - REGIME_KEYS.reduce((sum, key) => sum + rounded[key], 0)) * 10) / 10;
  if (Math.abs(drift) >= 0.1) {
    const top = REGIME_KEYS.reduce((best, key) => (raw[key] > raw[best] ? key : best), REGIME_KEYS[0]);
    rounded[top] = Math.round((rounded[top] + drift) * 10) / 10;
  }
  return rounded;
}

function lastFinite(values: number[]): number | null {
  for (let i = values.length - 1; i >= 0; i -= 1) {
    if (Number.isFinite(values[i])) return values[i];
  }
  return null;
}

function huPct(value: number): string {
  return `${new Intl.NumberFormat("hu-HU", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(value)}%`;
}

function guidanceFor(dominant: RegimeKey, riskOff: number): MacroPayload["guidance"] {
  const throttle = riskOff >= 60;
  const byRegime: Record<RegimeKey, { title: string; body: string }> = {
    risk_on_inflation: {
      title: "Kockázatvállaló inflációs környezet",
      body: "A növekedési és inflációs tengely is pozitív. A trendkövető sleeve teljes méretben futhat, nyersanyag- és inflációtudatos döntésekkel.",
    },
    risk_on_disinflation: {
      title: "Kockázatvállaló dezinflációs környezet",
      body: "A növekedés támogatott, az inflációs nyomás enyhül. A kockázatos eszközök felé billenő pozicionálás indokolt, a hozamcsökkenés a durationt segítheti.",
    },
    risk_off_inflation: {
      title: "Kockázatkerülő inflációs környezet",
      body: "Gyenge növekedés és ragadós infláció együtt stagflációs nyomást jelez. A tőkevédelem és a reáleszköz-fedezet kerül előtérbe.",
    },
    risk_off_disinflation: {
      title: "Kockázatkerülő dezinflációs környezet",
      body: "A növekedési tengely gyenge, az infláció csökken. Ilyenkor a defenzív sleeve, a készpénz és a minőségi kötvények kapnak nagyobb súlyt.",
    },
  };
  return {
    title: byRegime[dominant].title,
    body: byRegime[dominant].body,
    vmaster: throttle
      ? `A Risk-Off valószínűség ${huPct(riskOff)}, ezért a V-Master defenzív overlayje él: a támadó ETF-ek a defenzív kosárba kerülnek, a kripto sleeve feleződik, a nem-BIL kitettség pedig legfeljebb 1,00×.`
      : dominant === "risk_on_inflation"
        ? "A V-Master teljes trend sleeve-je engedélyezett. Risk-On Inflation mellett a modell nyersanyag-tudatos: ha az UGL 13612W pontszáma pozitív és versenyképes, bekerülhet a támadó top-2 közé."
        : "A V-Master a saját BAA- és turbószabályai szerint fut. A makró overlay csak akkor korlátoz, ha a Risk-Off valószínűség eléri a 60%-ot.",
    hyperliquid: throttle
      ? `A Hyperliquid továbbra is a 60/40 RS long-short stratégiát futtatja, de a célzott bruttó kitettséget 0,75×-re szorozza, mert a Risk-Off valószínűség ${huPct(riskOff)}.`
      : "A Hyperliquid a 60/40 RS long-short stratégiát 1,00× makrószorzóval futtatja, amíg a Risk-Off valószínűség 60% alatt marad.",
  };
}

function fallbackPayload(error: string, warnings: string[]): MacroPayload {
  const probabilities = {
    risk_on_inflation: 25,
    risk_on_disinflation: 25,
    risk_off_inflation: 25,
    risk_off_disinflation: 25,
  };
  return {
    ok: false,
    fetchedAtUtc: new Date().toISOString(),
    cacheTtlSec: CACHE_TTL_MS / 1000,
    asOf: null,
    growthZ: 0,
    inflationZ: 0,
    dominant: "risk_off_disinflation",
    dominantLabel: REGIME_META.risk_off_disinflation.label,
    dominantLabelHu: REGIME_META.risk_off_disinflation.labelHu,
    probabilities,
    riskOffProbability: 50,
    riskOnProbability: 50,
    inflationProbability: 50,
    history: [],
    proxies: [],
    warnings: [...warnings, error],
    error,
    guidance: guidanceFor("risk_off_disinflation", 50),
  };
}

function buildPayload(closes: SeriesMap, fetchWarnings: string[]): MacroPayload {
  const dates = unionDates(closes);
  if (dates.length < Z_MIN_PERIODS + 10) {
    return fallbackPayload("Nincs elég piaci előzmény a makró rezsimhez", fetchWarnings);
  }

  const warnings = [...fetchWarnings];
  const proxies: MacroProxy[] = [];
  const growthCols: number[][] = [];
  const inflCols: number[][] = [];

  const addProxy = (name: string, axis: "growth" | "inflation", raw: number[], note: string) => {
    const z = ewmaZ(raw);
    if (lastFinite(z) === null) {
      warnings.push(`${name}: kihagyva, mert nincs elég adat`);
      return;
    }
    proxies.push({
      name,
      axis,
      last: lastFinite(raw) !== null ? Math.round((lastFinite(raw) as number) * 10000) / 10000 : null,
      z: lastFinite(z) !== null ? Math.round((lastFinite(z) as number) * 1000) / 1000 : null,
      note,
    });
    if (axis === "growth") growthCols.push(z);
    else inflCols.push(z);
  };

  const spy = aligned(closes.SPY, dates);
  const tlt = aligned(closes.TLT, dates);
  const hyg = aligned(closes.HYG, dates);
  const ief = aligned(closes.IEF, dates);
  const cper = aligned(closes.CPER, dates);
  const gld = aligned(closes.GLD, dates);
  const vix = aligned(closes["^VIX"], dates);
  const tip = aligned(closes.TIP, dates);
  const tnx = aligned(closes["^TNX"], dates);
  const xli = aligned(closes.XLI, dates);
  const xlu = aligned(closes.XLU, dates);

  if (closes.SPY && closes.TLT) {
    addProxy("SPY/TLT trend", "growth", logRatio(spy, tlt), "Részvény/hosszú kötvény arány");
    const ratio = spy.map((value, index) =>
      Number.isFinite(value) && Number.isFinite(tlt[index]) && tlt[index] > 0 ? value / tlt[index] : Number.NaN,
    );
    addProxy("SPY/TLT momentum", "growth", pctChange(ratio, MOMENTUM_DAYS), "63 napos SPY/TLT momentum");
  }
  if (closes.HYG && closes.IEF) {
    addProxy("HYG/IEF", "growth", logRatio(hyg, ief), "Hitelkockázati étvágy");
  }
  if (closes.CPER && closes.GLD) {
    addProxy("CPER/GLD", "growth", logRatio(cper, gld), "Ciklikus réz / arany");
  } else if (closes.XLI && closes.XLU) {
    addProxy("XLI/XLU", "growth", logRatio(xli, xlu), "Ciklikus / defenzív részvény");
    warnings.push("CPER/GLD hiányzott, XLI/XLU tartalékot használtam");
  }
  if (closes["^VIX"]) {
    addProxy(
      "inverz VIX",
      "growth",
      vix.map((value) => (Number.isFinite(value) && value > 0 ? -Math.log(value) : Number.NaN)),
      "Alacsonyabb VIX = risk-on",
    );
  }
  if (closes.TIP && closes.IEF) {
    addProxy("TIP/IEF", "inflation", logRatio(tip, ief), "Piaci inflációs várakozás");
  }
  const commodityTicker = (["DBC", "GSG", "USO"] as const).find((ticker) => closes[ticker]);
  if (commodityTicker) {
    const commodity = aligned(closes[commodityTicker], dates).map((value) =>
      Number.isFinite(value) && value > 0 ? Math.log(value) : Number.NaN,
    );
    addProxy(`${commodityTicker} trend`, "inflation", commodity, "Nyersanyagár-trend");
    if (commodityTicker !== "DBC") warnings.push(`DBC hiányzott, ${commodityTicker} tartalékot használtam`);
  }
  if (closes.GLD && closes.TLT) {
    addProxy("GLD/TLT", "inflation", logRatio(gld, tlt), "Arany a hosszú kötvényhez képest");
  }
  if (closes["^TNX"]) {
    addProxy("^TNX momentum", "inflation", diffLag(tnx, MOMENTUM_DAYS), "10 éves hozam 63 napos változása");
  }

  if (growthCols.length < 2 || inflCols.length < 2) {
    return fallbackPayload("Túl kevés növekedési vagy inflációs proxy maradt", warnings);
  }

  const growth = meanAvailable(growthCols, dates.length);
  const inflation = meanAvailable(inflCols, dates.length);
  const history: MacroHistoryPoint[] = [];
  for (let i = 0; i < dates.length; i += 1) {
    if (!Number.isFinite(growth[i]) || !Number.isFinite(inflation[i])) continue;
    const probabilities = softmaxQuadrants(growth[i], inflation[i]);
    history.push({
      date: dates[i],
      growthZ: Math.round(growth[i] * 1000) / 1000,
      inflationZ: Math.round(inflation[i] * 1000) / 1000,
      riskOnInflation: probabilities.risk_on_inflation,
      riskOnDisinflation: probabilities.risk_on_disinflation,
      riskOffInflation: probabilities.risk_off_inflation,
      riskOffDisinflation: probabilities.risk_off_disinflation,
    });
  }
  if (history.length === 0) {
    return fallbackPayload("A z-score számítás nem adott érvényes napot", warnings);
  }

  const last = history[history.length - 1];
  const probabilities = {
    risk_on_inflation: last.riskOnInflation,
    risk_on_disinflation: last.riskOnDisinflation,
    risk_off_inflation: last.riskOffInflation,
    risk_off_disinflation: last.riskOffDisinflation,
  };
  const dominant = REGIME_KEYS.reduce(
    (best, key) => (probabilities[key] > probabilities[best] ? key : best),
    REGIME_KEYS[0],
  );
  const riskOffProbability = Math.round((probabilities.risk_off_inflation + probabilities.risk_off_disinflation) * 10) / 10;
  const riskOnProbability = Math.round((probabilities.risk_on_inflation + probabilities.risk_on_disinflation) * 10) / 10;
  const inflationProbability = Math.round((probabilities.risk_on_inflation + probabilities.risk_off_inflation) * 10) / 10;

  return {
    ok: true,
    fetchedAtUtc: new Date().toISOString(),
    cacheTtlSec: CACHE_TTL_MS / 1000,
    asOf: last.date,
    growthZ: last.growthZ,
    inflationZ: last.inflationZ,
    dominant,
    dominantLabel: REGIME_META[dominant].label,
    dominantLabelHu: REGIME_META[dominant].labelHu,
    probabilities,
    riskOffProbability,
    riskOnProbability,
    inflationProbability,
    history,
    proxies,
    warnings,
    guidance: guidanceFor(dominant, riskOffProbability),
  };
}

export async function loadMacro(force = false): Promise<MacroPayload> {
  const now = Date.now();
  if (!force && cache && now - cache.at < CACHE_TTL_MS) {
    return cache.payload;
  }
  if (!force && inflight) return inflight;
  inflight = fetchCloseHistory()
    .then(({ closes, warnings }) => {
      const payload = Object.keys(closes).length === 0
        ? fallbackPayload("Egyetlen piaci proxy sem volt letölthető", warnings)
        : buildPayload(closes, warnings);
      cache = { at: Date.now(), payload };
      return payload;
    })
    .catch((error: unknown) => {
      const payload = fallbackPayload(
        error instanceof Error ? error.message : "A makró adatok betöltése nem sikerült",
        [],
      );
      cache = { at: Date.now(), payload };
      return payload;
    })
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

import { readFile } from "node:fs/promises";
import path from "node:path";
import { num, parseCsv } from "./csv";
import { daysUntilBudapest } from "./format";
import { reconstructLedger } from "./hlLedger";
import {
  detectEquityBreaks,
  evaluateBrokerSnapshot,
  reconstructFilledPositions,
  type BrokerSnapshot,
} from "./vmasterReconcile";
import breakingNewsFallback from "./breakingNewsFallback.json";
import { isNewsFeedStale, safeNewsUrl } from "./news";
import {
  emptyTradingAlphaFeed,
  normalizeTradingAlpha,
  type TradingAlphaJson,
} from "./tradingAlpha";
import { buildScannerEquityCurve } from "./scannerEquity";
import { emptyTradeSetupFeed, normalizeTradeSetups, type TradeSetupsJson } from "./tradeSetups";
import {
  emptyBacktestLedger,
  emptyDriftCheck,
  emptyEventRadar,
  emptyNightWatch,
  normalizeBacktestLedger,
  normalizeDriftCheck,
  normalizeEventRadar,
  normalizeNightWatch,
} from "./deskModules";
import {
  emptyDailyRisk,
  emptyHyrotraderReadiness,
  emptyTradeJournalFeed,
  normalizeDailyRisk,
  normalizeHyrotraderReadiness,
  normalizeTradeJournal,
  type DailyRiskJson,
  type TradeJournalJson,
} from "./tradeJournal";
import type {
  BreakingNewsFeed,
  BreakingNewsItem,
  DeskPayload,
  EquityPoint,
  HlPosition,
  HlTrade,
  NewsCategory,
  NewsSeverity,
  PositionHealth,
  ScannerAlert,
  ScannerMover,
  ScannerPaperClosedTrade,
  ScannerPaperFill,
  ScannerPaperPosition,
  ScannerSpike,
  StrategyScorecard,
  VmasterOrder,
  VmasterPosition,
} from "./types";

const REPO = "balazsritter7/Trading-Bot-";
const RAW = `https://raw.githubusercontent.com/${REPO}/main`;
const GH_STATE = `https://api.github.com/repos/${REPO}/contents/hyperliquid_bot/state`;
const HL_INFO = "https://api.hyperliquid.xyz/info";
const ALPACA_PAPER = "https://paper-api.alpaca.markets";
const ALPACA_DASHBOARD = "https://app.alpaca.markets/paper/dashboard/overview";
const TARGET_DATE = "2027-06-22";
const CACHE_TTL_MS = 45_000;
const FETCH_TIMEOUT_MS = 12_000;
const REPO_ROOT = path.resolve(process.cwd().endsWith("desk") ? path.join(process.cwd(), "..") : process.cwd());

type CacheEntry = { at: number; payload: DeskPayload };
let cache: CacheEntry | null = null;
let inflight: Promise<DeskPayload> | null = null;

type PortfolioJson = {
  strategy?: string;
  last_run_utc?: string;
  last_rebalance_date_utc?: string;
  starting_capital_usd?: number;
  cash_usd?: number;
  equity_usd?: number;
  peak_equity_usd?: number;
  max_drawdown_pct?: number;
  realized_pnl_usd?: number;
  unrealized_pnl_usd?: number;
  cumulative_fees_usd?: number;
  cumulative_funding_usd?: number;
  total_trades?: number;
  total_volume_usd?: number;
  last_regime?: string;
  positions?: Record<
    string,
    {
      qty: number;
      avg_entry_px: number;
      mark_px: number;
      unrealized_pnl_usd?: number;
      notional_usd?: number;
    }
  >;
};

type ScannerMoverJson = {
  symbol?: string;
  asset_class?: string;
  vol_ratio?: number;
  bar_return_pct?: number;
};

type ScannerJson = {
  last_scan_utc?: string;
  universe_sizes?: {
    crypto?: number;
    stocks?: number;
  };
  alerts?: Record<
    string,
    {
      alerted_at_utc?: string;
      vol_ratio?: number;
      bar_time_utc?: string;
      direction?: string;
      price?: number | null;
      bar_return_pct?: number | null;
      entry?: number | null;
      pullback_entry?: number | null;
      stop_loss?: number | null;
      target_2r?: number | null;
      asset_class?: string;
    }
  >;
  last_scan?: {
    btc_regime?: string;
    btc_vs_sma20_pct?: number;
    crypto_evaluated?: number;
    stocks_evaluated?: number;
    stocks_status?: string;
    triggered?: unknown[];
    spikes?: Array<{
      symbol?: string;
      asset_class?: string;
      direction?: string;
      price?: number | null;
      bar_time_utc?: string;
      bar_return_pct?: number | null;
      vol_ratio?: number | null;
      entry?: number | null;
      pullback_entry?: number | null;
      stop_loss?: number | null;
      target_2r?: number | null;
      grade?: string | null;
      daily_trend?: string | null;
      h4_trend?: string | null;
      in_mid_range?: boolean | null;
      grade_reasons?: string[];
      regime?: string | null;
    }>;
    top5?: ScannerMoverJson[];
    top10?: ScannerMoverJson[];
    universe_sizes?: {
      crypto?: number;
      stocks?: number;
    };
  };
  position_health?: {
    checked_at_utc?: string;
    status?: string;
    open_positions?: number;
    label?: string;
    triggered?: string[];
    positions?: Array<{
      symbol?: string;
      side?: string;
      mark_px?: number | null;
      adverse_1h_pct?: number | null;
      unrealized_pnl_pct?: number | null;
      vol_ratio?: number | null;
      status?: string;
      reasons?: string[];
    }>;
  };
};

type PaperPortfolioJson = {
  equity_usd?: number;
  cash_usd?: number;
  starting_equity_usd?: number;
  peak_equity_usd?: number;
  equity_history?: Array<{
    timestamp_utc?: string;
    equity_usd?: number;
  }>;
  open_positions?: Array<{
    symbol?: string;
    side?: string;
    qty?: number;
    entry?: number;
    stop?: number;
    target?: number;
    opened_at_utc?: string;
    asset_class?: string;
    mark_px?: number;
    current_px?: number;
  }>;
  pending_signals?: unknown[];
  closed_trades?: Array<{
    symbol?: string;
    side?: string;
    qty?: number;
    entry?: number;
    exit?: number;
    opened_at_utc?: string;
    closed_at_utc?: string;
    reason?: string;
    stop?: number;
    target?: number;
    net_pnl_usd?: number;
    asset_class?: string;
  }>;
  events?: Array<{
    type?: string;
    symbol?: string;
    fill_px?: number;
    timestamp_utc?: string;
    opened_at_utc?: string;
    queued_at_utc?: string;
    side?: string;
    qty?: number;
  }>;
  updated_at_utc?: string;
  paper_trading_only?: boolean;
  daily_risk?: DailyRiskJson;
  hyrotrader_readiness?: Record<string, unknown>;
  kill_switch_active?: boolean;
  stop_cooldowns?: Array<{
    symbol?: string;
    side?: string;
    stopped_at_utc?: string;
    until_utc?: string;
    remaining_minutes?: number;
    skip_reason?: string;
    skip_detail?: string;
  }>;
};

type VmasterStateJson = {
  starting_equity_usd?: number;
  equity_history?: Array<{
    date?: string;
    equity?: number;
  }>;
  broker_snapshot?: BrokerSnapshot;
  macro_regime?: {
    dominant_label?: string;
  };
  macro_overlay?: {
    reason?: string;
  };
};

type BreakingNewsJson = {
  updated_at?: string;
  source?: string;
  items?: Array<{
    id?: string;
    timestamp_utc?: string;
    source_handle?: string;
    category?: string;
    severity?: string;
    title_hu?: string;
    summary_hu?: string;
    raw_text?: string;
    tickers?: string[];
    url?: string;
    volume_reaction_note?: string;
  }>;
};

type GithubFile = { name: string; type: string };

function normalizeNews(raw: BreakingNewsJson, fetched: boolean): BreakingNewsFeed {
  const categories = new Set(["hack", "macro", "whale"]);
  const severities = new Set(["critical", "high", "medium"]);
  const items: BreakingNewsItem[] = (raw.items ?? [])
    .filter((item) => item.id && item.title_hu && item.timestamp_utc)
    .map((item) => ({
      id: String(item.id),
      timestampUtc: String(item.timestamp_utc),
      sourceHandle: item.source_handle ?? "—",
      category: (categories.has(item.category ?? "") ? item.category : "macro") as NewsCategory,
      severity: (severities.has(item.severity ?? "") ? item.severity : "medium") as NewsSeverity,
      titleHu: String(item.title_hu),
      summaryHu: item.summary_hu ?? "",
      rawText: item.raw_text ?? "",
      tickers: Array.isArray(item.tickers) ? item.tickers.map(String) : [],
      url: safeNewsUrl(item.url),
      volumeReactionNote: item.volume_reaction_note ?? "",
    }))
    .sort((a, b) => b.timestampUtc.localeCompare(a.timestampUtc));
  const stale = isNewsFeedStale(raw.updated_at ?? null);
  return {
    updatedAtUtc: raw.updated_at ?? null,
    source: raw.source ?? "X eseményfigyelő",
    live: fetched && !stale,
    stale,
    items,
  };
}

async function fetchText(url: string, init?: RequestInit): Promise<string> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const response = await fetch(url, {
      ...init,
      signal: controller.signal,
      cache: "no-store",
      headers: {
        Accept: "application/json, text/plain, */*",
        "User-Agent": "mio-trading-desk",
        ...(init?.headers ?? {}),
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

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  return JSON.parse(await fetchText(url, init)) as T;
}

async function listStateFiles(): Promise<string[]> {
  try {
    const listing = await fetchJson<GithubFile[]>(GH_STATE, {
      headers: { Accept: "application/vnd.github+json" },
    });
    return listing.filter((item) => item.type === "file").map((item) => item.name);
  } catch {
    return ["portfolio.json", "equity_curve.csv", "trades.csv"];
  }
}

function pickFile(names: string[], preferred: string, fallbackNeedle: string): string {
  if (names.includes(preferred)) return preferred;
  const match = names.find((name) => name.toLowerCase().includes(fallbackNeedle));
  return match ?? preferred;
}

function parseBotRegime(raw: string | undefined): DeskPayload["regime"]["label"] {
  const text = (raw ?? "").toUpperCase();
  if (text.includes("RISK-ON")) return "RISK-ON";
  if (text.includes("RISK-OFF")) return "RISK-OFF";
  return "ISMERETLEN";
}

async function readRepoText(relativePath: string): Promise<string | null> {
  try {
    return await readFile(path.join(REPO_ROOT, relativePath), "utf8");
  } catch {
    return null;
  }
}

async function readRepoJson<T>(relativePath: string): Promise<T | null> {
  const text = await readRepoText(relativePath);
  if (!text) return null;
  return JSON.parse(text) as T;
}

function finitePositive(value: unknown): number | null {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) && n > 0 ? n : null;
}

async function loadAlpaca(): Promise<{
  live: boolean;
  equityUsd: number;
  cashUsd: number | null;
  buyingPowerUsd: number | null;
  lastEquityUsd: number | null;
  status: string;
  positions: VmasterPosition[];
} | null> {
  const key = process.env.ALPACA_API_KEY?.trim();
  const secret = process.env.ALPACA_SECRET_KEY?.trim();
  if (!key || !secret) return null;

  const headers = {
    "APCA-API-KEY-ID": key,
    "APCA-API-SECRET-KEY": secret,
  };

  const [account, positions] = await Promise.all([
    fetchJson<{
      equity?: string;
      cash?: string;
      buying_power?: string;
      last_equity?: string;
      status?: string;
    }>(`${ALPACA_PAPER}/v2/account`, { headers }),
    fetchJson<
      Array<{
        symbol: string;
        qty: string;
        avg_entry_price?: string;
        current_price?: string;
        market_value?: string;
        unrealized_pl?: string;
        unrealized_plpc?: string;
        side?: string;
      }>
    >(`${ALPACA_PAPER}/v2/positions`, { headers }),
  ]);

  return {
    live: true,
    equityUsd: num(account.equity, Number.NaN),
    cashUsd: account.cash !== undefined ? num(account.cash) : null,
    buyingPowerUsd: account.buying_power !== undefined ? num(account.buying_power) : null,
    lastEquityUsd: account.last_equity !== undefined ? num(account.last_equity) : null,
    status: account.status ?? "ACTIVE",
    positions: positions.map((pos) => ({
      symbol: pos.symbol,
      qty: num(pos.qty),
      avgEntryPx: pos.avg_entry_price !== undefined ? num(pos.avg_entry_price) : null,
      livePx: pos.current_price !== undefined ? num(pos.current_price) : null,
      marketValueUsd: pos.market_value !== undefined ? num(pos.market_value) : null,
      unrealizedPnlUsd: pos.unrealized_pl !== undefined ? num(pos.unrealized_pl) : null,
      unrealizedPnlPct:
        pos.unrealized_plpc !== undefined ? num(pos.unrealized_plpc) * 100 : null,
      side: (pos.side ?? "long").toLowerCase() === "short" ? "Short" : "Long",
    })),
  };
}

async function buildPayload(): Promise<DeskPayload> {
  const warnings: string[] = [];
  const stateFiles = await listStateFiles();
  const equityFile = pickFile(stateFiles, "equity_curve.csv", "equity");
  const tradesFile = pickFile(stateFiles, "trades.csv", "trade");

  const localPortfolio = await readRepoJson<PortfolioJson>("hyperliquid_bot/state/portfolio.json");
  const localEquity = await readRepoText("hyperliquid_bot/state/equity_curve.csv");
  const localTrades = await readRepoText("hyperliquid_bot/state/trades.csv");
  const localJournal = await readRepoText("vmaster/paper_journal.csv");
  const localScanner = await readRepoJson<ScannerJson>("scanner/state.json");
  const localPaper = await readRepoJson<PaperPortfolioJson>("scanner/paper_portfolio.json");
  const localVmaster = await readRepoJson<VmasterStateJson>("vmaster/state.json");
  const localNews = await readRepoJson<BreakingNewsJson>("scanner/breaking_news.json");
  const localAlpha = await readRepoJson<TradingAlphaJson>("scanner/trading_alpha_feed.json");
  const localSetups = await readRepoJson<TradeSetupsJson>("scanner/trade_setups.json");
  const localTradeJournal = await readRepoJson<TradeJournalJson>("scanner/trade_journal.json");
  const localEventRadar = await readRepoJson<Record<string, unknown>>("scanner/event_radar.json");
  const localNightWatch = await readRepoJson<Record<string, unknown>>("scanner/night_watch.json");
  const localBacktestLedger = await readRepoJson<Record<string, unknown>>("scanner/backtest_ledger.json");
  const localDriftCheck = await readRepoJson<Record<string, unknown>>("scanner/drift_check.json");
  const apiFetchedAtUtc = new Date().toISOString();

  const [portfolio, equityCsv, tradesCsv, journalCsv, scanner, paperBook, breakingNews, tradingAlphaRaw, tradeSetups, tradeJournal, vmasterState, mids, eventRadarRaw, nightWatchRaw, backtestLedgerRaw, driftCheckRaw] = await Promise.all([
    localPortfolio ? Promise.resolve(localPortfolio) : fetchJson<PortfolioJson>(`${RAW}/hyperliquid_bot/state/portfolio.json`),
    localEquity ? Promise.resolve(localEquity) : fetchText(`${RAW}/hyperliquid_bot/state/${equityFile}`),
    localTrades ? Promise.resolve(localTrades) : fetchText(`${RAW}/hyperliquid_bot/state/${tradesFile}`),
    localJournal ? Promise.resolve(localJournal) : fetchText(`${RAW}/vmaster/paper_journal.csv`),
    localScanner ? Promise.resolve(localScanner) : fetchJson<ScannerJson>(`${RAW}/scanner/state.json`),
    localPaper
      ? Promise.resolve(localPaper)
      : fetchJson<PaperPortfolioJson>(`${RAW}/scanner/paper_portfolio.json`).catch(() => null),
    localNews
      ? Promise.resolve(localNews)
      : fetchJson<BreakingNewsJson>(`${RAW}/scanner/breaking_news.json`).catch((error: unknown) => {
          console.error("breaking news fetch failed", error instanceof Error ? error.message : "unknown");
          return null;
        }),
    localAlpha
      ? Promise.resolve(localAlpha)
      : fetchJson<TradingAlphaJson>(`${RAW}/scanner/trading_alpha_feed.json`).catch((error: unknown) => {
          console.error("trading alpha fetch failed", error instanceof Error ? error.message : "unknown");
          return null;
        }),
    localSetups
      ? Promise.resolve(localSetups)
      : fetchJson<TradeSetupsJson>(`${RAW}/scanner/trade_setups.json`).catch((error: unknown) => {
          console.error("trade setups fetch failed", error instanceof Error ? error.message : "unknown");
          return null;
        }),
    localTradeJournal
      ? Promise.resolve(localTradeJournal)
      : fetchJson<TradeJournalJson>(`${RAW}/scanner/trade_journal.json`).catch((error: unknown) => {
          console.error("trade journal fetch failed", error instanceof Error ? error.message : "unknown");
          return null;
        }),
    localVmaster
      ? Promise.resolve(localVmaster)
      : fetchJson<VmasterStateJson>(`${RAW}/vmaster/state.json`).catch((error: unknown) => {
          warnings.push("A V-Master state.json most nem érhető el, az egyenlegtörténet hiányozhat.");
          console.error("vmaster state fetch failed", error instanceof Error ? error.message : "unknown");
          return {} as VmasterStateJson;
        }),
    fetchJson<Record<string, string>>(HL_INFO, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "allMids" }),
    }).catch((error: unknown) => {
      warnings.push("A Hyperliquid élő árfolyamok most nem érhetők el, a mentett mark árakat használom.");
      console.error("hyperliquid mids failed", error instanceof Error ? error.message : "unknown");
      return null;
    }),
    localEventRadar
      ? Promise.resolve(localEventRadar)
      : fetchJson<Record<string, unknown>>(`${RAW}/scanner/event_radar.json`).catch(() => null),
    localNightWatch
      ? Promise.resolve(localNightWatch)
      : fetchJson<Record<string, unknown>>(`${RAW}/scanner/night_watch.json`).catch(() => null),
    localBacktestLedger
      ? Promise.resolve(localBacktestLedger)
      : fetchJson<Record<string, unknown>>(`${RAW}/scanner/backtest_ledger.json`).catch(() => null),
    localDriftCheck
      ? Promise.resolve(localDriftCheck)
      : fetchJson<Record<string, unknown>>(`${RAW}/scanner/drift_check.json`).catch(() => null),
  ]);

  const positions: HlPosition[] = Object.entries(portfolio.positions ?? {}).map(([symbol, pos]) => {
    const livePxCandidate = finitePositive(mids?.[symbol]);
    const savedPx = finitePositive(pos.mark_px);
    const livePx = livePxCandidate ?? savedPx ?? 0;
    const priceSource: "live" | "saved" = livePxCandidate !== null ? "live" : "saved";
    const settlementPx = savedPx ?? livePx;
    const unrealized = pos.qty * (settlementPx - pos.avg_entry_px);
    const valueUsd = pos.qty * settlementPx;
    const cost = Math.abs(pos.qty * pos.avg_entry_px);
    return {
      symbol,
      qty: pos.qty,
      side: pos.qty >= 0 ? "Long" : "Short",
      avgEntryPx: pos.avg_entry_px,
      livePx: settlementPx,
      priceSource,
      valueUsd,
      notionalUsd: Math.abs(valueUsd),
      unrealizedPnlUsd: unrealized,
      unrealizedPnlPct: cost > 0 ? (unrealized / cost) * 100 : 0,
    };
  });

  const freshPriceCount = positions.filter((pos) => pos.priceSource === "live").length;
  const savedPriceCount = positions.filter((pos) => pos.priceSource === "saved").length;
  const pricesLive = positions.length > 0 && freshPriceCount === positions.length;
  const cashUsd = portfolio.cash_usd ?? 0;
  const unrealizedPnlUsd = positions.reduce((sum, pos) => sum + pos.unrealizedPnlUsd, 0);
  const liveEquityUsd = cashUsd + unrealizedPnlUsd;
  const starting = portfolio.starting_capital_usd ?? 10_000;
  const peakEquityUsd = Math.max(portfolio.peak_equity_usd ?? liveEquityUsd, liveEquityUsd);
  const liveDrawdownPct = peakEquityUsd > 0 ? ((liveEquityUsd - peakEquityUsd) / peakEquityUsd) * 100 : 0;
  const maxDrawdownPct = Math.min(portfolio.max_drawdown_pct ?? 0, liveDrawdownPct);
  const grossExposureUsd = positions.reduce((sum, pos) => sum + pos.notionalUsd, 0);
  const netExposureUsd = positions.reduce((sum, pos) => sum + pos.valueUsd, 0);

  const equityCurve: EquityPoint[] = parseCsv(equityCsv).map((row) => ({
    timestampUtc: row.timestamp_utc,
    equityUsd: num(row.equity_usd),
    returnPct: num(row.return_pct),
    drawdownPct: num(row.drawdown_pct),
    regime: row.regime,
  }));
  if (equityCurve.length === 0 || Math.abs(equityCurve[equityCurve.length - 1].equityUsd - liveEquityUsd) > 0.5) {
    equityCurve.push({
      timestampUtc: new Date().toISOString(),
      equityUsd: liveEquityUsd,
      returnPct: ((liveEquityUsd - starting) / starting) * 100,
      drawdownPct: liveDrawdownPct,
      regime: portfolio.last_regime ?? "",
    });
  }

  const trades: HlTrade[] = parseCsv(tradesCsv).map((row) => ({
    timestampUtc: row.timestamp_utc,
    rebalanceDateUtc: row.rebalance_date_utc,
    coin: row.coin,
    side: row.side,
    qty: num(row.qty),
    fillPx: num(row.fill_px),
    midPx: num(row.mid_px),
    spreadBps: num(row.spread_bps),
    slippageBps: num(row.slippage_bps),
    notionalUsd: num(row.notional_usd),
    feeUsd: num(row.fee_usd),
    realizedPnlUsd: num(row.realized_pnl_usd),
    reason: row.reason,
  }));

  const journal: VmasterOrder[] = parseCsv(journalCsv).map((row) => ({
    timestamp: row.timestamp,
    baaMode: row.baa_mode,
    side: row.side,
    symbol: row.symbol,
    qty: num(row.qty),
    estPx: num(row.est_px),
    notional: num(row.notional),
    orderId: row.order_id,
  }));

  let vmasterLive = false;
  let vmasterEquity: number | null = null;
  let vmasterCash: number | null = null;
  let vmasterBp: number | null = null;
  let vmasterLast: number | null = null;
  let vmasterStatus = "Egyeztetés szükséges";
  let vmasterPositions: VmasterPosition[] = [];
  const filledFromJournal = reconstructFilledPositions(
    journal.map((order) => ({ symbol: order.symbol, side: order.side, qty: order.qty })),
  );
  let vmasterNote =
    "A napló beküldött megbízásokat tartalmaz, igazolt teljesítés nélkül. Az egyenleg és a pozíció csak egyeztetés után jelenik meg.";
  void filledFromJournal;

  try {
    const alpaca = await loadAlpaca();
    if (alpaca) {
      vmasterLive = true;
      vmasterEquity = alpaca.equityUsd;
      vmasterCash = alpaca.cashUsd;
      vmasterBp = alpaca.buyingPowerUsd;
      vmasterLast = alpaca.lastEquityUsd;
      vmasterStatus = alpaca.status;
      vmasterPositions = alpaca.positions;
      vmasterNote = "Élő Alpaca Paper számla, csak olvasási hozzáféréssel.";
    }
  } catch (error) {
    warnings.push("Az Alpaca Paper számla most nem érhető el, a naplóadatokat mutatom.");
    console.error("alpaca paper fetch failed", error instanceof Error ? error.message : "unknown");
  }

  const vmasterHistory = (vmasterState.equity_history ?? [])
    .filter((row) => row.date && Number.isFinite(row.equity))
    .map((row) => ({
      date: row.date as string,
      equity: Number(row.equity),
    }));
  const vmasterStart =
    Number.isFinite(vmasterState.starting_equity_usd) && Number(vmasterState.starting_equity_usd) > 0
      ? Number(vmasterState.starting_equity_usd)
      : (vmasterHistory[0]?.equity ?? null);
  const equityBreaks = detectEquityBreaks(vmasterHistory);
  const snapshotEval = evaluateBrokerSnapshot(vmasterState.broker_snapshot);
  let snapshotReconciled = false;
  if (!vmasterLive) {
    if (snapshotEval.ok && equityBreaks.length === 0 && snapshotEval.equityUsd !== null) {
      snapshotReconciled = true;
      vmasterEquity = snapshotEval.equityUsd;
      vmasterCash = snapshotEval.cashUsd;
      vmasterBp = snapshotEval.buyingPowerUsd;
      vmasterLast = snapshotEval.lastEquityUsd;
      vmasterStatus = "Egyeztetve (Alpaca)";
      vmasterPositions = (vmasterState.broker_snapshot?.positions ?? []).flatMap((pos) => {
        const symbol = String(pos.symbol ?? "").trim();
        const qty = Number(pos.qty);
        const marketValue = Number(pos.market_value_usd);
        const unrealized = Number(pos.unrealized_pnl_usd);
        if (!symbol || !Number.isFinite(qty) || !Number.isFinite(marketValue) || !Number.isFinite(unrealized)) {
          return [];
        }
        const livePx = qty !== 0 ? marketValue / qty : null;
        const cost = marketValue - unrealized;
        const avgEntryPx = qty !== 0 ? cost / qty : null;
        const unrealizedPnlPct = Math.abs(cost) > 0 ? (unrealized / Math.abs(cost)) * 100 : null;
        return [
          {
            symbol,
            qty,
            avgEntryPx,
            livePx,
            marketValueUsd: marketValue,
            unrealizedPnlUsd: unrealized,
            unrealizedPnlPct,
            side: pos.side === "Short" ? "Short" : "Long",
          },
        ];
      });
      const stamp = snapshotEval.reconciledAtUtc ?? "ismeretlen időpont";
      vmasterNote = `Egyeztetve (Alpaca). Mentett Alpaca Paper pillanatkép: ${stamp}. A webalkalmazás nem tárol Alpaca kulcsot.`;
    } else {
      vmasterEquity = null;
      vmasterCash = null;
      vmasterBp = null;
      vmasterLast = null;
      vmasterPositions = [];
      vmasterStatus = "Egyeztetés szükséges";
      if (equityBreaks.length > 0) {
        warnings.push("A V-Master számla egyeztetésre vár. Az egyenlegtörténetben igazolatlan töréspont van, ezért nem számítjuk bele az eredménybe.");
      } else if (!snapshotEval.ok) {
        warnings.push("A V-Master számla egyeztetésre vár. A mentett Alpaca pillanatkép hiányzik vagy nem egyezik a készpénz és a pozíciók összegével.");
      } else {
        warnings.push("A V-Master számla egyeztetésre vár.");
      }
      vmasterNote =
        "Egyeztetés szükséges. A naplóból becsült BIL/UUP érték nem igazolt pozíció, és nem kerül az összesített kitettségbe.";
    }
  } else if (equityBreaks.length > 0) {
    warnings.push("A V-Master egyenlegtörténetben bizonytalan töréspont van, ezt nem számoljuk bele a hozamba.");
  }
  const vmasterCurve: EquityPoint[] = vmasterHistory.map((row, index) => {
    const peak = Math.max(...vmasterHistory.slice(0, index + 1).map((item) => item.equity));
    const start = vmasterStart ?? row.equity;
    return {
      timestampUtc: `${row.date}T12:00:00Z`,
      equityUsd: row.equity,
      returnPct: start !== 0 ? ((row.equity - start) / start) * 100 : 0,
      drawdownPct: peak > 0 ? ((row.equity - peak) / peak) * 100 : 0,
      regime: "",
    };
  });
  if ((vmasterLive || snapshotReconciled) && vmasterEquity !== null && (vmasterCurve.length === 0 || Math.abs(vmasterCurve[vmasterCurve.length - 1].equityUsd - vmasterEquity) > 0.5)) {
    const start = vmasterStart ?? vmasterEquity;
    const peak = Math.max(vmasterEquity, ...vmasterCurve.map((point) => point.equityUsd), start);
    vmasterCurve.push({
      timestampUtc: new Date().toISOString(),
      equityUsd: vmasterEquity,
      returnPct: start !== 0 ? ((vmasterEquity - start) / start) * 100 : 0,
      drawdownPct: peak > 0 ? ((vmasterEquity - peak) / peak) * 100 : 0,
      regime: "",
    });
  }
  const vmasterPeak = vmasterCurve.reduce((max, point) => Math.max(max, point.equityUsd), vmasterStart ?? vmasterEquity ?? 0);
  const vmasterMaxDd =
    vmasterCurve.length > 0 && vmasterEquity !== null
      ? Math.min(...vmasterCurve.map((point) => point.drawdownPct), vmasterPeak > 0 ? ((vmasterEquity - vmasterPeak) / vmasterPeak) * 100 : 0)
      : null;
  const vmasterEquityKnown = Boolean((vmasterLive || snapshotReconciled) && vmasterEquity !== null && equityBreaks.length === 0);
  const vmasterNetPnl = vmasterEquityKnown && vmasterStart !== null && vmasterEquity !== null ? vmasterEquity - vmasterStart : null;
  const vmasterNetPnlPct = vmasterStart && vmasterStart !== 0 && vmasterNetPnl !== null ? (vmasterNetPnl / vmasterStart) * 100 : null;
  const vmasterMaxDdSafe = vmasterEquityKnown ? vmasterMaxDd : null;

  const ledger = reconstructLedger(
    trades.map((trade) => ({
      timestampUtc: trade.timestampUtc,
      coin: trade.coin,
      side: trade.side,
      qty: trade.qty,
      fillPx: trade.fillPx,
      feeUsd: trade.feeUsd,
      realizedPnlUsd: trade.realizedPnlUsd,
      reason: trade.reason,
    })),
  );
  const hlWinRate = ledger.winRatePct;
  const longNotional = positions.filter((pos) => pos.qty > 0).reduce((sum, pos) => sum + pos.notionalUsd, 0);
  const shortNotional = positions.filter((pos) => pos.qty < 0).reduce((sum, pos) => sum + pos.notionalUsd, 0);
  const unrealizedTotal = positions.reduce((sum, pos) => sum + pos.unrealizedPnlUsd, 0);
  const vvvTao = positions.filter((pos) => pos.symbol === "VVV" || pos.symbol === "TAO").reduce((sum, pos) => sum + pos.unrealizedPnlUsd, 0);
  const concentrationNote =
    unrealizedTotal !== 0 ? `A nyitott eredmény ${((vvvTao / unrealizedTotal) * 100).toFixed(1).replace(".", ",")}%‑át a VVV és a TAO adja.` : null;
  const stressPnlUsd = -0.05 * longNotional - 0.05 * shortNotional;
  const stressPnlPct = liveEquityUsd > 0 ? (stressPnlUsd / liveEquityUsd) * 100 : null;

  const lastScan = scanner.last_scan ?? {};
  const mapMover = (row: ScannerMoverJson): ScannerMover => ({
    symbol: row.symbol ?? "—",
    assetClass: row.asset_class ?? "crypto",
    volRatio: row.vol_ratio ?? 0,
    barReturnPct: row.bar_return_pct ?? 0,
  });
  const top5: ScannerMover[] = (lastScan.top5 ?? []).map(mapMover);
  const topMovers: ScannerMover[] = (lastScan.top10 && lastScan.top10.length > 0 ? lastScan.top10 : lastScan.top5 ?? []).map(mapMover);
  const universeCrypto = scanner.universe_sizes?.crypto ?? lastScan.universe_sizes?.crypto ?? lastScan.crypto_evaluated ?? null;
  const universeStocks = scanner.universe_sizes?.stocks ?? lastScan.universe_sizes?.stocks ?? lastScan.stocks_evaluated ?? null;
  const universeLabel =
    universeCrypto !== null || universeStocks !== null
      ? `${universeCrypto ?? "—"} kriptó + ${universeStocks ?? "—"} részvény`
      : "—";
  const alerts: ScannerAlert[] = Object.entries(scanner.alerts ?? {}).map(([symbol, alert]) => ({
    symbol,
    alertedAtUtc: alert.alerted_at_utc ?? null,
    volRatio: alert.vol_ratio ?? null,
    barTimeUtc: alert.bar_time_utc ?? null,
    direction: alert.direction ?? null,
    price: alert.price ?? null,
    barReturnPct: alert.bar_return_pct ?? null,
    entry: alert.entry ?? alert.pullback_entry ?? alert.price ?? null,
    stop: alert.stop_loss ?? null,
    target: alert.target_2r ?? null,
    assetClass: alert.asset_class ?? null,
  }));
  const spikes: ScannerSpike[] = (lastScan.spikes ?? [])
    .filter((spike) => spike.symbol)
    .map((spike) => ({
      symbol: String(spike.symbol),
      assetClass: spike.asset_class ?? "crypto",
      direction: spike.direction ?? null,
      volRatio: spike.vol_ratio ?? null,
      barReturnPct: spike.bar_return_pct ?? null,
      price: spike.price ?? null,
      entry: spike.entry ?? spike.pullback_entry ?? spike.price ?? null,
      stop: spike.stop_loss ?? null,
      target: spike.target_2r ?? null,
      barTimeUtc: spike.bar_time_utc ?? null,
      alertedAtUtc: null,
      grade: spike.grade === "PASS" || spike.grade === "WAIT" || spike.grade === "FAIL" ? spike.grade : null,
      dailyTrend: spike.daily_trend === "UP" || spike.daily_trend === "DOWN" || spike.daily_trend === "RANGE" || spike.daily_trend === "UNKNOWN" ? spike.daily_trend : null,
      h4Trend: spike.h4_trend === "UP" || spike.h4_trend === "DOWN" || spike.h4_trend === "RANGE" || spike.h4_trend === "UNKNOWN" ? spike.h4_trend : null,
      inMidRange: typeof spike.in_mid_range === "boolean" ? spike.in_mid_range : null,
      gradeReasons: Array.isArray(spike.grade_reasons) ? spike.grade_reasons.map(String) : [],
      regime: spike.regime ?? null,
    }));
  if (spikes.length === 0) {
    for (const alert of alerts) {
      spikes.push({
        symbol: alert.symbol,
        assetClass: alert.assetClass ?? "crypto",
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
      });
    }
  }
  const currentSpikes: ScannerAlert[] = spikes.map((spike) => ({
    symbol: spike.symbol,
    alertedAtUtc: spike.alertedAtUtc ?? scanner.last_scan_utc ?? null,
    volRatio: spike.volRatio,
    barTimeUtc: spike.barTimeUtc,
    direction: spike.direction,
    price: spike.price,
    barReturnPct: spike.barReturnPct,
    entry: spike.entry,
    stop: spike.stop,
    target: spike.target,
    assetClass: spike.assetClass,
  }));
  const topVolRatio = topMovers.length > 0 ? Math.max(...topMovers.map((mover) => mover.volRatio)) : null;
  const rawHealth = scanner.position_health;
  const positionHealth: PositionHealth | null = rawHealth
    ? {
        checkedAtUtc: rawHealth.checked_at_utc ?? null,
        status: rawHealth.status ?? "IDLE",
        openPositions: rawHealth.open_positions ?? 0,
        label: "Riasztás – nincs automatikus zárás",
        triggered: rawHealth.triggered ?? [],
        positions: (rawHealth.positions ?? []).map((item) => ({
          symbol: item.symbol ?? "—",
          side: item.side ?? "—",
          markPx: item.mark_px ?? null,
          adverse1hPct: item.adverse_1h_pct ?? null,
          unrealizedPnlPct: item.unrealized_pnl_pct ?? null,
          volRatio: item.vol_ratio ?? null,
          status: item.status ?? "UNKNOWN",
          reasons: item.reasons ?? [],
        })),
      }
    : null;

  const vmasterGross = vmasterEquityKnown
    ? vmasterPositions.reduce((sum, pos) => sum + Math.abs(pos.marketValueUsd ?? 0), 0)
    : 0;

  const btcPx = finitePositive(mids?.BTC);
  const botLabel = parseBotRegime(portfolio.last_regime);
  const instantPct = lastScan.btc_vs_sma20_pct ?? null;
  const instantText =
    instantPct === null
      ? "Pillanatnyi BTC · nincs adat"
      : `Pillanatnyi BTC · ${Math.abs(instantPct).toFixed(1).replace(".", ",")}%‑kal az SMA20 ${instantPct >= 0 ? "fölött" : "alatt"}`;
  const appliedMacro = (portfolio as { last_macro_regime?: { risk_off_probability?: number } }).last_macro_regime;
  const appliedMacroMultiplier =
    appliedMacro?.risk_off_probability !== undefined && appliedMacro.risk_off_probability >= 60 ? 0.75 : 1;

  return {
    fetchedAtUtc: new Date().toISOString(),
    cacheTtlSec: CACHE_TTL_MS / 1000,
    warnings,
    goLiveStatus: "Felülvizsgálat szükséges",
    regime: {
      label: botLabel,
      detail: portfolio.last_regime ?? "Nincs botdöntés",
      btcVsSma20Pct: lastScan.btc_vs_sma20_pct ?? null,
      btcPx,
      botDecision: `Napi botdöntés · ${botLabel === "RISK-ON" ? "Risk-On" : botLabel === "RISK-OFF" ? "Risk-Off" : "ismeretlen"}`,
      botDecisionAtUtc: portfolio.last_run_utc ?? null,
      instantBtc: instantText,
      instantBtcAtUtc: scanner.last_scan_utc ?? null,
      appliedMacroMultiplier,
    },
    hyperliquid: {
      strategy: portfolio.strategy ?? "Hyperliquid paper",
      lastRunUtc: portfolio.last_run_utc ?? null,
      lastRebalanceDateUtc: portfolio.last_rebalance_date_utc ?? null,
      startingCapitalUsd: starting,
      cashUsd,
      liveEquityUsd,
      savedEquityUsd: portfolio.equity_usd ?? liveEquityUsd,
      peakEquityUsd,
      maxDrawdownPct,
      realizedPnlUsd: portfolio.realized_pnl_usd ?? 0,
      unrealizedPnlUsd,
      totalPnlUsd: liveEquityUsd - starting,
      totalPnlPct: ((liveEquityUsd - starting) / starting) * 100,
      feesUsd: portfolio.cumulative_fees_usd ?? 0,
      fundingUsd: portfolio.cumulative_funding_usd ?? 0,
      tradeCount: portfolio.total_trades ?? trades.length,
      volumeUsd: portfolio.total_volume_usd ?? 0,
      pricesLive,
      freshPriceCount,
      savedPriceCount,
      apiFetchedAtUtc,
      marketObservedAtUtc: portfolio.last_run_utc ?? null,
      positions: positions.sort((a, b) => b.notionalUsd - a.notionalUsd),
      equityCurve,
      trades: trades.slice().reverse(),
      grossExposureUsd,
      netExposureUsd,
      winRatePct: hlWinRate,
      closedTrades: ledger.closedTrades.length,
      closedTradeNote: ledger.sampleNote,
      executionCount: ledger.executionCount,
      partialReductions: ledger.partialReductionCount,
      fundingComplete: false,
      concentrationNote,
      stressPnlUsd,
      stressPnlPct,
    },
    vmaster: {
      liveAlpaca: vmasterLive,
      alpacaOptional: !vmasterLive,
      status: vmasterStatus,
      equityUsd: vmasterEquity,
      cashUsd: vmasterCash,
      buyingPowerUsd: vmasterBp,
      lastEquityUsd: vmasterLast,
      mode: journal.at(-1)?.baaMode ?? "DEFENSIVE",
      positions: vmasterPositions,
      journal: journal.slice().reverse(),
      dashboardUrl: ALPACA_DASHBOARD,
      sourceNote: vmasterNote,
      startingEquityUsd: vmasterStart,
      netPnlUsd: vmasterNetPnl,
      netPnlPct: vmasterNetPnlPct,
      maxDrawdownPct: vmasterMaxDdSafe,
      winRatePct: null,
      tradeCount: journal.length,
      equityCurve: vmasterCurve,
      equitySource: vmasterLive ? "Élő Alpaca Paper" : snapshotReconciled ? "Alpaca pillanatkép" : "Egyeztetés szükséges",
      reconciliationStatus: vmasterEquityKnown ? "Egyeztetve" : "Egyeztetés szükséges",
      breakpointNote: equityBreaks.length > 0 ? "Bizonytalan számlatöréspont, a hozamból kihagyva." : null,
    },
    scanner: {
      lastScanUtc: scanner.last_scan_utc ?? null,
      measurementStatus: scanner.last_scan_utc ? "Mérés kész" : "Kimaradás",
      cryptoEvaluated: lastScan.crypto_evaluated ?? 0,
      stocksEvaluated: lastScan.stocks_evaluated ?? 0,
      stocksStatus: lastScan.stocks_status ?? "",
      triggeredCount: lastScan.triggered?.length ?? spikes.length,
      spikes,
      currentSpikes,
      historyAlerts: alerts,
      top5,
      topMovers,
      universeLabel,
      universeCrypto,
      universeStocks,
      topVolRatio,
      alerts,
      positionHealth,
      thresholds: {
        cryptoRatio: 2.2,
        cryptoAbsRetPct: 1.5,
        stockRatio: 2.0,
        stockAbsRetPct: 1.2,
      },
      schedule: {
        hyperliquid: "01:10 CET",
        vmaster: "15:45 CET, hétköznap",
        scanner: "*/15 perc",
      },
      paper: paperSummary(paperBook),
      paperPositions: paperPositions(paperBook),
      paperFills: paperFills(paperBook),
      paperClosedTrades: paperClosedTrades(paperBook),
      paperEquityCurve: buildScannerEquityCurve(paperBook),
      dailyRisk: paperBook?.daily_risk ? normalizeDailyRisk(paperBook.daily_risk) : emptyDailyRisk(),
      tradeJournal: tradeJournal ? normalizeTradeJournal(tradeJournal, true) : emptyTradeJournalFeed(),
      hyrotraderReadiness: paperBook?.hyrotrader_readiness
        ? normalizeHyrotraderReadiness(paperBook.hyrotrader_readiness)
        : emptyHyrotraderReadiness(),
    },
    totals: combinedTotals({
      hlEquity: liveEquityUsd,
      hlStart: starting,
      hlPnl: liveEquityUsd - starting,
      hlOpen: positions.length,
      hlGross: grossExposureUsd,
      vmasterKnown: vmasterEquityKnown,
      vmasterEquity,
      vmasterStart,
      vmasterPnl: vmasterNetPnl,
      vmasterOpen: vmasterPositions.length,
      vmasterGross,
      scannerEquity: paperSummary(paperBook).equityUsd,
      scannerStart: paperSummary(paperBook).startingEquityUsd,
      scannerPnl: paperSummary(paperBook).netPnlUsd,
      scannerOpen: paperPositions(paperBook).length,
      scannerGross: paperPositions(paperBook).reduce((sum, pos) => sum + Math.abs(pos.marketValueUsd ?? 0), 0),
    }),
    countdown: {
      targetDate: TARGET_DATE,
      targetLabel: "2027. június 22.",
      daysRemaining: daysUntilBudapest(TARGET_DATE),
    },
    strategies: buildStrategyScorecards({
      vmasterStatus,
      vmasterEquity: vmasterEquityKnown ? vmasterEquity : null,
      vmasterNetPnl,
      vmasterNetPnlPct,
      vmasterMaxDd: vmasterMaxDdSafe,
      vmasterTrades: journal.length,
      vmasterMode: journal.at(-1)?.baaMode ?? "DEFENSIVE",
      vmasterMacro: vmasterState.macro_regime?.dominant_label ?? null,
      hlEquity: liveEquityUsd,
      hlPnl: liveEquityUsd - starting,
      hlPnlPct: ((liveEquityUsd - starting) / starting) * 100,
      hlMaxDd: maxDrawdownPct,
      hlWinRate,
      hlTrades: portfolio.total_trades ?? trades.length,
      hlClosed: ledger.closedTrades.length,
      hlFees: portfolio.cumulative_fees_usd ?? 0,
      hlFunding: portfolio.cumulative_funding_usd ?? 0,
      hlRegime: portfolio.last_regime ?? "—",
      hlLastRun: portfolio.last_run_utc ?? null,
      scannerUniverse: universeLabel,
      scannerTriggered: lastScan.triggered?.length ?? 0,
      scannerPaperEquity: paperSummary(paperBook).equityUsd,
      scannerPaperPnl: paperSummary(paperBook).netPnlUsd,
      scannerPaperPnlPct: paperSummary(paperBook).netPnlPct,
      scannerPaperClosed: paperSummary(paperBook).closedTrades,
      scannerPaperMaxDd: paperMaxDrawdownPct(paperBook),
      scannerLast: scanner.last_scan_utc ?? null,
      scannerTopRatio: topVolRatio,
      scannerRegime: lastScan.btc_regime ?? "—",
    }),
    news: normalizeNews(breakingNews ?? (breakingNewsFallback as BreakingNewsJson), Boolean(breakingNews)),
    tradingAlpha: tradingAlphaRaw
      ? normalizeTradingAlpha(tradingAlphaRaw, true)
      : emptyTradingAlphaFeed(),
    tradeSetups: tradeSetups ? normalizeTradeSetups(tradeSetups, true) : emptyTradeSetupFeed(),
    eventRadar: eventRadarRaw ? normalizeEventRadar(eventRadarRaw) : emptyEventRadar(),
    nightWatch: nightWatchRaw
      ? normalizeNightWatch(nightWatchRaw, Boolean(paperBook?.kill_switch_active))
      : { ...emptyNightWatch(), killSwitchActive: Boolean(paperBook?.kill_switch_active) },
    backtestLedger: backtestLedgerRaw ? normalizeBacktestLedger(backtestLedgerRaw) : emptyBacktestLedger(),
    driftCheck: driftCheckRaw ? normalizeDriftCheck(driftCheckRaw) : emptyDriftCheck(),
    killSwitchActive: Boolean(paperBook?.kill_switch_active) || Boolean(nightWatchRaw && (nightWatchRaw as { kill_switch_active?: boolean }).kill_switch_active),
  };
}

function paperPositions(book: PaperPortfolioJson | null): ScannerPaperPosition[] {
  if (!book || book.paper_trading_only === false) return [];
  return (book.open_positions ?? []).flatMap((pos) => {
    const symbol = String(pos.symbol ?? "").trim();
    const qty = Number(pos.qty);
    const entry = Number(pos.entry);
    if (!symbol || !Number.isFinite(qty) || qty === 0) return [];
    const side: "Long" | "Short" = String(pos.side ?? "").toUpperCase() === "SHORT" ? "Short" : "Long";
    const current = Number.isFinite(pos.current_px) ? Number(pos.current_px) : Number.isFinite(pos.mark_px) ? Number(pos.mark_px) : null;
    const entryPx = Number.isFinite(entry) ? entry : null;
    const signedQty = side === "Short" ? -Math.abs(qty) : Math.abs(qty);
    const unrealized = entryPx !== null && current !== null ? signedQty * (current - entryPx) : null;
    const cost = entryPx !== null ? Math.abs(qty * entryPx) : null;
    return [
      {
        symbol,
        side,
        qty: Math.abs(qty),
        entryPx,
        currentPx: current,
        stopPx: Number.isFinite(pos.stop) ? Number(pos.stop) : null,
        targetPx: Number.isFinite(pos.target) ? Number(pos.target) : null,
        openedAtUtc: pos.opened_at_utc ?? null,
        marketValueUsd: current !== null ? Math.abs(qty) * current : null,
        unrealizedPnlUsd: unrealized,
        unrealizedPnlPct: unrealized !== null && cost && cost > 0 ? (unrealized / cost) * 100 : null,
        assetClass: pos.asset_class ?? null,
      },
    ];
  });
}

function paperClosedTrades(book: PaperPortfolioJson | null): ScannerPaperClosedTrade[] {
  if (!book || book.paper_trading_only === false) return [];
  return (book.closed_trades ?? []).flatMap((trade) => {
    const symbol = String(trade.symbol ?? "").trim();
    if (!symbol) return [];
    const side: "Long" | "Short" = String(trade.side ?? "").toUpperCase() === "SHORT" ? "Short" : "Long";
    const entryPx = Number.isFinite(trade.entry) ? Number(trade.entry) : null;
    const exitPx = Number.isFinite(trade.exit) ? Number(trade.exit) : null;
    const qty = Number.isFinite(trade.qty) ? Math.abs(Number(trade.qty)) : 0;
    const pnlUsd = Number.isFinite(trade.net_pnl_usd) ? Number(trade.net_pnl_usd) : null;
    const pnlPct =
      entryPx !== null && exitPx !== null && entryPx !== 0
        ? ((side === "Short" ? entryPx - exitPx : exitPx - entryPx) / entryPx) * 100
        : null;
    return [
      {
        symbol,
        side,
        qty,
        entryPx,
        exitPx,
        stopPx: Number.isFinite(trade.stop) ? Number(trade.stop) : null,
        targetPx: Number.isFinite(trade.target) ? Number(trade.target) : null,
        openedAtUtc: trade.opened_at_utc ?? null,
        closedAtUtc: trade.closed_at_utc ?? null,
        pnlUsd,
        pnlPct,
        reason: trade.reason ?? "CLOSE",
        assetClass: trade.asset_class ?? null,
      },
    ];
  });
}

function paperFills(book: PaperPortfolioJson | null): ScannerPaperFill[] {
  if (!book || book.paper_trading_only === false) return [];
  const fills: ScannerPaperFill[] = [];
  for (const pos of book.open_positions ?? []) {
    if (!pos.symbol || !Number.isFinite(pos.entry) || !Number.isFinite(pos.qty)) continue;
    fills.push({
      symbol: String(pos.symbol),
      timestampUtc: pos.opened_at_utc ?? null,
      side: String(pos.side ?? "").toUpperCase() === "SHORT" ? "SELL" : "BUY",
      qty: Math.abs(Number(pos.qty)),
      price: Number(pos.entry),
      reason: "OPEN",
    });
  }
  for (const trade of book.closed_trades ?? []) {
    if (!trade.symbol) continue;
    if (Number.isFinite(trade.entry)) {
      fills.push({
        symbol: String(trade.symbol),
        timestampUtc: trade.opened_at_utc ?? null,
        side: String(trade.side ?? "").toUpperCase() === "SHORT" ? "SELL" : "BUY",
        qty: Number.isFinite(trade.qty) ? Math.abs(Number(trade.qty)) : 0,
        price: Number(trade.entry),
        reason: "OPEN",
      });
    }
    if (Number.isFinite(trade.exit)) {
      fills.push({
        symbol: String(trade.symbol),
        timestampUtc: trade.closed_at_utc ?? null,
        side: String(trade.side ?? "").toUpperCase() === "SHORT" ? "BUY" : "SELL",
        qty: Number.isFinite(trade.qty) ? Math.abs(Number(trade.qty)) : 0,
        price: Number(trade.exit),
        reason: trade.reason ?? "CLOSE",
      });
    }
  }
  return fills.sort((a, b) => String(a.timestampUtc ?? "").localeCompare(String(b.timestampUtc ?? "")));
}

function paperMaxDrawdownPct(book: PaperPortfolioJson | null): number | null {
  if (!book || book.paper_trading_only === false || !Number.isFinite(book.equity_usd)) return null;
  const equity = Number(book.equity_usd);
  const history = (book.equity_history ?? [])
    .map((row) => Number(row.equity_usd))
    .filter((value) => Number.isFinite(value) && value > 0);
  const peak = Math.max(Number(book.peak_equity_usd) || 0, equity, ...history, 0);
  if (!(peak > 0)) return null;
  return ((equity - peak) / peak) * 100;
}

function combinedTotals(input: {
  hlEquity: number;
  hlStart: number;
  hlPnl: number;
  hlOpen: number;
  hlGross: number;
  vmasterKnown: boolean;
  vmasterEquity: number | null;
  vmasterStart: number | null;
  vmasterPnl: number | null;
  vmasterOpen: number;
  vmasterGross: number;
  scannerEquity: number | null;
  scannerStart: number | null;
  scannerPnl: number | null;
  scannerOpen: number;
  scannerGross: number;
}): DeskPayload["totals"] {
  let startingEquityUsd = input.hlStart;
  let equityUsd = input.hlEquity;
  let netPnlUsd = input.hlPnl;
  let openPositions = input.hlOpen;
  let grossExposureUsd = input.hlGross;

  if (input.vmasterKnown && input.vmasterEquity !== null && input.vmasterStart !== null && input.vmasterPnl !== null) {
    startingEquityUsd += input.vmasterStart;
    equityUsd += input.vmasterEquity;
    netPnlUsd += input.vmasterPnl;
    openPositions += input.vmasterOpen;
    grossExposureUsd += input.vmasterGross;
  }

  if (input.scannerEquity !== null && input.scannerStart !== null && input.scannerPnl !== null) {
    startingEquityUsd += input.scannerStart;
    equityUsd += input.scannerEquity;
    netPnlUsd += input.scannerPnl;
    openPositions += input.scannerOpen;
    grossExposureUsd += input.scannerGross;
  }

  return {
    openPositions,
    grossExposureUsd,
    strategyCount: 3,
    startingEquityUsd,
    equityUsd,
    netPnlUsd,
  };
}

function paperSummary(book: PaperPortfolioJson | null): DeskPayload["scanner"]["paper"] {
  if (!book || book.paper_trading_only === false || !Number.isFinite(book.equity_usd)) {
    return {
      available: false,
      equityUsd: null,
      cashUsd: null,
      startingEquityUsd: null,
      netPnlUsd: null,
      netPnlPct: null,
      openPositions: 0,
      pendingSignals: 0,
      closedTrades: 0,
      updatedAtUtc: null,
      stopCooldowns: [],
    };
  }
  const equity = Number(book.equity_usd);
  const start = Number.isFinite(book.starting_equity_usd) ? Number(book.starting_equity_usd) : null;
  const pnl = start !== null ? equity - start : null;
  return {
    available: true,
    equityUsd: equity,
    cashUsd: Number.isFinite(book.cash_usd) ? Number(book.cash_usd) : null,
    startingEquityUsd: start,
    netPnlUsd: pnl,
    netPnlPct: start && start !== 0 && pnl !== null ? (pnl / start) * 100 : null,
    openPositions: book.open_positions?.length ?? 0,
    pendingSignals: book.pending_signals?.length ?? 0,
    closedTrades: book.closed_trades?.length ?? 0,
    updatedAtUtc: book.updated_at_utc ?? null,
    stopCooldowns: paperStopCooldowns(book),
  };
}

function paperStopCooldowns(book: PaperPortfolioJson): DeskPayload["scanner"]["paper"]["stopCooldowns"] {
  return (book.stop_cooldowns ?? []).flatMap((row) => {
    const symbol = String(row.symbol ?? "").trim();
    if (!symbol) return [];
    const remaining = Number(row.remaining_minutes);
    return [
      {
        symbol,
        side: row.side ? String(row.side) : null,
        stoppedAtUtc: row.stopped_at_utc ?? null,
        untilUtc: row.until_utc ?? null,
        remainingMinutes: Number.isFinite(remaining) ? remaining : null,
        skipReason: row.skip_reason || "cooldown_after_stop",
        skipDetail: row.skip_detail ?? null,
      },
    ];
  });
}

function buildStrategyScorecards(input: {
  vmasterStatus: string;
  vmasterEquity: number | null;
  vmasterNetPnl: number | null;
  vmasterNetPnlPct: number | null;
  vmasterMaxDd: number | null;
  vmasterTrades: number;
  vmasterMode: string;
  vmasterMacro: string | null;
  hlEquity: number;
  hlPnl: number;
  hlPnlPct: number;
  hlMaxDd: number;
  hlWinRate: number | null;
  hlTrades: number;
  hlClosed: number;
  hlFees: number;
  hlFunding: number;
  hlRegime: string;
  hlLastRun: string | null;
  scannerUniverse: string;
  scannerTriggered: number;
  scannerLast: string | null;
  scannerTopRatio: number | null;
  scannerRegime: string;
  scannerPaperEquity: number | null;
  scannerPaperPnl: number | null;
  scannerPaperPnlPct: number | null;
  scannerPaperClosed: number;
  scannerPaperMaxDd: number | null;
}): StrategyScorecard[] {
  return [
    {
      id: "vmaster",
      name: "V-Master Turbo (Alpaca Paper)",
      status: input.vmasterStatus,
      universe: "12 ETF + 6 kripto",
      equityUsd: input.vmasterEquity,
      netPnlUsd: input.vmasterNetPnl,
      netPnlPct: input.vmasterNetPnlPct,
      maxDrawdownPct: input.vmasterMaxDd,
      winRatePct: null,
      tradeCount: input.vmasterTrades,
      closedTrades: null,
      feesUsd: null,
      fundingUsd: null,
      regime: input.vmasterMacro ?? input.vmasterMode,
      schedule: "H–P 15:45 CET",
      lastRunUtc: null,
    },
    {
      id: "hyperliquid",
      name: "Hyperliquid RS Long/Short",
      status: "Papíron fut",
      universe: "26 kriptó, 3 long és 3 short",
      equityUsd: input.hlEquity,
      netPnlUsd: input.hlPnl,
      netPnlPct: input.hlPnlPct,
      maxDrawdownPct: input.hlMaxDd,
      winRatePct: input.hlWinRate,
      tradeCount: input.hlTrades,
      closedTrades: input.hlClosed,
      feesUsd: input.hlFees,
      fundingUsd: input.hlFunding,
      regime: input.hlRegime,
      schedule: "Napi 01:10 CET",
      lastRunUtc: input.hlLastRun,
    },
    {
      id: "scanner",
      name: "Volume Spike Scanner papírkönyv",
      status: input.scannerPaperEquity !== null ? "Papíron fut" : "Papírkönyv még nincs",
      universe: input.scannerUniverse,
      equityUsd: input.scannerPaperEquity,
      netPnlUsd: input.scannerPaperPnl,
      netPnlPct: input.scannerPaperPnlPct,
      maxDrawdownPct: input.scannerPaperMaxDd,
      winRatePct: null,
      tradeCount: input.scannerTriggered,
      closedTrades: input.scannerPaperClosed,
      feesUsd: null,
      fundingUsd: null,
      regime: input.scannerRegime,
      schedule: "GitHub Actions + 0-token webhook",
      lastRunUtc: input.scannerLast,
    },
  ];
}

export async function loadDesk(force = false): Promise<DeskPayload> {
  const now = Date.now();
  if (!force && cache && now - cache.at < CACHE_TTL_MS) {
    return cache.payload;
  }
  if (!force && inflight) return inflight;
  inflight = buildPayload()
    .then((payload) => {
      cache = { at: Date.now(), payload };
      return payload;
    })
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

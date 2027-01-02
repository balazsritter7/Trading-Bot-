import type {
  DailyRiskStatus,
  SetupGrade,
  TradeJournalBucket,
  TradeJournalEntry,
  TradeJournalFeed,
  TrendLabel,
} from "./types";

export type TradeJournalJson = {
  updated_at_utc?: string;
  paper_trading_only?: boolean;
  source?: string;
  entries?: Array<Record<string, unknown>>;
  stats?: Record<string, unknown>;
  learning?: Record<string, unknown>;
};

export type DailyRiskJson = {
  day_utc?: string;
  day_start_equity?: number;
  daily_pnl_usd?: number;
  daily_pnl_pct?: number;
  daily_stop_pct?: number;
  daily_stop_triggered?: boolean;
  blocked_today_count?: number;
};

function num(value: unknown): number | null {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function asGrade(value: unknown): SetupGrade | null {
  return value === "PASS" || value === "WAIT" || value === "FAIL" ? value : null;
}

function asTrend(value: unknown): TrendLabel | null {
  return value === "UP" || value === "DOWN" || value === "RANGE" || value === "UNKNOWN" ? value : null;
}

function emptyBucket(): TradeJournalBucket {
  return { count: 0, resolved: 0, wins: 0, winRatePct: null, avgR: null, totalR: 0 };
}

function normalizeBucket(raw: unknown): TradeJournalBucket {
  if (!raw || typeof raw !== "object") return emptyBucket();
  const row = raw as Record<string, unknown>;
  return {
    count: num(row.count) ?? 0,
    resolved: num(row.resolved) ?? 0,
    wins: num(row.wins) ?? 0,
    winRatePct: num(row.win_rate_pct),
    avgR: num(row.avg_r),
    totalR: num(row.total_r) ?? 0,
  };
}

function normalizeBucketMap(raw: unknown): Record<string, TradeJournalBucket> {
  if (!raw || typeof raw !== "object") return {};
  const out: Record<string, TradeJournalBucket> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    out[key] = normalizeBucket(value);
  }
  return out;
}

export function emptyDailyRisk(): DailyRiskStatus {
  return {
    available: false,
    dayUtc: null,
    dayStartEquity: null,
    dailyPnlUsd: null,
    dailyPnlPct: null,
    dailyStopPct: -2,
    dailyStopTriggered: false,
    blockedTodayCount: 0,
  };
}

export function normalizeDailyRisk(raw: DailyRiskJson | null | undefined): DailyRiskStatus {
  if (!raw || typeof raw !== "object") return emptyDailyRisk();
  return {
    available: true,
    dayUtc: str(raw.day_utc),
    dayStartEquity: num(raw.day_start_equity),
    dailyPnlUsd: num(raw.daily_pnl_usd),
    dailyPnlPct: num(raw.daily_pnl_pct),
    dailyStopPct: num(raw.daily_stop_pct) ?? -2,
    dailyStopTriggered: Boolean(raw.daily_stop_triggered),
    blockedTodayCount: num(raw.blocked_today_count) ?? 0,
  };
}

export function emptyTradeJournalFeed(): TradeJournalFeed {
  return {
    updatedAtUtc: null,
    live: false,
    paperTradingOnly: true,
    source: "0-token Trade & Skipped-Setup Learning Journal",
    entries: [],
    stats: {
      takenCount: 0,
      skippedCount: 0,
      resolvedCount: 0,
      filterSavedR: 0,
      missedOpportunityR: 0,
      byStatus: {},
      byGrade: {},
      bySkipReason: {},
      byRegime: {},
    },
    learning: {
      helpsHu: "A napló még nem készült el. Számot nem találok ki.",
      hurtsHu: "A napló még nem készült el. Számot nem találok ki.",
      nextHu: "A következő 15 perces futás után itt jelennek meg a tanulságok.",
      sampleNoteHu: "Eddig 0 lezárt / feloldott setup gyűlt össze.",
      resolvedCount: 0,
    },
  };
}

function normalizeEntry(raw: Record<string, unknown>): TradeJournalEntry | null {
  const symbol = str(raw.symbol);
  const id = str(raw.id) ?? (symbol ? `${symbol}-${str(raw.timestamp_utc) ?? "journal"}` : null);
  if (!symbol || !id) return null;
  const status = raw.status === "SKIPPED" ? "SKIPPED" : "TAKEN";
  return {
    id,
    timestampUtc: str(raw.timestamp_utc),
    symbol,
    assetClass: str(raw.asset_class) ?? "crypto",
    direction: str(raw.direction) ?? "LONG",
    grade: asGrade(raw.grade),
    dailyTrend: asTrend(raw.daily_trend),
    h4Trend: asTrend(raw.h4_trend),
    inMidRange: typeof raw.in_mid_range === "boolean" ? raw.in_mid_range : null,
    skipReason: str(raw.skip_reason),
    status,
    outcome: str(raw.outcome),
    rMultiple: num(raw.r_multiple),
    hypotheticalR: num(raw.hypothetical_r),
    entry: num(raw.entry),
    stop: num(raw.stop),
    tp1: num(raw.tp1),
    tp2: num(raw.tp2),
    barTimeUtc: str(raw.bar_time_utc),
  };
}

export function normalizeTradeJournal(raw: TradeJournalJson | null, live: boolean): TradeJournalFeed {
  if (!raw) return emptyTradeJournalFeed();
  const stats = raw.stats ?? {};
  const learning = raw.learning ?? {};
  const entries = (raw.entries ?? []).flatMap((row) => {
    const entry = normalizeEntry(row);
    return entry ? [entry] : [];
  });
  return {
    updatedAtUtc: raw.updated_at_utc ?? null,
    live,
    paperTradingOnly: raw.paper_trading_only !== false,
    source: raw.source ?? "0-token Trade & Skipped-Setup Learning Journal",
    entries,
    stats: {
      takenCount: num(stats.taken_count) ?? entries.filter((row) => row.status === "TAKEN").length,
      skippedCount: num(stats.skipped_count) ?? entries.filter((row) => row.status === "SKIPPED").length,
      resolvedCount: num(stats.resolved_count) ?? 0,
      filterSavedR: num(stats.filter_saved_r) ?? 0,
      missedOpportunityR: num(stats.missed_opportunity_r) ?? 0,
      byStatus: normalizeBucketMap(stats.by_status),
      byGrade: normalizeBucketMap(stats.by_grade),
      bySkipReason: normalizeBucketMap(stats.by_skip_reason),
      byRegime: normalizeBucketMap(stats.by_regime),
    },
    learning: {
      helpsHu: str(learning.helps_hu) ?? emptyTradeJournalFeed().learning.helpsHu,
      hurtsHu: str(learning.hurts_hu) ?? emptyTradeJournalFeed().learning.hurtsHu,
      nextHu: str(learning.next_hu) ?? emptyTradeJournalFeed().learning.nextHu,
      sampleNoteHu: str(learning.sample_note_hu) ?? emptyTradeJournalFeed().learning.sampleNoteHu,
      resolvedCount: num(learning.resolved_count) ?? 0,
    },
  };
}

export type HyrotraderReadinessJson = {
  status?: string;
  profile?: string;
  starting_equity_usd?: number;
  equity_usd?: number;
  cumulative_return_pct?: number;
  phase1_target_pct?: number;
  phase2_target_pct?: number;
  phase1_progress_pct?: number;
  phase2_progress_pct?: number;
  worst_daily_dd_pct?: number;
  daily_dd_limit_pct?: number;
  core_daily_dd_limit_pct?: number;
  worst_static_dd_pct?: number;
  static_dd_limit_pct?: number;
  trading_days?: number;
  min_trading_days?: number;
  open_notional_usd?: number;
  notional_cap_usd?: number;
  notional_multiplier?: number;
  notes?: string[];
};

export function emptyHyrotraderReadiness(): import("./types").HyrotraderReadiness {
  return {
    available: false,
    status: null,
    profile: "HyroTrader Two-Step",
    startingEquityUsd: null,
    equityUsd: null,
    cumulativeReturnPct: null,
    phase1TargetPct: 10,
    phase2TargetPct: 5,
    phase1ProgressPct: null,
    phase2ProgressPct: null,
    worstDailyDdPct: null,
    dailyDdLimitPct: 5,
    coreDailyDdLimitPct: 3,
    worstStaticDdPct: null,
    staticDdLimitPct: 10,
    tradingDays: null,
    minTradingDays: 4,
    openNotionalUsd: null,
    notionalCapUsd: null,
    notionalMultiplier: null,
    notes: [],
  };
}

export function normalizeHyrotraderReadiness(raw: HyrotraderReadinessJson | Record<string, unknown> | null | undefined): import("./types").HyrotraderReadiness {
  if (!raw || typeof raw !== "object") return emptyHyrotraderReadiness();
  const status = raw.status === "PASS" || raw.status === "FIGYELEM" || raw.status === "BREACH" ? raw.status : null;
  return {
    available: status !== null || num(raw.equity_usd) !== null,
    status,
    profile: str(raw.profile) ?? "HyroTrader Two-Step",
    startingEquityUsd: num(raw.starting_equity_usd),
    equityUsd: num(raw.equity_usd),
    cumulativeReturnPct: num(raw.cumulative_return_pct),
    phase1TargetPct: num(raw.phase1_target_pct) ?? 10,
    phase2TargetPct: num(raw.phase2_target_pct) ?? 5,
    phase1ProgressPct: num(raw.phase1_progress_pct),
    phase2ProgressPct: num(raw.phase2_progress_pct),
    worstDailyDdPct: num(raw.worst_daily_dd_pct),
    dailyDdLimitPct: num(raw.daily_dd_limit_pct) ?? 5,
    coreDailyDdLimitPct: num(raw.core_daily_dd_limit_pct) ?? 3,
    worstStaticDdPct: num(raw.worst_static_dd_pct),
    staticDdLimitPct: num(raw.static_dd_limit_pct) ?? 10,
    tradingDays: num(raw.trading_days),
    minTradingDays: num(raw.min_trading_days) ?? 4,
    openNotionalUsd: num(raw.open_notional_usd),
    notionalCapUsd: num(raw.notional_cap_usd),
    notionalMultiplier: num(raw.notional_multiplier),
    notes: Array.isArray(raw.notes) ? raw.notes.map(String) : [],
  };
}

export function skipReasonLabelHu(reason: string | null): string {
  if (!reason) return "—";
  if (reason === "WAIT") return "WAIT — várakozás";
  if (reason === "FAIL") return "FAIL — kihagyva";
  if (reason === "DAILY_STOP") return "Napi -2% stop";
  if (reason === "MAX_POSITIONS") return "Max. pozíció";
  if (reason === "COOLDOWN") return "Cooldown";
  if (reason === "cooldown_after_stop") return "Stop utáni cooldown";
  if (reason === "MAX_EXPOSURE_2X") return "2,0× kitettségi plafon";
  if (reason === "KILL_SWITCH") return "KILL kapcsoló";
  return reason;
}

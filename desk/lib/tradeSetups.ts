import type {
  TradeSetup,
  TradeSetupBadge,
  TradeSetupDirection,
  TradeSetupFeed,
  TradeSetupFilter,
  TradeSetupKind,
  TradeSetupStatus,
  TradeSetupSummary,
  SetupGrade,
  TrendLabel,
} from "./types";

const STATUSES = new Set<TradeSetupStatus>(["WAITING_ENTRY", "ACTIVE", "TP1_HIT", "TP2_HIT", "STOPPED", "EXPIRED"]);
const BADGES = new Set<TradeSetupBadge>(["oil", "gold", "silver", "platinum", "copper", "natgas", "crypto", "stock"]);
const COMMODITY_BADGES = new Set<TradeSetupBadge>(["oil", "gold", "silver", "platinum", "copper", "natgas"]);
const OPEN = new Set<TradeSetupStatus>(["WAITING_ENTRY", "ACTIVE"]);
const BLOCKED_HOSTS = new Set(["localhost", "127.0.0.1", "0.0.0.0", "::1"]);

function safeSetupUrl(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "https:") return null;
    if (parsed.username || parsed.password) return null;
    const host = parsed.hostname.toLowerCase();
    if (!host || BLOCKED_HOSTS.has(host) || host.endsWith(".local") || host.endsWith(".internal")) {
      return null;
    }
    if (!host.includes(".")) return null;
    if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

export type TradeSetupsJson = {
  updated_at_utc?: string;
  paper_trading_only?: boolean;
  source?: string;
  summary?: {
    active_count?: number;
    catalyst_count?: number;
    wins_2r?: number;
    wins_3r?: number;
    losses?: number;
    expired?: number;
    closed_count?: number;
    net_r?: number;
    win_rate_pct?: number | null;
  };
  setups?: Array<Record<string, unknown>>;
};

function num(value: unknown): number | null {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function asTrend(value: unknown): TrendLabel | null {
  return value === "UP" || value === "DOWN" || value === "RANGE" || value === "UNKNOWN" ? value : null;
}

export function gradeLabelHu(grade: SetupGrade | null): string {
  if (grade === "PASS") return "PASS";
  if (grade === "WAIT") return "WAIT";
  if (grade === "FAIL") return "FAIL";
  return "NINCS OSZTÁLY";
}

export function emptyTradeSetupFeed(): TradeSetupFeed {
  return {
    updatedAtUtc: null,
    live: false,
    paperTradingOnly: true,
    source: "0-token News + Volume Trade Setup Engine",
    summary: {
      activeCount: 0,
      catalystCount: 0,
      wins2r: 0,
      wins3r: 0,
      losses: 0,
      expired: 0,
      closedCount: 0,
      netR: 0,
      winRatePct: null,
    },
    setups: [],
  };
}

function normalizeSummary(raw: TradeSetupsJson["summary"], setups: TradeSetup[]): TradeSetupSummary {
  const active = setups.filter((row) => OPEN.has(row.status));
  const wins2r = setups.filter((row) => row.status === "TP1_HIT").length;
  const wins3r = setups.filter((row) => row.status === "TP2_HIT").length;
  const losses = setups.filter((row) => row.status === "STOPPED").length;
  const decided = wins2r + wins3r + losses;
  return {
    activeCount: raw?.active_count ?? active.length,
    catalystCount: raw?.catalyst_count ?? active.filter((row) => row.kind === "catalyst").length,
    wins2r: raw?.wins_2r ?? wins2r,
    wins3r: raw?.wins_3r ?? wins3r,
    losses: raw?.losses ?? losses,
    expired: raw?.expired ?? setups.filter((row) => row.status === "EXPIRED").length,
    closedCount: raw?.closed_count ?? setups.filter((row) => !OPEN.has(row.status)).length,
    netR: raw?.net_r ?? 0,
    winRatePct: raw?.win_rate_pct ?? (decided ? ((wins2r + wins3r) / decided) * 100 : null),
  };
}

function normalizeSetup(raw: Record<string, unknown>): TradeSetup | null {
  const symbol = str(raw.symbol);
  const id = str(raw.id) ?? (symbol ? `${symbol}-${str(raw.created_at_utc) ?? "setup"}` : null);
  if (!symbol || !id) return null;
  const status = STATUSES.has(raw.status as TradeSetupStatus) ? (raw.status as TradeSetupStatus) : "WAITING_ENTRY";
  const direction: TradeSetupDirection = raw.direction === "SHORT" ? "SHORT" : "LONG";
  const kind: TradeSetupKind = raw.kind === "catalyst" ? "catalyst" : "volume_only";
  const badge = BADGES.has(raw.asset_badge as TradeSetupBadge) ? (raw.asset_badge as TradeSetupBadge) : raw.asset_class === "crypto" ? "crypto" : "stock";
  const catalystRaw = raw.catalyst && typeof raw.catalyst === "object" ? (raw.catalyst as Record<string, unknown>) : null;
  return {
    id,
    symbol,
    assetClass: str(raw.asset_class) ?? (badge === "crypto" ? "crypto" : "stock"),
    assetBadge: badge,
    direction,
    kind,
    status,
    createdAtUtc: str(raw.created_at_utc),
    updatedAtUtc: str(raw.updated_at_utc),
    expiresAtUtc: str(raw.expires_at_utc),
    barTimeUtc: str(raw.bar_time_utc),
    filledAtUtc: str(raw.filled_at_utc),
    fillPrice: num(raw.fill_price),
    closedAtUtc: str(raw.closed_at_utc),
    spikeClose: num(raw.spike_close),
    atr: num(raw.atr),
    volRatio: num(raw.vol_ratio),
    barReturnPct: num(raw.bar_return_pct),
    entry: num(raw.entry),
    stopLoss: num(raw.stop_loss),
    tp1: num(raw.tp1),
    tp2: num(raw.tp2),
    riskPct: num(raw.risk_pct),
    tp1Pct: num(raw.tp1_pct),
    tp2Pct: num(raw.tp2_pct),
    invalidationNoteHu: str(raw.invalidation_note_hu) ?? "",
    currentPrice: num(raw.current_price),
    unrealizedR: num(raw.unrealized_r),
    realizedR: num(raw.realized_r),
    grade: raw.grade === "PASS" || raw.grade === "WAIT" || raw.grade === "FAIL" ? (raw.grade as SetupGrade) : null,
    dailyTrend: asTrend(raw.daily_trend),
    h4Trend: asTrend(raw.h4_trend),
    inMidRange: typeof raw.in_mid_range === "boolean" ? raw.in_mid_range : null,
    gradeReasons: Array.isArray(raw.grade_reasons) ? raw.grade_reasons.map(String) : [],
    regime: str(raw.regime),
    catalyst: catalystRaw
      ? {
          id: str(catalystRaw.id),
          titleHu: str(catalystRaw.title_hu) ?? "",
          sourceHandle: str(catalystRaw.source_handle) ?? "—",
          url: safeSetupUrl(str(catalystRaw.url) ?? undefined),
          timestampUtc: str(catalystRaw.timestamp_utc),
          match: str(catalystRaw.match),
        }
      : null,
  };
}

export function normalizeTradeSetups(raw: TradeSetupsJson | null, live: boolean): TradeSetupFeed {
  if (!raw) return emptyTradeSetupFeed();
  const setups = (raw.setups ?? []).flatMap((row) => {
    const setup = normalizeSetup(row);
    return setup ? [setup] : [];
  });
  return {
    updatedAtUtc: raw.updated_at_utc ?? null,
    live,
    paperTradingOnly: raw.paper_trading_only !== false,
    source: raw.source ?? "0-token News + Volume Trade Setup Engine",
    summary: normalizeSummary(raw.summary, setups),
    setups,
  };
}

export function filterTradeSetups(setups: TradeSetup[], filter: TradeSetupFilter): TradeSetup[] {
  if (filter === "all") return setups;
  if (filter === "catalyst") return setups.filter((row) => row.kind === "catalyst");
  if (filter === "commodity") return setups.filter((row) => COMMODITY_BADGES.has(row.assetBadge));
  if (filter === "crypto") return setups.filter((row) => row.assetBadge === "crypto" || row.assetClass === "crypto");
  if (filter === "stock") return setups.filter((row) => row.assetClass === "stock" && !COMMODITY_BADGES.has(row.assetBadge));
  return setups.filter((row) => OPEN.has(row.status));
}

export function statusLabelHu(status: TradeSetupStatus): string {
  if (status === "WAITING_ENTRY") return "BELÉPŐRE VÁR";
  if (status === "ACTIVE") return "AKTÍV";
  if (status === "TP1_HIT") return "TP1 +2R";
  if (status === "TP2_HIT") return "TP2 +3R";
  if (status === "STOPPED") return "STOP -1R";
  return "LEJÁRT";
}

export function badgeLabelHu(badge: TradeSetupBadge): string {
  if (badge === "oil") return "Olaj";
  if (badge === "gold") return "Arany";
  if (badge === "silver") return "Ezüst";
  if (badge === "platinum") return "Platina";
  if (badge === "copper") return "Réz";
  if (badge === "natgas") return "Földgáz";
  if (badge === "crypto") return "Kriptó";
  return "Részvény";
}

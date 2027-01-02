export type Side = "Long" | "Short";

export type HlPosition = {
  symbol: string;
  qty: number;
  side: Side;
  avgEntryPx: number;
  livePx: number;
  priceSource: "live" | "saved";
  valueUsd: number;
  notionalUsd: number;
  unrealizedPnlUsd: number;
  unrealizedPnlPct: number;
};

export type HlTrade = {
  timestampUtc: string;
  rebalanceDateUtc: string;
  coin: string;
  side: string;
  qty: number;
  fillPx: number;
  midPx: number;
  spreadBps: number;
  slippageBps: number;
  notionalUsd: number;
  feeUsd: number;
  realizedPnlUsd: number;
  reason: string;
};

export type EquityPoint = {
  timestampUtc: string;
  equityUsd: number;
  returnPct: number;
  drawdownPct: number;
  regime: string;
};

export type VmasterOrder = {
  timestamp: string;
  baaMode: string;
  side: string;
  symbol: string;
  qty: number;
  estPx: number;
  notional: number;
  orderId: string;
};

export type VmasterPosition = {
  symbol: string;
  qty: number;
  avgEntryPx: number | null;
  livePx: number | null;
  marketValueUsd: number | null;
  unrealizedPnlUsd: number | null;
  unrealizedPnlPct: number | null;
  side: string;
};

export type ScannerPaperPosition = {
  symbol: string;
  side: Side;
  qty: number;
  entryPx: number | null;
  currentPx: number | null;
  stopPx: number | null;
  targetPx: number | null;
  openedAtUtc: string | null;
  marketValueUsd: number | null;
  unrealizedPnlUsd: number | null;
  unrealizedPnlPct: number | null;
  assetClass: string | null;
};

export type ScannerPaperFill = {
  symbol: string;
  timestampUtc: string | null;
  side: string;
  qty: number;
  price: number;
  reason: string;
};

export type ScannerPaperClosedTrade = {
  symbol: string;
  side: Side;
  qty: number;
  entryPx: number | null;
  exitPx: number | null;
  stopPx: number | null;
  targetPx: number | null;
  openedAtUtc: string | null;
  closedAtUtc: string | null;
  pnlUsd: number | null;
  pnlPct: number | null;
  reason: string;
  assetClass: string | null;
};

export type ScannerStopCooldown = {
  symbol: string;
  side: string | null;
  stoppedAtUtc: string | null;
  untilUtc: string | null;
  remainingMinutes: number | null;
  skipReason: string;
  skipDetail: string | null;
};

export type ScannerMover = {
  symbol: string;
  assetClass: string;
  volRatio: number;
  barReturnPct: number;
};

export type SetupGrade = "PASS" | "WAIT" | "FAIL";
export type TrendLabel = "UP" | "DOWN" | "RANGE" | "UNKNOWN";

export type RegimeGrade = {
  grade: SetupGrade | null;
  dailyTrend: TrendLabel | null;
  h4Trend: TrendLabel | null;
  inMidRange: boolean | null;
  gradeReasons: string[];
  regime: string | null;
};

export type ScannerSpike = {
  symbol: string;
  assetClass: string;
  direction: string | null;
  volRatio: number | null;
  barReturnPct: number | null;
  price: number | null;
  entry: number | null;
  stop: number | null;
  target: number | null;
  barTimeUtc: string | null;
  alertedAtUtc: string | null;
  grade: SetupGrade | null;
  dailyTrend: TrendLabel | null;
  h4Trend: TrendLabel | null;
  inMidRange: boolean | null;
  gradeReasons: string[];
  regime: string | null;
};

export type ScannerAlert = {
  symbol: string;
  alertedAtUtc: string | null;
  volRatio: number | null;
  barTimeUtc: string | null;
  direction: string | null;
  price: number | null;
  barReturnPct: number | null;
  entry: number | null;
  stop: number | null;
  target: number | null;
  assetClass: string | null;
};

export type PositionHealthItem = {
  symbol: string;
  side: string;
  markPx: number | null;
  adverse1hPct: number | null;
  unrealizedPnlPct: number | null;
  volRatio: number | null;
  status: string;
  reasons: string[];
};

export type PositionHealth = {
  checkedAtUtc: string | null;
  status: string;
  openPositions: number;
  label: string;
  positions: PositionHealthItem[];
  triggered: string[];
};

export type StrategyScorecard = {
  id: "vmaster" | "hyperliquid" | "scanner";
  name: string;
  status: string;
  universe: string;
  equityUsd: number | null;
  netPnlUsd: number | null;
  netPnlPct: number | null;
  maxDrawdownPct: number | null;
  winRatePct: number | null;
  tradeCount: number | null;
  closedTrades: number | null;
  feesUsd: number | null;
  fundingUsd: number | null;
  regime: string;
  schedule: string;
  lastRunUtc: string | null;
};

export type DeskPayload = {
  fetchedAtUtc: string;
  cacheTtlSec: number;
  warnings: string[];
  regime: {
    label: "RISK-ON" | "RISK-OFF" | "ISMERETLEN";
    detail: string;
    btcVsSma20Pct: number | null;
    btcPx: number | null;
    botDecision: string;
    botDecisionAtUtc: string | null;
    instantBtc: string;
    instantBtcAtUtc: string | null;
    appliedMacroMultiplier: number | null;
  };
  goLiveStatus: string;
  hyperliquid: {
    strategy: string;
    lastRunUtc: string | null;
    lastRebalanceDateUtc: string | null;
    startingCapitalUsd: number;
    cashUsd: number;
    liveEquityUsd: number;
    savedEquityUsd: number;
    peakEquityUsd: number;
    maxDrawdownPct: number;
    realizedPnlUsd: number;
    unrealizedPnlUsd: number;
    totalPnlUsd: number;
    totalPnlPct: number;
    feesUsd: number;
    fundingUsd: number;
    tradeCount: number;
    volumeUsd: number;
    pricesLive: boolean;
    freshPriceCount: number;
    savedPriceCount: number;
    apiFetchedAtUtc: string | null;
    marketObservedAtUtc: string | null;
    positions: HlPosition[];
    equityCurve: EquityPoint[];
    trades: HlTrade[];
    grossExposureUsd: number;
    netExposureUsd: number;
    winRatePct: number | null;
    closedTrades: number;
    closedTradeNote: string;
    executionCount: number;
    partialReductions: number;
    fundingComplete: boolean;
    concentrationNote: string | null;
    stressPnlUsd: number | null;
    stressPnlPct: number | null;
  };
  vmaster: {
    liveAlpaca: boolean;
    alpacaOptional: boolean;
    status: string;
    equityUsd: number | null;
    cashUsd: number | null;
    buyingPowerUsd: number | null;
    lastEquityUsd: number | null;
    mode: string;
    positions: VmasterPosition[];
    journal: VmasterOrder[];
    dashboardUrl: string;
    sourceNote: string;
    startingEquityUsd: number | null;
    netPnlUsd: number | null;
    netPnlPct: number | null;
    maxDrawdownPct: number | null;
    winRatePct: number | null;
    tradeCount: number;
    equityCurve: EquityPoint[];
    equitySource: string;
    reconciliationStatus: string;
    breakpointNote: string | null;
  };
  scanner: {
    lastScanUtc: string | null;
    measurementStatus: string;
    cryptoEvaluated: number;
    stocksEvaluated: number;
    stocksStatus: string;
    triggeredCount: number;
    spikes: ScannerSpike[];
    currentSpikes: ScannerAlert[];
    historyAlerts: ScannerAlert[];
    top5: ScannerMover[];
    topMovers: ScannerMover[];
    universeLabel: string;
    universeCrypto: number | null;
    universeStocks: number | null;
    topVolRatio: number | null;
    alerts: ScannerAlert[];
    positionHealth: PositionHealth | null;
    thresholds: {
      cryptoRatio: number;
      cryptoAbsRetPct: number;
      stockRatio: number;
      stockAbsRetPct: number;
    };
    schedule: {
      hyperliquid: string;
      vmaster: string;
      scanner: string;
    };
    paper: {
      available: boolean;
      equityUsd: number | null;
      cashUsd: number | null;
      startingEquityUsd: number | null;
      netPnlUsd: number | null;
      netPnlPct: number | null;
      openPositions: number;
      pendingSignals: number;
      closedTrades: number;
      updatedAtUtc: string | null;
      stopCooldowns: ScannerStopCooldown[];
    };
    paperPositions: ScannerPaperPosition[];
    paperFills: ScannerPaperFill[];
    paperClosedTrades: ScannerPaperClosedTrade[];
    paperEquityCurve: EquityPoint[];
    dailyRisk: DailyRiskStatus;
    tradeJournal: TradeJournalFeed;
    hyrotraderReadiness: HyrotraderReadiness;
  };
  totals: {
    openPositions: number;
    grossExposureUsd: number;
    strategyCount: number;
    startingEquityUsd: number;
    equityUsd: number | null;
    netPnlUsd: number | null;
  };
  countdown: {
    targetDate: string;
    targetLabel: string;
    daysRemaining: number;
  };
  strategies: StrategyScorecard[];
  news: BreakingNewsFeed;
  tradingAlpha: TradingAlphaFeed;
  tradeSetups: TradeSetupFeed;
  eventRadar: EventRadarFeed;
  nightWatch: NightWatchFeed;
  backtestLedger: BacktestLedgerFeed;
  driftCheck: DriftCheckFeed;
  killSwitchActive: boolean;
};

export type TradeSetupKind = "catalyst" | "volume_only";
export type TradeSetupStatus = "WAITING_ENTRY" | "ACTIVE" | "TP1_HIT" | "TP2_HIT" | "STOPPED" | "EXPIRED";
export type TradeSetupDirection = "LONG" | "SHORT";
export type TradeSetupBadge = "oil" | "gold" | "silver" | "platinum" | "copper" | "natgas" | "crypto" | "stock";
export type TradeSetupFilter = "all" | "catalyst" | "commodity" | "crypto" | "stock" | "active";

export type TradeSetupCatalyst = {
  id: string | null;
  titleHu: string;
  sourceHandle: string;
  url: string | null;
  timestampUtc: string | null;
  match: string | null;
};

export type TradeSetup = {
  id: string;
  symbol: string;
  assetClass: string;
  assetBadge: TradeSetupBadge;
  direction: TradeSetupDirection;
  kind: TradeSetupKind;
  status: TradeSetupStatus;
  createdAtUtc: string | null;
  updatedAtUtc: string | null;
  expiresAtUtc: string | null;
  barTimeUtc: string | null;
  filledAtUtc: string | null;
  fillPrice: number | null;
  closedAtUtc: string | null;
  spikeClose: number | null;
  atr: number | null;
  volRatio: number | null;
  barReturnPct: number | null;
  entry: number | null;
  stopLoss: number | null;
  tp1: number | null;
  tp2: number | null;
  riskPct: number | null;
  tp1Pct: number | null;
  tp2Pct: number | null;
  invalidationNoteHu: string;
  currentPrice: number | null;
  unrealizedR: number | null;
  realizedR: number | null;
  catalyst: TradeSetupCatalyst | null;
  grade: SetupGrade | null;
  dailyTrend: TrendLabel | null;
  h4Trend: TrendLabel | null;
  inMidRange: boolean | null;
  gradeReasons: string[];
  regime: string | null;
};

export type TradeSetupSummary = {
  activeCount: number;
  catalystCount: number;
  wins2r: number;
  wins3r: number;
  losses: number;
  expired: number;
  closedCount: number;
  netR: number;
  winRatePct: number | null;
};

export type TradeSetupFeed = {
  updatedAtUtc: string | null;
  live: boolean;
  paperTradingOnly: boolean;
  source: string;
  summary: TradeSetupSummary;
  setups: TradeSetup[];
};

export type NewsCategory = "hack" | "macro" | "whale";
export type NewsSeverity = "critical" | "high" | "medium";

export type BreakingNewsItem = {
  id: string;
  timestampUtc: string;
  sourceHandle: string;
  category: NewsCategory;
  severity: NewsSeverity;
  titleHu: string;
  summaryHu: string;
  rawText: string;
  tickers: string[];
  url: string | null;
  volumeReactionNote: string;
};

export type BreakingNewsFeed = {
  updatedAtUtc: string | null;
  source: string;
  live: boolean;
  stale: boolean;
  items: BreakingNewsItem[];
};

export type TradingAlphaCategory = "makro" | "kripto" | "nyersanyag" | "quant_ai";
export type TradingAlphaSourceType = "x" | "rss";

export type TradingAlphaHandle = {
  handle: string;
  category: TradingAlphaCategory;
  categoryHu: string;
  author: string;
};

export type TradingAlphaItem = {
  id: string;
  timestampUtc: string;
  author: string;
  handle: string;
  category: TradingAlphaCategory;
  categoryHu: string;
  title: string;
  summary: string;
  url: string | null;
  sourceType: TradingAlphaSourceType;
  sourceLabel: string;
};

export type TradingAlphaFeed = {
  updatedAtUtc: string | null;
  source: string;
  listUrl: string;
  live: boolean;
  stale: boolean;
  handles: TradingAlphaHandle[];
  items: TradingAlphaItem[];
};

export type HyrotraderStatus = "PASS" | "FIGYELEM" | "BREACH";

export type HyrotraderReadiness = {
  available: boolean;
  status: HyrotraderStatus | null;
  profile: string;
  startingEquityUsd: number | null;
  equityUsd: number | null;
  cumulativeReturnPct: number | null;
  phase1TargetPct: number;
  phase2TargetPct: number;
  phase1ProgressPct: number | null;
  phase2ProgressPct: number | null;
  worstDailyDdPct: number | null;
  dailyDdLimitPct: number;
  coreDailyDdLimitPct: number;
  worstStaticDdPct: number | null;
  staticDdLimitPct: number;
  tradingDays: number | null;
  minTradingDays: number;
  openNotionalUsd: number | null;
  notionalCapUsd: number | null;
  notionalMultiplier: number | null;
  notes: string[];
};

export type DailyRiskStatus = {
  available: boolean;
  dayUtc: string | null;
  dayStartEquity: number | null;
  dailyPnlUsd: number | null;
  dailyPnlPct: number | null;
  dailyStopPct: number;
  dailyStopTriggered: boolean;
  blockedTodayCount: number;
};

export type TradeJournalBucket = {
  count: number;
  resolved: number;
  wins: number;
  winRatePct: number | null;
  avgR: number | null;
  totalR: number;
};

export type TradeJournalEntry = {
  id: string;
  timestampUtc: string | null;
  symbol: string;
  assetClass: string;
  direction: string;
  grade: SetupGrade | null;
  dailyTrend: TrendLabel | null;
  h4Trend: TrendLabel | null;
  inMidRange: boolean | null;
  skipReason: string | null;
  status: "TAKEN" | "SKIPPED";
  outcome: string | null;
  rMultiple: number | null;
  hypotheticalR: number | null;
  entry: number | null;
  stop: number | null;
  tp1: number | null;
  tp2: number | null;
  barTimeUtc: string | null;
};

export type EventRadarExposure = "HIGH" | "MEDIUM" | "LOW";
export type EventRadarPlan = "HOLD" | "TRIM" | "PAUSE_NEW_ENTRIES";

export type EventRadarEvent = {
  id: string;
  kind: string;
  title: string;
  date: string | null;
  releaseAtUtc: string | null;
  unconfirmed: boolean;
  hoursUntil: number | null;
  within24h: boolean;
  within7d: boolean;
  source: string | null;
};

export type EventRadarFeed = {
  available: boolean;
  updatedAtUtc: string | null;
  calendarSource: string | null;
  exposure: EventRadarExposure | null;
  plan: EventRadarPlan | null;
  planNoteHu: string | null;
  within24h: boolean;
  hoursToNext: number | null;
  upcomingEvents: EventRadarEvent[];
  nextEvents: EventRadarEvent[];
  openPositionCount: number;
  relevantPositionCount: number;
};

export type NightWatchStatus = "OK" | "WARNING" | "CRITICAL";

export type NightWatchAlert = {
  code: string;
  severity: string;
  message: string;
  messageHu: string;
};

export type NightWatchFeed = {
  available: boolean;
  updatedAtUtc: string | null;
  status: NightWatchStatus | null;
  killSwitchActive: boolean;
  alerts: NightWatchAlert[];
  dailyPnlPct: number | null;
};

export type BacktestAttackerGate = {
  passed: boolean | null;
  totalReturn: number | null;
  sharpe: number | null;
};

export type BacktestShiftedWindow = {
  dropFraction: number | null;
  totalReturn: number | null;
  sharpe: number | null;
  passed: boolean | null;
};

export type BacktestAttacker = {
  dropTop5Trades: BacktestAttackerGate | null;
  delayedEntry1Bar: BacktestAttackerGate | null;
  shiftedStartDate: {
    passed: boolean | null;
    windows: BacktestShiftedWindow[];
  } | null;
};

export type BacktestLedgerEntry = {
  evaluatedAtUtc: string | null;
  strategyId: string;
  version: string;
  verdict: "PASS" | "KILL";
  failedGates: string[];
  trades: number | null;
  tStat: number | null;
  sharpe: number | null;
  oosSharpe: number | null;
  oosReturnPct: number | null;
  attacker: BacktestAttacker | null;
};

export type BacktestLedgerFeed = {
  available: boolean;
  updatedAtUtc: string | null;
  entries: BacktestLedgerEntry[];
  totalTrials: number | null;
  adjustedTStatHurdle: number | null;
};

export type DriftStatus = "OK" | "WATCH" | "RETIRE";

export type DriftStrategy = {
  id: "scanner" | "hyperliquid" | "vmaster";
  name: string;
  status: DriftStatus;
  sampleLabel: string | null;
  reasonHu: string;
  equityUsd: number | null;
  drawdownPct: number | null;
  closedTrades: number | null;
  profitFactor: number | null;
  expectancyUsd: number | null;
};

export type DriftCheckFeed = {
  available: boolean;
  updatedAtUtc: string | null;
  overallStatus: DriftStatus | null;
  strategies: DriftStrategy[];
};

export type TradeJournalFeed = {
  updatedAtUtc: string | null;
  live: boolean;
  paperTradingOnly: boolean;
  source: string;
  entries: TradeJournalEntry[];
  stats: {
    takenCount: number;
    skippedCount: number;
    resolvedCount: number;
    filterSavedR: number;
    missedOpportunityR: number;
    byStatus: Record<string, TradeJournalBucket>;
    byGrade: Record<string, TradeJournalBucket>;
    bySkipReason: Record<string, TradeJournalBucket>;
    byRegime: Record<string, TradeJournalBucket>;
  };
  learning: {
    helpsHu: string;
    hurtsHu: string;
    nextHu: string;
    sampleNoteHu: string;
    resolvedCount: number;
  };
};

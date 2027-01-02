"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { BrandMark } from "@/components/BrandMark";
import { EquityChart } from "@/components/EquityChart";
import { GoLivePanel, GoLiveProgress } from "@/components/GoLivePanel";
import { MacroCalendarPanel } from "@/components/MacroCalendarPanel";
import { MacroChart } from "@/components/MacroChart";
import { MobileNav } from "@/components/MobileNav";
import { LatestNewsStrip, NewsFeed } from "@/components/NewsFeed";
import { PositionDetail } from "@/components/PositionDetail";
import { MoverCards, SpikeCard } from "@/components/ScanCards";
import { TradeSetupsPanel } from "@/components/TradeSetupsPanel";
import { DailyRiskBanner, HyrotraderReadinessCard, TradeJournalPanel } from "@/components/TradeJournalPanel";
import { NightWatchBanner } from "@/components/NightWatchBanner";
import { EventRadarCard } from "@/components/EventRadarCard";
import { BacktestLedgerPanel } from "@/components/BacktestLedgerPanel";
import { DriftCheckStrip } from "@/components/DriftCheckStrip";
import { LivePnlPill } from "@/components/LivePnlPill";
import { StrategyCards } from "@/components/StrategyCards";
import { nightWatchNeedsAttention } from "@/lib/deskModules";
import {
  formatBudapest,
  formatBudapestClock,
  formatBudapestDate,
  formatNumber,
  formatPct,
  formatPctPlain,
  formatQty,
  formatRatio,
  formatUsd,
  formatUsdCompact,
  pnlClass,
} from "@/lib/format";
import { buildGoLiveReport } from "@/lib/goLive";
import { countdownLabel, upcomingMacroEvents } from "@/lib/macroCalendar";
import { REGIME_KEYS, REGIME_META, type MacroPayload } from "@/lib/macroRegime";
import { buildTradeChartModel, type ChartSelection } from "@/lib/tradeChart";
import type { DeskPayload, HlPosition, PositionHealth, ScannerPaperClosedTrade, ScannerPaperPosition, VmasterPosition } from "@/lib/types";

type TabId = "overview" | "strategies" | "setups" | "news" | "macro" | "hyperliquid" | "vmaster" | "scanner";
type MacroRange = "6 hó" | "1É" | "3É" | "5É";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "Áttekintés" },
  { id: "hyperliquid", label: "Hyperliquid" },
  { id: "vmaster", label: "V-Master" },
  { id: "scanner", label: "Szkenner" },
  { id: "setups", label: "Setupok" },
  { id: "strategies", label: "Stratégiák" },
  { id: "news", label: "Hírek" },
  { id: "macro", label: "Makró" },
];

const MACRO_RANGES: { id: MacroRange; days: number }[] = [
  { id: "6 hó", days: 183 },
  { id: "1É", days: 365 },
  { id: "3É", days: 365 * 3 },
  { id: "5É", days: 365 * 5 },
];

export function DeskApp() {
  const [data, setData] = useState<DeskPayload | null>(null);
  const [macro, setMacro] = useState<MacroPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [macroError, setMacroError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [tab, setTab] = useState<TabId>("overview");
  const [strategyPane, setStrategyPane] = useState<"all" | "hyperliquid" | "vmaster" | "scanner">("all");
  const [warningOpen, setWarningOpen] = useState(false);
  const [macroRange, setMacroRange] = useState<MacroRange>("5É");
  const [tradeQuery, setTradeQuery] = useState("");
  const [tradeSide, setTradeSide] = useState("ALL");
  const [tradeReason, setTradeReason] = useState("ALL");
  const [selectedChart, setSelectedChart] = useState<ChartSelection | null>(null);

  const requestSeq = useMemo(() => ({ current: 0 }), []);
  const load = useCallback(async (force = false) => {
    const seq = ++requestSeq.current;
    if (force) setRefreshing(true);
    try {
      const [deskResponse, macroResponse] = await Promise.all([
        fetch(`/api/desk${force ? "?refresh=1" : ""}`, { cache: "no-store" }),
        fetch(`/api/macro${force ? "?refresh=1" : ""}`, { cache: "no-store" }),
      ]);
      const body = await deskResponse.json();
      if (seq !== requestSeq.current) return;
      if (!deskResponse.ok) {
        throw new Error(body.error ?? "Az adatok betöltése nem sikerült.");
      }
      setData(body as DeskPayload);
      setError(null);
      try {
        const macroBody = await macroResponse.json();
        if (!macroResponse.ok) {
          throw new Error(macroBody.error ?? "A makró rezsim betöltése nem sikerült.");
        }
        if (seq !== requestSeq.current) return;
        setMacro(macroBody as MacroPayload);
        setMacroError(null);
      } catch (macroErr) {
        if (seq !== requestSeq.current) return;
        setMacroError(macroErr instanceof Error ? macroErr.message : "A makró rezsim betöltése nem sikerült.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Ismeretlen hiba");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [requestSeq]);

  useEffect(() => {
    void load(false);
    const timer = window.setInterval(() => {
      void load(false);
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [load]);

  const filteredTrades = useMemo(() => {
    if (!data) return [];
    const q = tradeQuery.trim().toLowerCase();
    return data.hyperliquid.trades.filter((trade) => {
      if (tradeSide !== "ALL" && trade.side !== tradeSide) return false;
      if (tradeReason !== "ALL" && trade.reason !== tradeReason) return false;
      if (!q) return true;
      return `${trade.coin} ${trade.side} ${trade.reason}`.toLowerCase().includes(q);
    });
  }, [data, tradeQuery, tradeSide, tradeReason]);

  const reasons = useMemo(() => {
    if (!data) return [];
    return [...new Set(data.hyperliquid.trades.map((trade) => trade.reason))];
  }, [data]);

  return (
    <div className="desk">
      <header className="topbar">
        <div className="brand">
          <BrandMark />
          <h1>Mio Desk</h1>
          <span className="paper-chip">PAPÍR</span>
        </div>
        <nav className="tabs desktop-tabs">
          {TABS.map((item) => (
            <button
              key={item.id}
              className={`tab ${tab === item.id ? "active" : ""}`}
              onClick={() => {
                setTab(item.id);
                if (item.id === "strategies") setStrategyPane("all");
                if (item.id === "hyperliquid") setStrategyPane("hyperliquid");
                if (item.id === "vmaster") setStrategyPane("vmaster");
                window.scrollTo({ top: 0, behavior: "smooth" });
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>
        <div className="top-actions">
          <span className="live-status">
            <span className="live-dot" />
            <span className="tabular">{data ? formatBudapestClock(data.fetchedAtUtc) : "—"}</span>
          </span>
          <button
            className="icon-btn"
            onClick={() => void load(true)}
            disabled={refreshing}
            aria-label="Frissítés"
            title="Frissítés"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M20 12a8 8 0 1 1-2.2-5.5" />
              <path d="M20 5v5h-5" />
            </svg>
          </button>
        </div>
      </header>

      <main className="shell">
        {loading && !data ? <LoadingSkeleton /> : null}
        {error ? <div className="warning">{error}</div> : null}
        {macroError && macroError !== error ? <div className="warning">{macroError}</div> : null}
        {[...(macro?.warnings ?? []), ...(data?.warnings ?? [])].length > 0 ? (
          <button className="warn-strip" aria-expanded={warningOpen} onClick={() => setWarningOpen((open) => !open)}>
            <span>
              {data?.vmaster.reconciliationStatus === "Egyeztetve"
                ? "Figyelmeztetés · részletek"
                : "V-Master egyeztetés szükséges · részletek"}
            </span>
            {warningOpen ? (
              <span className="warn-detail">
                {[...(macro?.warnings ?? []), ...(data?.warnings ?? [])].join(" ")}
              </span>
            ) : null}
          </button>
        ) : null}

        {data ? (
          <>
            {tab === "overview" ? (
              <Overview
                data={data}
                macro={macro}
                onOpenMacro={() => setTab("macro")}
                onOpenStrategies={() => {
                  setTab("strategies");
                  setStrategyPane("all");
                }}
                onOpenNews={() => setTab("news")}
                onOpenSetups={() => {
                  setTab("setups");
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
                onOpenChart={setSelectedChart}
                onOpenStrategy={(next) => {
                  setTab(next);
                  if (next === "hyperliquid" || next === "vmaster") setStrategyPane(next);
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
              />
            ) : null}
            {tab === "strategies" || tab === "hyperliquid" || tab === "vmaster" ? (
              <>
                <div className="seg" role="tablist" aria-label="Stratégia nézet">
                  {(
                    [
                      ["all", "Összes"],
                      ["hyperliquid", "Hyperliquid"],
                      ["vmaster", "V-Master"],
                      ["scanner", "Szkenner"],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      className={`seg-btn ${strategyPane === id ? "active" : ""}`}
                      onClick={() => {
                        setStrategyPane(id);
                        setTab(id === "all" || id === "scanner" ? "strategies" : id);
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                {strategyPane === "all" && tab === "strategies" ? (
                  <>
                    <StrategiesView data={data} macro={macro} onOpenChart={setSelectedChart} />
                    <BacktestLedgerPanel ledger={data.backtestLedger} />
                  </>
                ) : null}
                {strategyPane === "hyperliquid" || tab === "hyperliquid" ? (
                  <HyperliquidView
                    data={data}
                    trades={filteredTrades}
                    reasons={reasons}
                    tradeQuery={tradeQuery}
                    tradeSide={tradeSide}
                    tradeReason={tradeReason}
                    onQuery={setTradeQuery}
                    onSide={setTradeSide}
                    onReason={setTradeReason}
                    onOpenChart={setSelectedChart}
                  />
                ) : null}
                {strategyPane === "vmaster" || tab === "vmaster" ? (
                  <VmasterView data={data} onOpenChart={setSelectedChart} />
                ) : null}
                {strategyPane === "scanner" ? <ScannerPaperView data={data} onOpenChart={setSelectedChart} /> : null}
              </>
            ) : null}
            {tab === "setups" ? (
              <>
                <TradeSetupsPanel feed={data.tradeSetups} onOpenSetup={(id) => setSelectedChart({ kind: "setup", id })} />
                <HyrotraderReadinessCard readiness={data.scanner.hyrotraderReadiness} />
                <TradeJournalPanel
                  journal={data.scanner.tradeJournal}
                  dailyRisk={data.scanner.dailyRisk}
                  onOpenSymbol={(symbol, barTimeUtc) => setSelectedChart({ kind: "scanner-spike", symbol, barTimeUtc })}
                />
              </>
            ) : null}
            {tab === "news" ? <NewsFeed feed={data.news} tradingAlpha={data.tradingAlpha} /> : null}
            {tab === "macro" ? (
              <>
                <MacroView macro={macro} range={macroRange} onRange={setMacroRange} />
                <EventRadarCard radar={data.eventRadar} />
              </>
            ) : null}
            {tab === "scanner" ? (
              <>
                {nightWatchNeedsAttention(data.nightWatch.status, data.killSwitchActive || data.nightWatch.killSwitchActive) ? (
                  <NightWatchBanner watch={data.nightWatch} killSwitchActive={data.killSwitchActive} />
                ) : null}
                <DailyRiskBanner risk={data.scanner.dailyRisk} />
                <ScannerView data={data} onOpenChart={setSelectedChart} />
                {!nightWatchNeedsAttention(data.nightWatch.status, data.killSwitchActive || data.nightWatch.killSwitchActive) ? (
                  <NightWatchBanner watch={data.nightWatch} killSwitchActive={data.killSwitchActive} />
                ) : null}
                <HyrotraderReadinessCard readiness={data.scanner.hyrotraderReadiness} />
                <TradeSetupsPanel feed={data.tradeSetups} onOpenSetup={(id) => setSelectedChart({ kind: "setup", id })} />
                <TradeJournalPanel
                  journal={data.scanner.tradeJournal}
                  dailyRisk={data.scanner.dailyRisk}
                  onOpenSymbol={(symbol, barTimeUtc) => setSelectedChart({ kind: "scanner-spike", symbol, barTimeUtc })}
                />
                <EventRadarCard radar={data.eventRadar} defaultLimit={3} onOpenMacro={() => setTab("macro")} />
                <BacktestLedgerPanel ledger={data.backtestLedger} />
              </>
            ) : null}
          </>
        ) : null}
      </main>
      <MobileNav
        tab={tab}
        onTab={(next) => {
          setTab(next);
          if (next === "strategies") setStrategyPane("all");
          if (next === "hyperliquid") setStrategyPane("hyperliquid");
          if (next === "vmaster") setStrategyPane("vmaster");
        }}
      />
      {data && selectedChart ? (
        <PositionDetail
          detail={buildTradeChartModel(data, selectedChart)}
          onClose={() => setSelectedChart(null)}
        />
      ) : null}
    </div>
  );
}

type ChartOpen = (selection: ChartSelection) => void;

function ChartHint() {
  return (
    <span className="chart-hint" aria-hidden="true">
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.4">
        <path d="M2 12.5V8.5M6 12.5V4.5M10 12.5V7M14 12.5V3.5" />
      </svg>
      <span className="chart-hint-label">Grafikon</span>
    </span>
  );
}

function LoadingSkeleton() {
  return (
    <div className="skeleton-panel">
      <div className="skeleton-grid">
        <div className="skel skel-kpi" />
        <div className="skel skel-kpi" />
        <div className="skel skel-kpi" />
        <div className="skel skel-kpi" />
      </div>
      <div className="skel skel-panel" />
    </div>
  );
}

function Overview({
  data,
  macro,
  onOpenMacro,
  onOpenStrategies,
  onOpenNews,
  onOpenSetups,
  onOpenChart,
  onOpenStrategy,
}: {
  data: DeskPayload;
  macro: MacroPayload | null;
  onOpenMacro: () => void;
  onOpenStrategies: () => void;
  onOpenNews: () => void;
  onOpenSetups: () => void;
  onOpenChart: ChartOpen;
  onOpenStrategy: (tab: "hyperliquid" | "vmaster" | "scanner") => void;
}) {
  const pnl = data.totals.netPnlUsd;
  const equity = data.totals.equityUsd;
  const startEquity = data.totals.startingEquityUsd;
  const pnlPct = pnl !== null && startEquity !== 0 ? (pnl / startEquity) * 100 : data.hyperliquid.totalPnlPct;
  const report = buildGoLiveReport(data);
  const nextEvent = upcomingMacroEvents(new Date(), 1)[0];
  const macroLabel = macro?.ok ? plainMacro(macro.dominantLabel) : plainRegime(data.regime.label);
  const macroPct = macro?.ok ? formatPctPlain(macro.probabilities[macro.dominant]) : null;
  const watchAttention = nightWatchNeedsAttention(
    data.nightWatch.status,
    data.killSwitchActive || data.nightWatch.killSwitchActive,
  );
  return (
    <div className="overview-stack">
      {watchAttention ? <NightWatchBanner watch={data.nightWatch} killSwitchActive={data.killSwitchActive} /> : null}
      <StrategyCards data={data} onOpen={onOpenStrategy} />
      <DriftCheckStrip drift={data.driftCheck} />
      {!watchAttention ? <NightWatchBanner watch={data.nightWatch} killSwitchActive={data.killSwitchActive} /> : null}
      <section className="hero-block">
        <span className="micro">Összesített PnL</span>
        <strong className={`hero-amount tabular ${pnlClass(pnl)}`}>{formatUsd(pnl)}</strong>
        <div className="hero-meta">
          <span className="tabular">{formatPct(pnlPct)}</span>
          <span className="tabular">Egyenleg {formatUsd(equity)}</span>
          <span className="tabular">
            {data.totals.strategyCount} stratégia · induló {formatUsd(startEquity)}
          </span>
          <span>Nyitott pozíciók {data.totals.openPositions}</span>
        </div>
        <p className="meta-strip">
          Makró: {macroLabel}
          {macroPct ? ` ${macroPct}` : ""}
          {nextEvent ? ` · ${nextEvent.kind === "NFP" ? "US NFP" : nextEvent.kind}: ${countdownLabel(nextEvent.releaseAtUtc)}` : ""}
          {` · Papírteszt: ${report.elapsedDays}/${report.targetDays} nap`}
        </p>
      </section>
      <section className="panel">
        <h2>Nyitott pozíciók</h2>
        <PositionsTable positions={data.hyperliquid.positions} onOpen={(symbol) => onOpenChart({ kind: "hl-position", symbol })} />
      </section>
      <section className="panel">
        <h2>V-Master pozíciók</h2>
        <VmasterPositions positions={data.vmaster.positions} onOpen={(symbol) => onOpenChart({ kind: "vmaster-position", symbol })} />
      </section>
      <section className="panel">
        <h2>Szkenner papírpozíciók</h2>
        <ScannerPositions positions={data.scanner.paperPositions} onOpen={(symbol) => onOpenChart({ kind: "scanner-position", symbol })} />
      </section>
      <section className="panel">
        <h2>Szkenner</h2>
        <MoverCards
          movers={data.scanner.top5}
          onOpen={(mover) => onOpenChart({ kind: "scanner-mover", symbol: mover.symbol, assetClass: mover.assetClass })}
        />
      </section>
      <div className="strategy-card-head overview-strategy-link">
        <button className="text-btn" onClick={onOpenStrategies}>
          Mind a {data.totals.strategyCount} stratégia
        </button>
      </div>
      <TradeSetupsPanel feed={data.tradeSetups} compact onOpenSetup={(id) => onOpenChart({ kind: "setup", id })} />
      <button className="text-btn" onClick={onOpenSetups}>
        Összes setup megnyitása
      </button>
      <LatestNewsStrip feed={data.news} onOpenNews={onOpenNews} />
      <GoLiveProgress data={data} />
      <section className="panel">
        <MacroSummary macro={macro} onOpenMacro={onOpenMacro} />
      </section>
      <section className="panel">
        <h2>Napi egyenleg</h2>
        <EquityChart points={data.hyperliquid.equityCurve} liveEquity={data.hyperliquid.liveEquityUsd} />
      </section>
      <EventRadarCard radar={data.eventRadar} defaultLimit={3} onOpenMacro={onOpenMacro} />
      <BacktestLedgerPanel ledger={data.backtestLedger} />
    </div>
  );
}

function plainRegime(label: string): string {
  if (label.includes("RISK-ON") || label === "RISK-ON") return "Kockázatvállaló";
  if (label.includes("RISK-OFF") || label === "RISK-OFF") return "Kockázatkerülő";
  if (label === "DEFENSIVE") return "Védekező";
  if (label === "OFFENSIVE") return "Támadó";
  return label;
}

function plainMacro(label: string): string {
  const map: Record<string, string> = {
    "Risk-On Inflation": "Növekvő piac, emelkedő infláció",
    "Risk-On Disinflation": "Növekvő piac, enyhülő infláció",
    "Risk-Off Inflation": "Óvatos piac, emelkedő infláció",
    "Risk-Off Disinflation": "Óvatos piac, enyhülő infláció",
  };
  return map[label] ?? label;
}

function dash(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  return String(value);
}

function StrategiesView({
  data,
  macro,
  onOpenChart,
}: {
  data: DeskPayload;
  macro: MacroPayload | null;
  onOpenChart: ChartOpen;
}) {
  const vm = data.vmaster;
  const hl = data.hyperliquid;
  const scanner = data.scanner;
  return (
    <>
      <GoLivePanel data={data} />
      <section className="panel">
        <h2>Stratégia-összehasonlítás</h2>
        <p className="hint">Egymás mellett látod, melyik papírstratégia hogyan áll. A számok csak a mentett előzményből jönnek.</p>
        <div className="card-stack mobile-only">
          {data.strategies.map((strategy) => (
            <article className="data-card" key={strategy.id}>
              <div className="signal-card-head">
                <strong>{strategy.name}</strong>
                <span className="micro">{strategy.status}</span>
              </div>
              <div className="level-grid">
                <div>
                  <span className="micro">Egyenleg</span>
                  <strong className="tabular">{strategy.equityUsd !== null ? formatUsd(strategy.equityUsd) : "—"}</strong>
                </div>
                <div>
                  <span className="micro">Eredmény</span>
                  <strong className={`tabular ${pnlClass(strategy.netPnlUsd)}`}>
                    {strategy.netPnlUsd !== null ? formatUsd(strategy.netPnlUsd) : "—"}
                  </strong>
                </div>
                <div>
                  <span className="micro">Visszaesés</span>
                  <strong className={`tabular ${pnlClass(strategy.maxDrawdownPct)}`}>
                    {strategy.maxDrawdownPct !== null ? formatPct(strategy.maxDrawdownPct) : "—"}
                  </strong>
                </div>
              </div>
            </article>
          ))}
        </div>
        <div className="table-wrap desktop-only">
          <table className="compare-table">
            <thead>
              <tr>
                <th>Stratégia</th>
                <th>Státusz</th>
                <th>Univerzum</th>
                <th className="num">Egyenleg</th>
                <th className="num" title="Az indulás óta elért nyereség vagy veszteség.">Eredmény</th>
                <th className="num" title="A legnagyobb esés a korábbi csúcstól.">Legnagyobb visszaesés</th>
                <th className="num" title="A lezárt kötések közül hány volt nyereséges.">Nyertes kötések</th>
                <th>Piaci helyzet</th>
                <th>Ütemezés</th>
              </tr>
            </thead>
            <tbody>
              {data.strategies.map((strategy) => (
                <tr key={strategy.id}>
                  <td>{strategy.name}</td>
                  <td>{strategy.status}</td>
                  <td>{strategy.universe}</td>
                  <td className="num">{strategy.equityUsd !== null ? formatUsd(strategy.equityUsd) : "—"}</td>
                  <td className={`num ${pnlClass(strategy.netPnlUsd)}`}>
                    {strategy.netPnlUsd !== null ? `${formatUsd(strategy.netPnlUsd)} · ${formatPct(strategy.netPnlPct)}` : "—"}
                  </td>
                  <td className={`num ${pnlClass(strategy.maxDrawdownPct)}`}>
                    {strategy.maxDrawdownPct !== null ? formatPct(strategy.maxDrawdownPct) : "—"}
                  </td>
                  <td className="num">
                    {strategy.id === "scanner"
                      ? `${strategy.closedTrades ?? 0} lezárt · ${strategy.tradeCount ?? 0} riasztás`
                      : `${strategy.winRatePct !== null ? formatPctPlain(strategy.winRatePct) : "—"} / ${strategy.closedTrades ?? strategy.tradeCount ?? "—"}`}
                  </td>
                  <td>{plainRegime(strategy.regime)}</td>
                  <td>{strategy.schedule}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <details className="panel strategy-module" open>
        <summary>V-Master Turbo</summary>
        <div className="stats-bar">
          <Stat label="Egyenleg" value={Number.isFinite(vm.equityUsd) ? formatUsd(vm.equityUsd) : "—"} />
          <Stat label="Eredmény" hint="Indulás óta" value={vm.netPnlUsd !== null ? formatUsd(vm.netPnlUsd) : "—"} tone={vm.netPnlUsd ?? undefined} />
          <Stat label="Legnagyobb visszaesés" hint="A csúcstól mért legnagyobb esés" value={vm.maxDrawdownPct !== null ? formatPct(vm.maxDrawdownPct) : "—"} tone={vm.maxDrawdownPct ?? undefined} />
          <Stat label="Nyertes kötések" hint="Még nincs lezárt, eredményes kötés" value="—" />
          <Stat label="Megbízások" value={String(vm.tradeCount)} />
          <Stat label="Készpénz" value={formatUsd(vm.cashUsd)} />
          <Stat label="Adat forrása" value={vm.equitySource} />
        </div>
        {vm.equityCurve.length > 1 && !Number.isFinite(vm.equityUsd) ? (
          <>
            <p className="hint">A mentett egyenlegtörténet utolsó pontja nem egyezik a nyitott pozíciókkal, ezért a görbe csak a korábbi, összefüggő napokat mutatja.</p>
            <EquityChart
              points={vm.equityCurve.slice(0, -1)}
              liveEquity={vm.equityCurve[vm.equityCurve.length - 2]?.equityUsd ?? 0}
              liveLabel="Utolsó megbízható pont"
            />
          </>
        ) : vm.equityCurve.length > 0 ? (
          <EquityChart points={vm.equityCurve} liveEquity={vm.equityUsd} />
        ) : (
          <div className="empty-panel">Nincs V-Master egyenlegtörténet.</div>
        )}
        <p className="hint">
          Mód: {plainRegime(vm.mode)}. {vm.sourceNote}
          {macro?.ok ? ` Piaci környezet: ${plainMacro(macro.dominantLabel)}.` : ""}
        </p>
        <h3>Nyitott pozíciók</h3>
        <VmasterPositions positions={vm.positions} onOpen={(symbol) => onOpenChart({ kind: "vmaster-position", symbol })} />
      </details>

      <details className="panel strategy-module" open>
        <summary>Hyperliquid RS Long/Short</summary>
        <div className="stats-bar">
          <Stat label="Élő egyenleg" value={formatUsd(hl.liveEquityUsd)} />
          <Stat label="Lezárt eredmény" hint="Már lezárt kötések nyeresége vagy vesztesége" value={formatUsd(hl.realizedPnlUsd)} tone={hl.realizedPnlUsd} />
          <Stat label="Nyitott eredmény" hint="A még nyitott pozíciók papíron számolt eredménye" value={formatUsd(hl.unrealizedPnlUsd)} tone={hl.unrealizedPnlUsd} />
          <Stat label="Nyertes kötések" hint="A lezárt kötések nyereséges aránya" value={hl.winRatePct !== null ? formatPctPlain(hl.winRatePct) : "—"} />
          <Stat label="Lezárt kötések" value={`${hl.closedTrades}${hl.closedTradeNote ? ` · ${hl.closedTradeNote}` : ""}`} />
          <Stat label="Kereskedési díjak" value={formatUsd(hl.feesUsd)} />
          <Stat label="Finanszírozási díj" hint="A nyitott határidős pozíciók időszakos díja" value={formatUsd(hl.fundingUsd)} tone={hl.fundingUsd} />
        </div>
        <EquityChart points={hl.equityCurve} liveEquity={hl.liveEquityUsd} />
        <p className="muted" style={{ marginTop: 10 }}>
          Elszámolási ár: mentett mark. Friss középár: {hl.freshPriceCount}/{hl.positions.length}. API: {formatBudapest(hl.apiFetchedAtUtc)}. Utolsó futás: {formatBudapest(hl.lastRunUtc)}
        </p>
        <h3>Nyitott pozíciók · 3 long / 3 short</h3>
        <PositionsTable positions={hl.positions} onOpen={(symbol) => onOpenChart({ kind: "hl-position", symbol })} />
      </details>

      <details className="panel strategy-module" open>
        <summary>Volume Spike Scanner + 4 szerepes AI Desk</summary>
        <div className="stats-bar">
          <Stat label="Szerep" hint="Ez a modul csak figyel és jelez, nem nyit ügyletet." value="Csak jelez" />
          <Stat label="Átvizsgált kriptók" value={String(scanner.cryptoEvaluated)} />
          <Stat
            label="Átvizsgált részvények"
            value={scanner.stocksEvaluated > 0 ? String(scanner.stocksEvaluated) : "Piac zárva"}
          />
          <Stat label="Univerzum" value={scanner.universeLabel} />
          <Stat label="Riasztások" value={String(scanner.triggeredCount)} />
          <Stat label="Top volumenarány" value={scanner.topVolRatio !== null ? formatRatio(scanner.topVolRatio) : "—"} />
          <Stat label="Utolsó scan" value={formatBudapest(scanner.lastScanUtc)} />
        </div>
        <h3>Top mozgók</h3>
        <div className="desktop-only">
          <MoversTable
            movers={scanner.topMovers}
            onOpen={(mover) => onOpenChart({ kind: "scanner-mover", symbol: mover.symbol, assetClass: mover.assetClass })}
          />
        </div>
        <div className="mobile-only">
          <MoverCards
            movers={scanner.topMovers}
            onOpen={(mover) => onOpenChart({ kind: "scanner-mover", symbol: mover.symbol, assetClass: mover.assetClass })}
          />
        </div>
        <h3 style={{ marginTop: 14 }}>Vészfék · Flash-Crash Circuit Breaker</h3>
        <PositionHealthPanel health={scanner.positionHealth} />
        <h3 style={{ marginTop: 14 }}>Riasztási napló</h3>
        {scanner.alerts.length === 0 ? (
          <div className="empty-panel">Most nincs aktív riasztás. A figyelő csak akkor jelez, ha egy eszköz volumene szokatlanul megugrik.</div>
        ) : (
          <>
          <div className="card-stack mobile-only">
            {scanner.alerts.map((alert) => (
              <article className="data-card" key={alert.symbol}>
                <div className="signal-card-head">
                  <strong>{alert.symbol}</strong>
                  <span className="micro">{dash(alert.direction)}</span>
                </div>
                <p className="hint">
                  {alert.volRatio !== null ? `${formatRatio(alert.volRatio)} átlag forgalom` : "Forgalom —"} · {formatBudapest(alert.alertedAtUtc)}
                </p>
              </article>
            ))}
          </div>
          <div className="table-wrap desktop-only">
            <table>
              <thead>
                <tr>
                  <th>Szimbólum</th>
                  <th>Irány</th>
                  <th className="num">Volumenarány</th>
                  <th>Riasztás ideje</th>
                  <th>Gyertya</th>
                </tr>
              </thead>
              <tbody>
                {scanner.alerts.map((alert) => (
                  <tr key={alert.symbol}>
                    <td>{alert.symbol}</td>
                    <td>{dash(alert.direction)}</td>
                    <td className="num">{alert.volRatio !== null ? formatRatio(alert.volRatio) : "—"}</td>
                    <td className="tabular">{formatBudapest(alert.alertedAtUtc)}</td>
                    <td className="tabular">{formatBudapest(alert.barTimeUtc)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </>
        )}
      </details>
    </>
  );
}

function HyperliquidView({
  data,
  trades,
  reasons,
  tradeQuery,
  tradeSide,
  tradeReason,
  onQuery,
  onSide,
  onReason,
  onOpenChart,
}: {
  data: DeskPayload;
  trades: DeskPayload["hyperliquid"]["trades"];
  reasons: string[];
  tradeQuery: string;
  tradeSide: string;
  tradeReason: string;
  onQuery: (value: string) => void;
  onSide: (value: string) => void;
  onReason: (value: string) => void;
  onOpenChart: ChartOpen;
}) {
  const hl = data.hyperliquid;
  const maxPnl = Math.max(...trades.map((trade) => Math.abs(trade.realizedPnlUsd)), 1);
  return (
    <>
      <section className="panel">
        <h2>Hyperliquid paper egyenleggörbe</h2>
        <div className="stats-bar">
          <Stat label="Csúcs egyenleg" value={formatUsd(hl.peakEquityUsd)} />
          <Stat label="Legnagyobb visszaesés" hint="A csúcstól mért legnagyobb esés" value={formatPct(hl.maxDrawdownPct)} tone={hl.maxDrawdownPct} />
          <Stat label="Lezárt eredmény" value={formatUsd(hl.realizedPnlUsd)} tone={hl.realizedPnlUsd} />
          <Stat label="Nyitott eredmény" value={formatUsd(hl.unrealizedPnlUsd)} tone={hl.unrealizedPnlUsd} />
          <Stat label="Kereskedési díjak" value={formatUsd(hl.feesUsd)} />
          <Stat label="Finanszírozási díj" hint="A nyitott határidős pozíciók időszakos díja" value={formatUsd(hl.fundingUsd)} tone={hl.fundingUsd} />
          <Stat label="Végrehajtások" value={String(hl.executionCount ?? hl.tradeCount)} />
          <Stat label="Lezárt ügyletek" value={`${hl.closedTrades}${hl.closedTradeNote ? ` · ${hl.closedTradeNote}` : ""}`} />
          <Stat label="Találati arány" value={hl.winRatePct !== null ? formatPctPlain(hl.winRatePct) : "—"} />
        </div>
        <EquityChart points={hl.equityCurve} liveEquity={hl.liveEquityUsd} />
        <p className="muted" style={{ marginTop: 10 }}>
          Stratégia: {hl.strategy} · Utolsó futás: {formatBudapest(hl.lastRunUtc)} · Árak:{" "}
          {hl.pricesLive ? "élő Hyperliquid árak" : "mentett árak"}
        </p>
      </section>
      <section className="panel">
        <h2>Nyitott pozíciók</h2>
        <PositionsTable positions={hl.positions} onOpen={(symbol) => onOpenChart({ kind: "hl-position", symbol })} />
      </section>
      <section className="panel">
        <h2>Kötéstörténet</h2>
        <div className="filters">
          <input
            value={tradeQuery}
            onChange={(event) => onQuery(event.target.value)}
            placeholder="Keresés coin, oldal vagy ok alapján"
          />
          <select value={tradeSide} onChange={(event) => onSide(event.target.value)}>
            <option value="ALL">Minden oldal</option>
            <option value="BUY">Vétel</option>
            <option value="SELL">Eladás</option>
          </select>
          <select value={tradeReason} onChange={(event) => onReason(event.target.value)}>
            <option value="ALL">Minden ok</option>
            {reasons.map((reason) => (
              <option key={reason} value={reason}>
                {reason}
              </option>
            ))}
          </select>
        </div>
        <div className="card-stack mobile-only">
          {trades.map((trade, index) => (
            <button
              className="data-card position-hit"
              type="button"
              key={`${trade.timestampUtc}-${trade.coin}-${index}`}
              onClick={() => onOpenChart({ kind: "hl-fill", symbol: trade.coin, timestampUtc: trade.timestampUtc })}
            >
              <div className="signal-card-head">
                <strong>{trade.coin}</strong>
                <span className={trade.side === "BUY" ? "side-long" : "side-short"}>
                  {trade.side === "BUY" ? "VÉTEL" : trade.side === "SELL" ? "ELADÁS" : trade.side}
                </span>
              </div>
              <div className="level-grid">
                <div>
                  <span className="micro">Kötési ár</span>
                  <strong className="tabular">{formatUsdCompact(trade.fillPx)}</strong>
                </div>
                <div>
                  <span className="micro">Érték</span>
                  <strong className="tabular">{formatUsd(trade.notionalUsd)}</strong>
                </div>
                <div>
                  <span className="micro">Eredmény</span>
                  <strong className={`tabular ${pnlClass(trade.realizedPnlUsd)}`}>{formatUsd(trade.realizedPnlUsd)}</strong>
                </div>
              </div>
              <p className="hint">{formatBudapest(trade.timestampUtc)} · {trade.reason}</p>
              <ChartHint />
            </button>
          ))}
        </div>
        <div className="table-wrap desktop-only">
          <table>
            <thead>
              <tr>
                <th>Időpont</th>
                <th>Coin</th>
                <th>Oldal</th>
                <th className="num">Mennyiség</th>
                <th className="num">Kötési ár</th>
                <th className="num">Ügylet értéke</th>
                <th className="num">Díj</th>
                <th className="num">Lezárt eredmény</th>
                <th>Ok</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((trade, index) => (
                <tr
                  key={`${trade.timestampUtc}-${trade.coin}-${index}`}
                  className="position-hit"
                  tabIndex={0}
                  onClick={() => onOpenChart({ kind: "hl-fill", symbol: trade.coin, timestampUtc: trade.timestampUtc })}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onOpenChart({ kind: "hl-fill", symbol: trade.coin, timestampUtc: trade.timestampUtc });
                    }
                  }}
                >
                  <td className="tabular">{formatBudapest(trade.timestampUtc)}</td>
                  <td>{trade.coin}</td>
                  <td>
                    <span className={trade.side === "BUY" ? "side-long" : "side-short"}>
                      {trade.side === "BUY" ? "VÉTEL" : trade.side === "SELL" ? "ELADÁS" : trade.side}
                    </span>
                  </td>
                  <td className="num">{formatQty(trade.qty)}</td>
                  <td className="num">{formatUsdCompact(trade.fillPx)}</td>
                  <td className="num">{formatUsd(trade.notionalUsd)}</td>
                  <td className="num">{formatUsd(trade.feeUsd, 4)}</td>
                  <td className={`num ${pnlClass(trade.realizedPnlUsd)}`}>
                    <span className="pnl-bar">
                      <span className="pnl-track">
                        <span
                          className="pnl-fill"
                          style={{
                            width: `${Math.min(100, (Math.abs(trade.realizedPnlUsd) / maxPnl) * 100)}%`,
                            background: trade.realizedPnlUsd >= 0 ? "var(--green-bright)" : "var(--red)",
                          }}
                        />
                      </span>
                      {formatUsd(trade.realizedPnlUsd)}
                    </span>
                  </td>
                  <td>{trade.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function VmasterView({ data, onOpenChart }: { data: DeskPayload; onOpenChart: ChartOpen }) {
  const vm = data.vmaster;
  return (
    <>
      <section className="panel">
        <h2>V-Master számlaösszesítő</h2>
        {vm.reconciliationStatus === "Egyeztetve" && vm.alpacaOptional ? (
          <div className="notice">
            <span className="badge badge-on">Egyeztetve (Alpaca)</span>{" "}
            Mentett Alpaca Paper pillanatkép, a desk kulcsok nélkül.{" "}
            <a className="subtle-link" href={vm.dashboardUrl} target="_blank" rel="noreferrer">
              Alpaca Paper irányítópult
            </a>
          </div>
        ) : vm.alpacaOptional ? (
          <div className="notice">
            <span className="badge badge-neutral">Alpaca kulcsok opcionálisak</span>{" "}
            A desk kulcsok nélkül is fut a GitHub naplóból.{" "}
            <a className="subtle-link" href={vm.dashboardUrl} target="_blank" rel="noreferrer">
              Alpaca Paper irányítópult
            </a>
          </div>
        ) : (
          <div className="notice">
            Élő Alpaca Paper adatok.{" "}
            <a className="subtle-link" href={vm.dashboardUrl} target="_blank" rel="noreferrer">
              Alpaca Paper irányítópult
            </a>
          </div>
        )}
        <div className="stats-bar" style={{ marginTop: 12 }}>
          <Stat label="Egyenleg" value={formatUsd(vm.equityUsd)} />
          <Stat label="Készpénz" value={formatUsd(vm.cashUsd)} />
          <Stat label="Vásárlóerő" value={formatUsd(vm.buyingPowerUsd)} />
          <Stat label="Státusz" value={vm.status} />
          <Stat label="Mód" value={vm.mode} />
          <Stat label="Pozíciók" value={String(vm.positions.length)} />
          <Stat label="Naplósorok" value={String(vm.journal.length)} />
        </div>
        <p className="muted">{vm.sourceNote}</p>
      </section>
      <section className="panel">
        <h2>Nyitott ETF pozíciók</h2>
        <VmasterPositions positions={vm.positions} onOpen={(symbol) => onOpenChart({ kind: "vmaster-position", symbol })} />
      </section>
      <section className="panel">
        <h2>Megbízási napló</h2>
        <div className="card-stack mobile-only">
          {vm.journal.map((order) => (
            <button
              className="data-card position-hit"
              type="button"
              key={order.orderId}
              onClick={() => onOpenChart({ kind: "vmaster-order", orderId: order.orderId })}
            >
              <div className="signal-card-head">
                <strong>{order.symbol}</strong>
                <span className={order.side === "buy" ? "side-long" : "side-short"}>
                  {order.side === "buy" ? "VÉTEL" : order.side === "sell" ? "ELADÁS" : order.side}
                </span>
              </div>
              <div className="level-grid">
                <div>
                  <span className="micro">Mennyiség</span>
                  <strong className="tabular">{formatQty(order.qty)}</strong>
                </div>
                <div>
                  <span className="micro">Becsült ár</span>
                  <strong className="tabular">{formatUsd(order.estPx)}</strong>
                </div>
                <div>
                  <span className="micro">Névérték</span>
                  <strong className="tabular">{formatUsd(order.notional)}</strong>
                </div>
              </div>
              <p className="hint">{formatBudapest(order.timestamp)} · {order.baaMode}</p>
              <ChartHint />
            </button>
          ))}
        </div>
        <div className="table-wrap desktop-only">
          <table>
            <thead>
              <tr>
                <th>Időpont</th>
                <th>Mód</th>
                <th>Oldal</th>
                <th>Szimbólum</th>
                <th className="num">Mennyiség</th>
                <th className="num">Becsült ár</th>
                <th className="num">Névérték</th>
              </tr>
            </thead>
            <tbody>
              {vm.journal.map((order) => (
                <tr
                  key={order.orderId}
                  className="position-hit"
                  tabIndex={0}
                  onClick={() => onOpenChart({ kind: "vmaster-order", orderId: order.orderId })}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onOpenChart({ kind: "vmaster-order", orderId: order.orderId });
                    }
                  }}
                >
                  <td className="tabular">{formatBudapest(order.timestamp)}</td>
                  <td>{order.baaMode}</td>
                  <td>
                    <span className={order.side === "buy" ? "side-long" : "side-short"}>
                      {order.side === "buy" ? "VÉTEL" : order.side === "sell" ? "ELADÁS" : order.side}
                    </span>
                  </td>
                  <td>{order.symbol}</td>
                  <td className="num">{formatQty(order.qty)}</td>
                  <td className="num">{formatUsd(order.estPx)}</td>
                  <td className="num">{formatUsd(order.notional)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function ScannerPaperView({ data, onOpenChart }: { data: DeskPayload; onOpenChart: ChartOpen }) {
  const paper = data.scanner.paper;
  if (!paper.available) {
    return <div className="empty-panel">A Szkenner papírkönyve még nem érhető el. Számot nem találok ki.</div>;
  }
  return (
    <section className="panel">
      <h2>Szkenner papírkönyv</h2>
      <p className="hint">Független 10 000 USD papírszámla. Élő megbízást nem küld. Az új jelzés a detektáláskori végrehajtható záróáron azonnal belép, a napi -2% stop mellett.</p>
      <DailyRiskBanner risk={data.scanner.dailyRisk} />
      <div className="watchlist">
        <div className="watch-row">
          <div>
            <strong>Egyenleg</strong>
            <span className="micro">Papír</span>
          </div>
          <div className="watch-right">
            <strong className="tabular">{formatUsd(paper.equityUsd)}</strong>
            <span className={`tabular ${pnlClass(paper.netPnlPct)}`}>{paper.netPnlPct !== null ? formatPct(paper.netPnlPct) : "—"}</span>
          </div>
        </div>
        <div className="watch-row">
          <div>
            <strong>Nyitott / függő</strong>
            <span className="micro">Pozíciók</span>
          </div>
          <div className="watch-right">
            <strong className="tabular">{paper.openPositions} / {paper.pendingSignals}</strong>
            <span className="tabular">{paper.closedTrades} lezárt</span>
          </div>
        </div>
      </div>
      <h3>Tőkegörbe</h3>
      {data.scanner.paperEquityCurve.length === 0 ? (
        <div className="empty-panel">Nincs megjeleníthető szkenner tőkegörbe.</div>
      ) : (
        <>
          {data.scanner.paperEquityCurve.length <= 2 ? (
            <p className="hint">A tőkegörbe még rövid: eddig {data.scanner.paperEquityCurve.length} mentett pont van, az induló 10 000 USD alapvonallal.</p>
          ) : null}
          <EquityChart
            points={data.scanner.paperEquityCurve}
            liveEquity={paper.equityUsd}
            liveLabel="Élő egyenleg"
            baselineUsd={paper.startingEquityUsd ?? 10000}
            ariaLabel="Szkenner papír tőkegörbe"
          />
        </>
      )}
      <h3>Nyitott papírpozíciók</h3>
      <ScannerPositions positions={data.scanner.paperPositions} onOpen={(symbol) => onOpenChart({ kind: "scanner-position", symbol })} />
      <h3>Lezárt papírkötések</h3>
      <ScannerClosedTrades
        trades={data.scanner.paperClosedTrades}
        onOpen={(trade) => onOpenChart({ kind: "scanner-closed", symbol: trade.symbol, closedAtUtc: trade.closedAtUtc })}
      />
    </section>
  );
}

function ScannerView({ data, onOpenChart }: { data: DeskPayload; onOpenChart: ChartOpen }) {
  const scanner = data.scanner;
  const marketClosed = scanner.stocksEvaluated === 0;
  return (
    <>
      <section className="panel scanner-status">
        <div className="strategy-card-head">
          <div>
            <h2>Volumen-szkenner</h2>
            <p className="hint">A figyelő 15 percenként nézi, hol ugrott meg szokatlanul a forgalom. Ügyletet nem nyit.</p>
          </div>
          <span className="scanner-badges">
            <span className="badge badge-on">Aktív</span>
            {marketClosed ? <span className="badge badge-neutral">Piac zárva</span> : null}
          </span>
        </div>
        <div className="scanner-pills">
          <span className="status-chip">Utolsó scan: {formatBudapest(scanner.lastScanUtc)}</span>
          <span className={`badge ${data.regime.label === "RISK-ON" ? "badge-on" : data.regime.label === "RISK-OFF" ? "badge-off" : "badge-neutral"}`}>
            Bitcoin: {data.regime.label}
          </span>
          <span className="status-chip">{scanner.cryptoEvaluated} kriptó átnézve</span>
          <span className="status-chip">
            {marketClosed ? "Részvények: piac zárva" : `${scanner.stocksEvaluated} részvény átnézve`}
          </span>
        </div>
        {marketClosed ? (
          <div className="notice">
            Az amerikai részvénypiac most zárva van, vagy az utolsó órás adat már nem friss. A kriptófigyelés ettől még fut.
          </div>
        ) : null}
      </section>
      <section className="panel">
        <h2>Forgalom kiugrás</h2>
        <p className="hint">Itt csak azok a jelek jelennek meg, amelyek átlépték a szkenner küszöbét.</p>
        {scanner.spikes.length === 0 ? (
          <div className="empty-panel">Jelenleg nincs új extrém volumen-kiugrás — a szkenner 15 percenként figyeli a piacot</div>
        ) : (
          <div className="scan-list">
            {scanner.spikes.map((spike) => (
              <SpikeCard
                key={`${spike.symbol}-${spike.barTimeUtc ?? spike.alertedAtUtc ?? "spike"}`}
                spike={spike}
                onOpen={() => onOpenChart({ kind: "scanner-spike", symbol: spike.symbol, barTimeUtc: spike.barTimeUtc })}
              />
            ))}
          </div>
        )}
      </section>
      <section className="panel">
        <h2>Legnagyobb forgalom</h2>
        <p className="hint">A mostani scan legerősebb forgalmú eszközei. Ez még nem automatikus belépési jel.</p>
        <MoverCards
          movers={scanner.topMovers.length > 0 ? scanner.topMovers : scanner.top5}
          onOpen={(mover) => onOpenChart({ kind: "scanner-mover", symbol: mover.symbol, assetClass: mover.assetClass })}
        />
      </section>
      <section className="panel">
        <h2>Riasztás – nincs automatikus zárás</h2>
        <p className="hint">A nyitott Hyperliquid papírpozíciókat figyeli. Csak riaszt, megbízást nem küld.</p>
        <PositionHealthPanel health={scanner.positionHealth} />
      </section>
      <ScannerPaperView data={data} onOpenChart={onOpenChart} />
    </>
  );
}

function PositionHealthPanel({ health }: { health: PositionHealth | null }) {
  if (!health) {
    return (
      <div className="empty-panel">
        A riasztásfigyelő még nem futott le ezen a scanner állapoton. Az első execute scan után itt látszik a nyitott Hyperliquid papírpozíciók állapota. Nincs automatikus zárás.
      </div>
    );
  }
  const tone = health.status === "CRITICAL" ? "neg" : health.status === "OK" || health.status === "IDLE" ? "pos" : "";
  return (
    <>
      <div className="stats-bar">
        <Stat label="Állapot" value={health.status} />
        <Stat label="Figyelt pozíciók" value={String(health.openPositions)} />
        <Stat label="Utolsó ellenőrzés" value={formatBudapest(health.checkedAtUtc)} />
        <Stat label="Riasztott szimbólumok" value={health.triggered.length ? health.triggered.join(", ") : "nincs"} />
      </div>
      <p className={`hint ${tone}`.trim()}>
        {health.status === "CRITICAL"
          ? "A figyelő kritikus mozgást lát egy nyitott pozíción. Ez csak riasztás, automatikus zárás nincs."
          : health.openPositions === 0
            ? "Nincs nyitott pozíció. A figyelő csak jelez, megbízást nem küld."
            : "A figyelő a nyitott Hyperliquid papírpozíciókat nézi. 10%-os ellenirányú órás mozgásnál, vagy −15%-os veszteségnél erős volumennel jelez. Automatikus zárás nincs."}
      </p>
      {health.positions.length > 0 ? (
        <>
        <div className="card-stack mobile-only">
          {health.positions.map((item) => (
            <article className="data-card" key={item.symbol}>
              <div className="signal-card-head">
                <strong>{item.symbol}</strong>
                <span className={item.side === "SHORT" ? "side-short" : "side-long"}>{item.side}</span>
              </div>
              <LivePnlPill pct={item.unrealizedPnlPct} label="Élő PnL" />
              <div className="level-grid">
                <div>
                  <span className="micro">Aktuális ár</span>
                  <strong className="tabular">{item.markPx !== null ? formatNumber(item.markPx, item.markPx < 1 ? 5 : 3) : "—"}</strong>
                </div>
                <div>
                  <span className="micro">Állapot</span>
                  <strong>{item.status}</strong>
                </div>
              </div>
            </article>
          ))}
        </div>
        <div className="table-wrap desktop-only">
          <table>
            <thead>
              <tr>
                <th>Szimbólum</th>
                <th>Oldal</th>
                <th className="num">Mark</th>
                <th className="num">Ellen 1ó</th>
                <th className="num">Élő PnL</th>
                <th className="num">Vol. arány</th>
                <th>Állapot</th>
              </tr>
            </thead>
            <tbody>
              {health.positions.map((item) => (
                <tr key={item.symbol}>
                  <td>{item.symbol}</td>
                  <td>{item.side}</td>
                  <td className="num">{item.markPx !== null ? formatNumber(item.markPx, item.markPx < 1 ? 5 : 3) : "—"}</td>
                  <td className="num">{item.adverse1hPct !== null ? formatPctPlain(item.adverse1hPct) : "—"}</td>
                  <td className="num">
                    <LivePnlPill pct={item.unrealizedPnlPct} label="Élő PnL" />
                  </td>
                  <td className="num">{item.volRatio !== null ? formatRatio(item.volRatio) : "—"}</td>
                  <td>{item.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        </>
      ) : null}
    </>
  );
}

function PositionsTable({ positions, onOpen }: { positions: HlPosition[]; onOpen: (symbol: string) => void }) {
  if (positions.length === 0) {
    return <div className="empty-panel">Nincs nyitott Hyperliquid pozíció.</div>;
  }
  return (
    <>
    <div className="card-stack mobile-only">
      {positions.map((pos) => (
        <button className="data-card position-hit" type="button" key={pos.symbol} onClick={() => onOpen(pos.symbol)}>
          <div className="signal-card-head">
            <strong>{pos.symbol}</strong>
            <span className={pos.side === "Long" ? "side-long" : "side-short"}>{pos.side === "Long" ? "LONG" : "SHORT"}</span>
          </div>
          <LivePnlPill usd={pos.unrealizedPnlUsd} pct={pos.unrealizedPnlPct} />
          <div className="level-grid two">
            <div>
              <span className="micro">Belépő</span>
              <strong className="tabular">{formatUsdCompact(pos.avgEntryPx)}</strong>
            </div>
            <div>
              <span className="micro">Aktuális ár</span>
              <strong className="tabular">{formatUsdCompact(pos.livePx)}</strong>
            </div>
          </div>
          <p className="hint">Érték {formatUsd(pos.valueUsd)} · mennyiség {formatQty(pos.qty)}</p>
          <ChartHint />
        </button>
      ))}
    </div>
    <div className="table-wrap desktop-only">
      <table>
        <thead>
          <tr>
            <th>Szimbólum</th>
            <th>Irány</th>
            <th className="num">Mennyiség</th>
            <th className="num">Belépő</th>
            <th className="num">Aktuális ár</th>
            <th className="num">Érték $</th>
            <th className="num">Élő PnL</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((pos) => (
            <tr
              key={pos.symbol}
              className="position-hit"
              tabIndex={0}
              onClick={() => onOpen(pos.symbol)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onOpen(pos.symbol);
                }
              }}
            >
              <td>
                {pos.symbol} <ChartHint />
              </td>
              <td>
                <span className={pos.side === "Long" ? "side-long" : "side-short"}>
                  {pos.side === "Long" ? "LONG" : "SHORT"}
                </span>
              </td>
              <td className="num">{formatQty(pos.qty)}</td>
              <td className="num">{formatUsdCompact(pos.avgEntryPx)}</td>
              <td className="num">{formatUsdCompact(pos.livePx)}</td>
              <td className="num">{formatUsd(pos.valueUsd)}</td>
              <td className="num">
                <LivePnlPill usd={pos.unrealizedPnlUsd} pct={pos.unrealizedPnlPct} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function VmasterPositions({ positions, onOpen }: { positions: VmasterPosition[]; onOpen: (symbol: string) => void }) {
  if (positions.length === 0) {
    return <div className="empty-panel">Nincs nyitott V-Master pozíció.</div>;
  }
  return (
    <>
    <div className="card-stack mobile-only">
      {positions.map((pos) => (
        <button className="data-card position-hit" type="button" key={pos.symbol} onClick={() => onOpen(pos.symbol)}>
          <div className="signal-card-head">
            <strong>{pos.symbol}</strong>
            <span className={pos.side === "Short" ? "side-short" : "side-long"}>{pos.side === "Short" ? "SHORT" : "LONG"}</span>
          </div>
          <LivePnlPill usd={pos.unrealizedPnlUsd} pct={pos.unrealizedPnlPct} />
          <div className="level-grid two">
            <div>
              <span className="micro">Belépő</span>
              <strong className="tabular">{formatUsd(pos.avgEntryPx)}</strong>
            </div>
            <div>
              <span className="micro">Aktuális ár</span>
              <strong className="tabular">{formatUsd(pos.livePx)}</strong>
            </div>
          </div>
          <ChartHint />
        </button>
      ))}
    </div>
    <div className="table-wrap desktop-only">
      <table>
        <thead>
          <tr>
            <th>Szimbólum</th>
            <th>Irány</th>
            <th className="num">Mennyiség</th>
            <th className="num">Belépő</th>
            <th className="num">Aktuális ár</th>
            <th className="num">Érték $</th>
            <th className="num">Élő PnL</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((pos) => (
            <tr
              key={pos.symbol}
              className="position-hit"
              tabIndex={0}
              onClick={() => onOpen(pos.symbol)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onOpen(pos.symbol);
                }
              }}
            >
              <td>
                {pos.symbol} <ChartHint />
              </td>
              <td>
                <span className={pos.side === "Short" ? "side-short" : "side-long"}>
                  {pos.side === "Short" ? "SHORT" : "LONG"}
                </span>
              </td>
              <td className="num">{formatQty(pos.qty)}</td>
              <td className="num">{formatUsd(pos.avgEntryPx)}</td>
              <td className="num">{formatUsd(pos.livePx)}</td>
              <td className="num">{formatUsd(pos.marketValueUsd)}</td>
              <td className="num">
                <LivePnlPill usd={pos.unrealizedPnlUsd} pct={pos.unrealizedPnlPct} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function ScannerPositions({
  positions,
  onOpen,
}: {
  positions: ScannerPaperPosition[];
  onOpen: (symbol: string) => void;
}) {
  if (positions.length === 0) {
    return <div className="empty-panel">Nincs nyitott szkenner papírpozíció.</div>;
  }
  return (
    <>
    <div className="card-stack mobile-only">
      {positions.map((pos) => (
        <button className="data-card position-hit" type="button" key={pos.symbol} onClick={() => onOpen(pos.symbol)}>
          <div className="signal-card-head">
            <strong>{pos.symbol}</strong>
            <span className={pos.side === "Short" ? "side-short" : "side-long"}>{pos.side === "Short" ? "SHORT" : "LONG"}</span>
          </div>
          <LivePnlPill usd={pos.unrealizedPnlUsd} pct={pos.unrealizedPnlPct} />
          <div className="level-grid two">
            <div>
              <span className="micro">Belépő</span>
              <strong className="tabular">{formatUsdCompact(pos.entryPx)}</strong>
            </div>
            <div>
              <span className="micro">Aktuális ár</span>
              <strong className="tabular">{formatUsdCompact(pos.currentPx)}</strong>
            </div>
          </div>
          <ChartHint />
        </button>
      ))}
    </div>
    <div className="table-wrap desktop-only">
      <table>
        <thead>
          <tr>
            <th>Szimbólum</th>
            <th>Irány</th>
            <th className="num">Mennyiség</th>
            <th className="num">Belépő</th>
            <th className="num">Aktuális ár</th>
            <th className="num">Élő PnL</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((pos) => (
            <tr
              key={pos.symbol}
              className="position-hit"
              tabIndex={0}
              onClick={() => onOpen(pos.symbol)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onOpen(pos.symbol);
                }
              }}
            >
              <td>
                {pos.symbol} <ChartHint />
              </td>
              <td>
                <span className={pos.side === "Short" ? "side-short" : "side-long"}>
                  {pos.side === "Short" ? "SHORT" : "LONG"}
                </span>
              </td>
              <td className="num">{formatQty(pos.qty)}</td>
              <td className="num">{formatUsdCompact(pos.entryPx)}</td>
              <td className="num">{formatUsdCompact(pos.currentPx)}</td>
              <td className="num">
                <LivePnlPill usd={pos.unrealizedPnlUsd} pct={pos.unrealizedPnlPct} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function ScannerClosedTrades({
  trades,
  onOpen,
}: {
  trades: ScannerPaperClosedTrade[];
  onOpen: (trade: ScannerPaperClosedTrade) => void;
}) {
  if (trades.length === 0) {
    return <div className="empty-panel">Nincs lezárt szkenner papírkötés.</div>;
  }
  return (
    <div className="card-stack">
      {trades.map((trade) => (
        <button
          className="data-card position-hit"
          type="button"
          key={`${trade.symbol}-${trade.closedAtUtc ?? "closed"}`}
          onClick={() => onOpen(trade)}
        >
          <div className="signal-card-head">
            <strong>{trade.symbol}</strong>
            <span className={trade.side === "Short" ? "side-short" : "side-long"}>{trade.side === "Short" ? "SHORT" : "LONG"}</span>
          </div>
          <div className="level-grid">
            <div>
              <span className="micro">Belépő</span>
              <strong className="tabular">{formatUsdCompact(trade.entryPx)}</strong>
            </div>
            <div>
              <span className="micro">Kilépő</span>
              <strong className="tabular">{formatUsdCompact(trade.exitPx)}</strong>
            </div>
            <div>
              <span className="micro">Eredmény</span>
              <strong className={`tabular ${pnlClass(trade.pnlUsd)}`}>{formatUsd(trade.pnlUsd)}</strong>
            </div>
          </div>
          <p className="hint">{formatBudapest(trade.closedAtUtc)} · {trade.reason}</p>
          <ChartHint />
        </button>
      ))}
    </div>
  );
}

function MoversTable({
  movers,
  onOpen,
}: {
  movers: DeskPayload["scanner"]["top5"];
  onOpen: (mover: DeskPayload["scanner"]["top5"][number]) => void;
}) {
  const maxRatio = Math.max(...movers.map((mover) => mover.volRatio), 1);
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Szimbólum</th>
            <th>Piac</th>
            <th>Volumenarány</th>
            <th className="num">1h hozam</th>
          </tr>
        </thead>
        <tbody>
          {movers.map((mover) => (
            <tr
              key={`${mover.assetClass}-${mover.symbol}`}
              className="position-hit"
              tabIndex={0}
              onClick={() => onOpen(mover)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onOpen(mover);
                }
              }}
            >
              <td>
                {mover.symbol} <ChartHint />
              </td>
              <td>{mover.assetClass === "stock" ? "Részvény" : "Kriptó"}</td>
              <td>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <div className="bar-track">
                    <div className="bar-fill" style={{ width: `${Math.min(100, (mover.volRatio / maxRatio) * 100)}%` }} />
                  </div>
                  <span className="tabular">{formatRatio(mover.volRatio)}</span>
                </div>
              </td>
              <td className={`num ${pnlClass(mover.barReturnPct)}`}>{formatPct(mover.barReturnPct)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MacroSummary({
  macro,
  onOpenMacro,
}: {
  macro: MacroPayload | null;
  onOpenMacro: () => void;
}) {
  if (!macro) {
    return <div className="muted">Makró rezsim betöltése…</div>;
  }
  return (
    <div className="macro-pill">
      <div className="macro-pill-main">
        <span className="micro">Makró rezsim</span>
        <strong>
          {plainMacro(macro.dominantLabel)} · {formatPctPlain(macro.probabilities[macro.dominant])}
        </strong>
        <span className="muted">
          Nap: {formatBudapestDate(macro.asOf)} · Óvatos piaci esély összesen {formatPctPlain(macro.riskOffProbability)}
        </span>
      </div>
      <div className="macro-bar" aria-hidden="true">
        {REGIME_KEYS.map((key) => (
          <span
            key={key}
            style={{
              width: `${macro.probabilities[key]}%`,
              background: macro.dominant === key ? "#FAFAFA" : "#27272A",
            }}
          />
        ))}
      </div>
      <button className="refresh-btn" onClick={onOpenMacro}>
        Makró Rezsim megnyitása
      </button>
    </div>
  );
}

function MacroView({
  macro,
  range,
  onRange,
}: {
  macro: MacroPayload | null;
  range: MacroRange;
  onRange: (value: MacroRange) => void;
}) {
  const points = useMemo(() => {
    if (!macro) return [];
    const days = MACRO_RANGES.find((item) => item.id === range)?.days ?? 365 * 5;
    const cutoff = Date.now() - days * 86_400_000;
    return macro.history.filter((point) => Date.parse(`${point.date}T00:00:00Z`) >= cutoff);
  }, [macro, range]);

  if (!macro) {
    return <div className="panel empty-panel">Makró rezsim betöltése…</div>;
  }

  return (
    <>
      <section className="panel">
        <div className="macro-head">
          <div>
            <h2>Makró modell szerinti súlyok</h2>
            <p className="muted">
              4 negyedes modell, 3–5 év napi piaci proxyból. A számok modell szerinti súlyok, nem kalibrált valószínűségek. Utolsó számítás: {formatBudapest(macro.fetchedAtUtc)}
            </p>
          </div>
          <div className="macro-badge">
            {macro.ok ? (
              <>
                Aktuális rezsim:{" "}
                <strong>{plainMacro(macro.dominantLabel)}</strong>
              </>
            ) : (
              <strong>Adathiány · a rezsim most nem értelmezhető</strong>
            )}
          </div>
        </div>
        <div className="quad-matrix" style={{ marginBottom: 14 }}>
          {REGIME_KEYS.map((key) => (
            <article key={key} className={`quad-card ${macro.dominant === key ? "dominant" : ""}`}>
              <span className="micro">{REGIME_META[key].label}</span>
              <strong>{formatPctPlain(macro.probabilities[key])}</strong>
              <div className="quad-track">
                <div
                  className="quad-fill"
                  style={{
                    width: `${macro.probabilities[key]}%`,
                    background: macro.dominant === key ? "#FAFAFA" : "#3F3F46",
                  }}
                />
              </div>
            </article>
          ))}
        </div>
        <div className="tf-row" style={{ margin: "12px 0" }}>
          {MACRO_RANGES.map((item) => (
            <button
              key={item.id}
              className={`tf-btn ${range === item.id ? "active" : ""}`}
              onClick={() => onRange(item.id)}
            >
              {item.id}
            </button>
          ))}
        </div>
        <MacroChart points={points} />
        <p className="muted" style={{ marginTop: 10 }}>
          Növekedési eltérés: {formatNumber(macro.growthZ, 2)} · Inflációs eltérés: {formatNumber(macro.inflationZ, 2)} · Nap:{" "}
          {formatBudapestDate(macro.asOf)}
        </p>
      </section>
      <MacroCalendarPanel />
      <section className="panel">
        <h2>Piaci proxyk</h2>
        <div className="card-stack mobile-only">
          {macro.proxies.map((proxy) => (
            <article className="data-card" key={proxy.name}>
              <div className="signal-card-head">
                <strong>{proxy.name}</strong>
                <span className="micro">{proxy.axis === "growth" ? "Növekedés" : "Infláció"}</span>
              </div>
              <div className="level-grid">
                <div>
                  <span className="micro">Érték</span>
                  <strong className="tabular">{formatNumber(proxy.last, 4)}</strong>
                </div>
                <div>
                  <span className="micro">Eltérés</span>
                  <strong className={`tabular ${pnlClass(proxy.z)}`}>{formatNumber(proxy.z, 3)}</strong>
                </div>
                <div>
                  <span className="micro">Szerep</span>
                  <strong>{proxy.note}</strong>
                </div>
              </div>
            </article>
          ))}
        </div>
        <div className="table-wrap desktop-only">
          <table>
            <thead>
              <tr>
                <th>Proxy</th>
                <th>Tengely</th>
                <th className="num">Utolsó érték</th>
                <th className="num" title="Mennyire tér el a mutató a saját szokásos szintjétől. A pozitív érték erősebb, a negatív gyengébb a közelmúlthoz képest.">Eltérés</th>
                <th>Szerep</th>
              </tr>
            </thead>
            <tbody>
              {macro.proxies.map((proxy) => (
                <tr key={proxy.name}>
                  <td>{proxy.name}</td>
                  <td>{proxy.axis === "growth" ? "Növekedés / kockázat" : "Infláció"}</td>
                  <td className="num">{formatNumber(proxy.last, 4)}</td>
                  <td className={`num ${pnlClass(proxy.z)}`}>{formatNumber(proxy.z, 3)}</td>
                  <td>{proxy.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel guidance-card">
        <h2>{macro.guidance.title}</h2>
        <p>{macro.guidance.body}</p>
        <div className="overlay-grid">
          <article className="overlay-card">
            <span className="micro">V-Master overlay</span>
            <p>{macro.guidance.vmaster}</p>
          </article>
          <article className="overlay-card">
            <span className="micro">Hyperliquid overlay</span>
            <p>{macro.guidance.hyperliquid}</p>
          </article>
        </div>
      </section>
    </>
  );
}

function Stat({ label, value, tone, hint }: { label: string; value: string; tone?: number; hint?: string }) {
  return (
    <div className="stat" title={hint}>
      <span>{label}</span>
      <strong className={tone === undefined ? undefined : pnlClass(tone)}>{value}</strong>
      {hint ? <em className="hint">{hint}</em> : null}
    </div>
  );
}

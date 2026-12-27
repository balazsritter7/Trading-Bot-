"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { BrandMark } from "@/components/BrandMark";
import { EquityChart } from "@/components/EquityChart";
import { GoLivePanel, GoLiveProgress } from "@/components/GoLivePanel";
import { MacroCalendarPanel, NextMacroEventPill } from "@/components/MacroCalendarPanel";
import { MacroChart } from "@/components/MacroChart";
import { MobileNav } from "@/components/MobileNav";
import { LatestNewsStrip, NewsFeed } from "@/components/NewsFeed";
import { MoverCards, SpikeCard } from "@/components/ScanCards";
import {
  formatBudapest,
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
import { REGIME_KEYS, REGIME_META, type MacroPayload } from "@/lib/macroRegime";
import type { DeskPayload, HlPosition, PositionHealth, VmasterPosition } from "@/lib/types";

type TabId = "overview" | "strategies" | "news" | "macro" | "hyperliquid" | "vmaster" | "scanner";
type MacroRange = "6H" | "1É" | "3É" | "5É";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "Áttekintés" },
  { id: "strategies", label: "Stratégiák" },
  { id: "news", label: "Hírek & Hackek" },
  { id: "macro", label: "Makró Rezsim" },
  { id: "hyperliquid", label: "Hyperliquid" },
  { id: "vmaster", label: "V-Master" },
  { id: "scanner", label: "Szkenner" },
];

const MACRO_RANGES: { id: MacroRange; days: number }[] = [
  { id: "6H", days: 183 },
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
  const [moreOpen, setMoreOpen] = useState(false);
  const [macroRange, setMacroRange] = useState<MacroRange>("5É");
  const [tradeQuery, setTradeQuery] = useState("");
  const [tradeSide, setTradeSide] = useState("ALL");
  const [tradeReason, setTradeReason] = useState("ALL");

  const load = useCallback(async (force = false) => {
    if (force) setRefreshing(true);
    try {
      const [deskResponse, macroResponse] = await Promise.all([
        fetch(`/api/desk${force ? "?refresh=1" : ""}`, { cache: "no-store" }),
        fetch(`/api/macro${force ? "?refresh=1" : ""}`, { cache: "no-store" }),
      ]);
      const body = await deskResponse.json();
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
        setMacro(macroBody as MacroPayload);
        setMacroError(null);
      } catch (macroErr) {
        setMacroError(macroErr instanceof Error ? macroErr.message : "A makró rezsim betöltése nem sikerült.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Ismeretlen hiba");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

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
          <div>
            <h1>Mio Trading Desk</h1>
            <p>Papírkereskedés · nem valódi pénz</p>
          </div>
        </div>
        <nav className="tabs desktop-tabs">
          {TABS.map((item) => (
            <button
              key={item.id}
              className={`tab ${tab === item.id ? "active" : ""}`}
              onClick={() => setTab(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>
        {data ? (
          <div className="mobile-hero">
            <div>
              <span className="micro">Napi egyenleg</span>
              <strong className="tabular">{formatUsd(data.hyperliquid.liveEquityUsd, 0)}</strong>
            </div>
            <div>
              <span className="micro">Eredmény</span>
              <strong className={`tabular ${pnlClass(data.hyperliquid.totalPnlUsd)}`}>
                {formatUsd(data.hyperliquid.totalPnlUsd, 0)}
              </strong>
            </div>
            <div className="mobile-hero-regime">
              <span className="micro">Piaci helyzet</span>
              <strong>{plainRegime(data.regime.label)}</strong>
            </div>
          </div>
        ) : null}
        <div className="top-actions">
          <span className="live-status">
            <span className="live-dot" />
            {data ? formatBudapest(data.fetchedAtUtc) : "CET —"}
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

      <div className="status-strip desktop-status">
        <span className="status-chip">2 stratégia + 1 figyelő</span>
        <span className="status-chip" title="A desk papírszámlákat követ, valódi pénz nem mozog.">Papírkereskedés</span>
        {data ? (
          <span className={`badge ${data.regime.label === "RISK-ON" ? "badge-on" : data.regime.label === "RISK-OFF" ? "badge-off" : "badge-neutral"}`}>
            Bitcoin: {plainRegime(data.regime.label)}
          </span>
        ) : null}
        {macro?.ok ? (
          <span className="badge" style={{ color: REGIME_META[macro.dominant].color }}>
            {plainMacro(macro.dominantLabel)} · {formatPctPlain(macro.probabilities[macro.dominant])}
          </span>
        ) : null}
        {data?.hyperliquid.pricesLive ? (
          <span className="status-chip" title="A nyitott kriptopozíciók árai a Hyperliquid élő középáraiból jönnek.">
            Élő kriptóárak
          </span>
        ) : null}
        <NextMacroEventPill />
      </div>

      <main className="shell">
        {loading && !data ? <LoadingSkeleton /> : null}
        {error ? <div className="warning">{error}</div> : null}
        {macroError && macroError !== error ? <div className="warning">{macroError}</div> : null}
        {macro?.warnings.map((warning) => (
          <div className="warning" key={warning}>
            {warning}
          </div>
        ))}
        {data?.warnings.map((warning) => (
          <div className="warning" key={warning}>
            {warning}
          </div>
        ))}

        {data ? (
          <>
            {tab === "overview" ? (
              <Overview
                data={data}
                macro={macro}
                onOpenMacro={() => setTab("macro")}
                onOpenStrategies={() => setTab("strategies")}
                onOpenNews={() => setTab("news")}
              />
            ) : null}
            {tab === "strategies" ? <StrategiesView data={data} macro={macro} /> : null}
            {tab === "news" ? <NewsFeed feed={data.news} /> : null}
            {tab === "macro" ? (
              <MacroView macro={macro} range={macroRange} onRange={setMacroRange} />
            ) : null}
            {tab === "hyperliquid" ? (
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
              />
            ) : null}
            {tab === "vmaster" ? <VmasterView data={data} /> : null}
            {tab === "scanner" ? <ScannerView data={data} /> : null}
          </>
        ) : null}
      </main>
      <MobileNav
        tab={tab}
        moreOpen={moreOpen}
        onTab={(next) => {
          setTab(next);
          setMoreOpen(false);
        }}
        onMore={() => setMoreOpen((open) => !open)}
      />
    </div>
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
}: {
  data: DeskPayload;
  macro: MacroPayload | null;
  onOpenMacro: () => void;
  onOpenStrategies: () => void;
  onOpenNews: () => void;
}) {
  return (
    <div className="grid-2">
      <section className="answer-grid" style={{ gridColumn: "1 / -1" }}>
        <AnswerCard
          question="Mennyit kerestem összesen?"
          value={formatUsd(knownTotalPnl(data))}
          tone={knownTotalPnl(data)}
          hint={
            data.vmaster.netPnlUsd === null
              ? "Most csak a Hyperliquid papíreredménye számolható biztosan. A V-Master összesített eredménye addig nem jelenik meg, amíg az egyenlegadat nem megbízható."
              : "A két papírstratégia indulás óta mért eredménye együtt."
          }
        />
        <AnswerCard
          question="Melyik stratégia teljesít most a legjobban?"
          value={bestStrategyName(data)}
          hint="A jelenleg összevethető papíreredmények közül a magasabb százalékos eredmény."
        />
        <AnswerCard
          question="Milyen a piaci környezet?"
          value={macro?.ok ? plainMacro(macro.dominantLabel) : plainRegime(data.regime.label)}
          hint={
            macro?.ok
              ? `${macro.dominantLabelHu}. A modell a növekedést és az inflációt nézi, nem egyetlen Bitcoin-jelzést.`
              : "A Bitcoin a 20 napos átlagához képest mutatja, hogy a kriptostratégia most kockázatot vállal-e."
          }
        />
        <AnswerCard
          question="Mi van épp nyitva?"
          value={`${data.totals.openPositions} pozíció`}
          hint={`A nyitott ügyletek együttes értéke ${formatUsd(data.totals.grossExposureUsd)}.`}
        />
      </section>
      <div style={{ gridColumn: "1 / -1" }}>
        <LatestNewsStrip feed={data.news} onOpenNews={onOpenNews} />
      </div>
      <section className="panel" style={{ gridColumn: "1 / -1" }}>
        <div className="strategy-card-head">
          <h2>Stratégiák eredményei</h2>
          <button className="refresh-btn" onClick={onOpenStrategies}>
            Stratégiák megnyitása
          </button>
        </div>
        <div className="strategy-summary-grid">
          {data.strategies.map((strategy) => (
            <article className="strategy-summary" key={strategy.id}>
              <span className="micro">{strategy.name}</span>
              <strong className="tabular">
                {strategy.equityUsd !== null
                  ? formatUsd(strategy.equityUsd)
                  : strategy.id === "scanner"
                    ? `${strategy.tradeCount ?? "—"} riasztás`
                    : "Egyenleg most nem megbízható"}
              </strong>
              <span className={`tabular ${pnlClass(strategy.netPnlUsd)}`}>
                {strategy.netPnlUsd !== null
                  ? `${formatUsd(strategy.netPnlUsd)} · ${formatPct(strategy.netPnlPct)}`
                  : strategy.status}
              </span>
            </article>
          ))}
        </div>
      </section>
      <div style={{ gridColumn: "1 / -1" }}>
        <GoLiveProgress data={data} />
      </div>
      <section className="panel" style={{ gridColumn: "1 / -1" }}>
        <MacroSummary macro={macro} onOpenMacro={onOpenMacro} />
      </section>
      <section className="panel">
        <h2>Hyperliquid egyenleggörbe</h2>
        <EquityChart points={data.hyperliquid.equityCurve} liveEquity={data.hyperliquid.liveEquityUsd} />
      </section>
      <section className="panel">
        <h2>Hogyan oszlik meg a pénz?</h2>
        <p className="hint">A nyitott pozíciók mérete egymáshoz képest. A zöld a long, a piros a short oldal.</p>
        <AllocationBreakdown data={data} />
      </section>
      <section className="panel" style={{ gridColumn: "1 / -1" }}>
        <h2>Hyperliquid nyitott pozíciók</h2>
        <PositionsTable positions={data.hyperliquid.positions} />
      </section>
      <section className="panel" style={{ gridColumn: "1 / -1" }}>
        <h2>V-Master nyitott pozíciók</h2>
        <VmasterPositions positions={data.vmaster.positions} />
      </section>
      <section className="panel" style={{ gridColumn: "1 / -1" }}>
        <h2>Volumen-szkenner pulzus</h2>
        <p className="muted">Utolsó scan: {formatBudapest(data.scanner.lastScanUtc)}</p>
        <p>
          A Bitcoin {formatPct(data.regime.btcVsSma20Pct)}-kal van a 20 napos átlagához képest.
        </p>
        <div className="desktop-only">
          <MoversTable movers={data.scanner.top5} />
        </div>
        <div className="mobile-only">
          <MoverCards movers={data.scanner.top5} />
        </div>
        <h3 style={{ marginTop: 14 }}>Vészfék</h3>
        <PositionHealthPanel health={data.scanner.positionHealth} />
      </section>
    </div>
  );
}

function AllocationBreakdown({ data }: { data: DeskPayload }) {
  const rows = [
    ...data.hyperliquid.positions.map((pos) => ({
      key: `hl-${pos.symbol}`,
      label: pos.symbol,
      value: Math.abs(pos.notionalUsd),
      side: pos.side,
    })),
    ...data.vmaster.positions.map((pos) => ({
      key: `vm-${pos.symbol}`,
      label: pos.symbol,
      value: Math.abs(pos.marketValueUsd ?? 0),
      side: pos.side,
    })),
  ].sort((a, b) => b.value - a.value);
  const max = Math.max(...rows.map((row) => row.value), 1);
  if (rows.length === 0) {
    return <div className="empty-panel">Nincs megjeleníthető allokáció.</div>;
  }
  return (
    <div className="alloc-list">
      {rows.map((row) => (
        <div className="alloc-row" key={row.key}>
          <span>{row.label}</span>
          <div className="alloc-track">
            <div
              className="alloc-fill"
              style={{
                width: `${Math.min(100, (row.value / max) * 100)}%`,
                background: row.side === "Short" ? "var(--red)" : "var(--green-bright)",
              }}
            />
          </div>
          <strong>{formatUsd(row.value)}</strong>
        </div>
      ))}
    </div>
  );
}

function knownTotalPnl(data: DeskPayload): number | null {
  if (data.vmaster.netPnlUsd === null) return data.hyperliquid.totalPnlUsd;
  return data.hyperliquid.totalPnlUsd + data.vmaster.netPnlUsd;
}

function bestStrategyName(data: DeskPayload): string {
  const ranked = data.strategies
    .filter((strategy) => strategy.netPnlPct !== null)
    .sort((a, b) => (b.netPnlPct ?? 0) - (a.netPnlPct ?? 0));
  return ranked[0]?.name ?? "Még nincs összevethető eredmény";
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

function AnswerCard({
  question,
  value,
  hint,
  tone,
}: {
  question: string;
  value: string;
  hint: string;
  tone?: number | null;
}) {
  return (
    <article className="answer-card">
      <div className="label">{question}</div>
      <div className={`value ${tone === undefined || tone === null ? "" : pnlClass(tone)}`}>{value}</div>
      <p className="hint">{hint}</p>
    </article>
  );
}

function dash(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  return String(value);
}

function StrategiesView({ data, macro }: { data: DeskPayload; macro: MacroPayload | null }) {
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
                      ? `${strategy.tradeCount ?? 0} riasztás`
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
        <VmasterPositions positions={vm.positions} />
      </details>

      <details className="panel strategy-module" open>
        <summary>Hyperliquid RS Long/Short</summary>
        <div className="stats-bar">
          <Stat label="Élő egyenleg" value={formatUsd(hl.liveEquityUsd)} />
          <Stat label="Lezárt eredmény" hint="Már lezárt kötések nyeresége vagy vesztesége" value={formatUsd(hl.realizedPnlUsd)} tone={hl.realizedPnlUsd} />
          <Stat label="Nyitott eredmény" hint="A még nyitott pozíciók papíron számolt eredménye" value={formatUsd(hl.unrealizedPnlUsd)} tone={hl.unrealizedPnlUsd} />
          <Stat label="Nyertes kötések" hint="A lezárt kötések nyereséges aránya" value={hl.winRatePct !== null ? formatPctPlain(hl.winRatePct) : "—"} />
          <Stat label="Lezárt kötések" value={String(hl.closedTrades)} />
          <Stat label="Kereskedési díjak" value={formatUsd(hl.feesUsd)} />
          <Stat label="Finanszírozási díj" hint="A nyitott határidős pozíciók időszakos díja" value={formatUsd(hl.fundingUsd)} tone={hl.fundingUsd} />
        </div>
        <EquityChart points={hl.equityCurve} liveEquity={hl.liveEquityUsd} />
        <p className="muted" style={{ marginTop: 10 }}>
          {hl.pricesLive ? "Az árak élő Hyperliquid adatok." : "Az élő ár most nem elérhető, a mentett árat mutatom."} Utolsó futás: {formatBudapest(hl.lastRunUtc)}
        </p>
        <h3>Nyitott pozíciók · 3 long / 3 short</h3>
        <PositionsTable positions={hl.positions} />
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
          <MoversTable movers={scanner.topMovers} />
        </div>
        <div className="mobile-only">
          <MoverCards movers={scanner.topMovers} />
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
          <Stat label="Kötésszám" value={String(hl.tradeCount)} />
        </div>
        <EquityChart points={hl.equityCurve} liveEquity={hl.liveEquityUsd} />
        <p className="muted" style={{ marginTop: 10 }}>
          Stratégia: {hl.strategy} · Utolsó futás: {formatBudapest(hl.lastRunUtc)} · Árak:{" "}
          {hl.pricesLive ? "élő Hyperliquid árak" : "mentett árak"}
        </p>
      </section>
      <section className="panel">
        <h2>Nyitott pozíciók</h2>
        <PositionsTable positions={hl.positions} />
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
            <article className="data-card" key={`${trade.timestampUtc}-${trade.coin}-${index}`}>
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
            </article>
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
                <tr key={`${trade.timestampUtc}-${trade.coin}-${index}`}>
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

function VmasterView({ data }: { data: DeskPayload }) {
  const vm = data.vmaster;
  return (
    <>
      <section className="panel">
        <h2>V-Master számlaösszesítő</h2>
        {vm.alpacaOptional ? (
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
        <VmasterPositions positions={vm.positions} />
      </section>
      <section className="panel">
        <h2>Megbízási napló</h2>
        <div className="card-stack mobile-only">
          {vm.journal.map((order) => (
            <article className="data-card" key={order.orderId}>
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
            </article>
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
                <tr key={order.orderId}>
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

function ScannerView({ data }: { data: DeskPayload }) {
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
          <div className="card-stack">
            {scanner.spikes.map((spike) => (
              <SpikeCard key={`${spike.symbol}-${spike.barTimeUtc ?? spike.alertedAtUtc ?? "spike"}`} spike={spike} />
            ))}
          </div>
        )}
      </section>
      <section className="panel">
        <h2>Legnagyobb forgalom</h2>
        <p className="hint">A mostani scan legerősebb forgalmú eszközei. Ez még nem automatikus belépési jel.</p>
        <div className="desktop-only">
          <MoversTable movers={scanner.topMovers.length > 0 ? scanner.topMovers : scanner.top5} />
        </div>
        <div className="mobile-only">
          <MoverCards movers={scanner.topMovers.length > 0 ? scanner.topMovers : scanner.top5} />
        </div>
      </section>
      <section className="panel">
        <h2>Vészfék · nyitott pozíciók védelme</h2>
        <p className="hint">A nyitott Hyperliquid papírpozíciókat figyeli. Csak riaszt, megbízást nem küld.</p>
        <PositionHealthPanel health={scanner.positionHealth} />
      </section>
    </>
  );
}

function PositionHealthPanel({ health }: { health: PositionHealth | null }) {
  if (!health) {
    return (
      <div className="empty-panel">
        A vészfék még nem futott le ezen a scanner állapoton. Az első execute scan után itt látszik, hogy a nyitott Hyperliquid papírpozíciókat figyeli.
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
          ? "A vészfék kritikus mozgást lát egy nyitott pozíción. Ez csak riasztás, megbízást nem küld."
          : health.openPositions === 0
            ? "Most nincs nyitott Hyperliquid papírpozíció, a vészfék készenlétben van."
            : "A vészfék figyeli a nyitott Hyperliquid papírpozíciókat. 10%-os ellenirányú órás mozgásnál, vagy −15%-os veszteségnél erős volumennel jelez."}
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
              <div className="level-grid">
                <div>
                  <span className="micro">Élő ár</span>
                  <strong className="tabular">{item.markPx !== null ? formatNumber(item.markPx, item.markPx < 1 ? 5 : 3) : "—"}</strong>
                </div>
                <div>
                  <span className="micro">Nyitott %</span>
                  <strong className={`tabular ${item.unrealizedPnlPct !== null ? pnlClass(item.unrealizedPnlPct) : ""}`}>
                    {item.unrealizedPnlPct !== null ? formatPct(item.unrealizedPnlPct) : "—"}
                  </strong>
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
                <th className="num">Nyitott %</th>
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
                  <td className={`num ${item.unrealizedPnlPct !== null ? pnlClass(item.unrealizedPnlPct) : ""}`}>
                    {item.unrealizedPnlPct !== null ? formatPct(item.unrealizedPnlPct) : "—"}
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

function PositionsTable({ positions }: { positions: HlPosition[] }) {
  const maxPnl = Math.max(...positions.map((pos) => Math.abs(pos.unrealizedPnlPct)), 1);
  return (
    <>
    <div className="card-stack mobile-only">
      {positions.map((pos) => (
        <article className="data-card" key={pos.symbol}>
          <div className="signal-card-head">
            <strong>{pos.symbol}</strong>
            <span className={pos.side === "Long" ? "side-long" : "side-short"}>{pos.side === "Long" ? "LONG" : "SHORT"}</span>
          </div>
          <div className="level-grid">
            <div>
              <span className="micro">Belépő</span>
              <strong className="tabular">{formatUsdCompact(pos.avgEntryPx)}</strong>
            </div>
            <div>
              <span className="micro">Élő ár</span>
              <strong className="tabular">{formatUsdCompact(pos.livePx)}</strong>
            </div>
            <div>
              <span className="micro">Nyitott eredmény</span>
              <strong className={`tabular ${pnlClass(pos.unrealizedPnlPct)}`}>{formatPct(pos.unrealizedPnlPct)}</strong>
            </div>
          </div>
          <p className="hint">Érték {formatUsd(pos.valueUsd)} · mennyiség {formatQty(pos.qty)}</p>
        </article>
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
            <th className="num">Élő ár</th>
            <th className="num">Érték $</th>
            <th className="num">Nyitott eredmény $</th>
            <th className="num">Nyitott eredmény %</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((pos) => (
            <tr key={pos.symbol}>
              <td>{pos.symbol}</td>
              <td>
                <span className={pos.side === "Long" ? "side-long" : "side-short"}>
                  {pos.side === "Long" ? "LONG" : "SHORT"}
                </span>
              </td>
              <td className="num">{formatQty(pos.qty)}</td>
              <td className="num">{formatUsdCompact(pos.avgEntryPx)}</td>
              <td className="num">{formatUsdCompact(pos.livePx)}</td>
              <td className="num">{formatUsd(pos.valueUsd)}</td>
              <td className={`num ${pnlClass(pos.unrealizedPnlUsd)}`}>{formatUsd(pos.unrealizedPnlUsd)}</td>
              <td className={`num ${pnlClass(pos.unrealizedPnlPct)}`}>
                <span className="pnl-bar">
                  <span className="pnl-track">
                    <span
                      className="pnl-fill"
                      style={{
                        width: `${Math.min(100, (Math.abs(pos.unrealizedPnlPct) / maxPnl) * 100)}%`,
                        background: pos.unrealizedPnlPct >= 0 ? "var(--green-bright)" : "var(--red)",
                      }}
                    />
                  </span>
                  {formatPct(pos.unrealizedPnlPct)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function VmasterPositions({ positions }: { positions: VmasterPosition[] }) {
  if (positions.length === 0) {
    return <div className="empty-panel">Nincs nyitott V-Master pozíció.</div>;
  }
  return (
    <>
    <div className="card-stack mobile-only">
      {positions.map((pos) => (
        <article className="data-card" key={pos.symbol}>
          <div className="signal-card-head">
            <strong>{pos.symbol}</strong>
            <span className={pos.side === "Short" ? "side-short" : "side-long"}>{pos.side === "Short" ? "SHORT" : "LONG"}</span>
          </div>
          <div className="level-grid">
            <div>
              <span className="micro">Belépő</span>
              <strong className="tabular">{formatUsd(pos.avgEntryPx)}</strong>
            </div>
            <div>
              <span className="micro">Ár</span>
              <strong className="tabular">{formatUsd(pos.livePx)}</strong>
            </div>
            <div>
              <span className="micro">Eredmény</span>
              <strong className={`tabular ${pnlClass(pos.unrealizedPnlUsd)}`}>{formatUsd(pos.unrealizedPnlUsd)}</strong>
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
            <th>Irány</th>
            <th className="num">Mennyiség</th>
            <th className="num">Belépő</th>
            <th className="num">Ár</th>
            <th className="num">Érték $</th>
            <th className="num">Eredmény $</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((pos) => (
            <tr key={pos.symbol}>
              <td>{pos.symbol}</td>
              <td>
                <span className={pos.side === "Short" ? "side-short" : "side-long"}>
                  {pos.side === "Short" ? "SHORT" : "LONG"}
                </span>
              </td>
              <td className="num">{formatQty(pos.qty)}</td>
              <td className="num">{formatUsd(pos.avgEntryPx)}</td>
              <td className="num">{formatUsd(pos.livePx)}</td>
              <td className="num">{formatUsd(pos.marketValueUsd)}</td>
              <td className={`num ${pnlClass(pos.unrealizedPnlUsd)}`}>{formatUsd(pos.unrealizedPnlUsd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function MoversTable({ movers }: { movers: DeskPayload["scanner"]["top5"] }) {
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
            <tr key={`${mover.assetClass}-${mover.symbol}`}>
              <td>{mover.symbol}</td>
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
        <strong style={{ color: REGIME_META[macro.dominant].color }}>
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
            style={{ width: `${macro.probabilities[key]}%`, background: REGIME_META[key].color }}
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
            <h2>Makró Rezsim Valószínűségek</h2>
            <p className="muted">
              4 negyedes modell, 3–5 év napi piaci proxyból. Utolsó számítás: {formatBudapest(macro.fetchedAtUtc)}
            </p>
          </div>
          <div className="macro-badge">
            Aktuális rezsim:{" "}
            <strong style={{ color: REGIME_META[macro.dominant].color }}>{plainMacro(macro.dominantLabel)}</strong>
          </div>
        </div>
        <div className="quad-matrix" style={{ marginBottom: 14 }}>
          {REGIME_KEYS.map((key) => (
            <article key={key} className={`quad-card ${macro.dominant === key ? "dominant" : ""}`}>
              <span className="micro" style={{ color: REGIME_META[key].color }}>
                {REGIME_META[key].label}
              </span>
              <strong style={{ color: REGIME_META[key].color }}>{formatPctPlain(macro.probabilities[key])}</strong>
              <div className="quad-track">
                <div
                  className="quad-fill"
                  style={{ width: `${macro.probabilities[key]}%`, background: REGIME_META[key].color }}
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

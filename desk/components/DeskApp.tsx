"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { EquityChart } from "@/components/EquityChart";
import { MacroChart } from "@/components/MacroChart";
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
import type { DeskPayload, HlPosition, VmasterPosition } from "@/lib/types";

type TabId = "overview" | "macro" | "hyperliquid" | "vmaster" | "scanner";
type MacroRange = "6H" | "1É" | "3É" | "5É";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "Áttekintés" },
  { id: "macro", label: "Makró Rezsim" },
  { id: "hyperliquid", label: "Hyperliquid" },
  { id: "vmaster", label: "V-Master (Alpaca)" },
  { id: "scanner", label: "Volumen-szkenner" },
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
          <h1>Mio Trading Desk</h1>
          <p>Papírkereskedési monitor · Hyperliquid, V-Master, makró rezsim, volumen-szkenner</p>
        </div>
        <div className="top-actions">
          {data ? (
            <span className={`badge ${data.regime.label === "RISK-ON" ? "badge-on" : data.regime.label === "RISK-OFF" ? "badge-off" : "badge-neutral"}`}>
              <span className="live-dot" />
              BTC {data.regime.label}
            </span>
          ) : null}
          {macro?.ok ? (
            <span className="badge badge-neutral" style={{ color: REGIME_META[macro.dominant].color }}>
              {macro.dominantLabel} {formatPctPlain(macro.probabilities[macro.dominant])}
            </span>
          ) : null}
          <span className="muted">
            Utolsó frissítés: {data ? formatBudapest(data.fetchedAtUtc) : "—"}
          </span>
          <button className="refresh-btn" onClick={() => void load(true)} disabled={refreshing}>
            {refreshing ? "Frissítés…" : "Frissítés"}
          </button>
        </div>
      </header>

      <main className="shell">
        {loading && !data ? <div className="panel empty-panel">Élő adatok betöltése…</div> : null}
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
            <section className="kpi-grid">
              <article className="kpi">
                <div className="label">Hyperliquid Paper egyenleg</div>
                <div className="value">{formatUsd(data.hyperliquid.liveEquityUsd)}</div>
                <div className={`sub ${pnlClass(data.hyperliquid.totalPnlUsd)}`}>
                  {formatUsd(data.hyperliquid.totalPnlUsd)} · {formatPct(data.hyperliquid.totalPnlPct)} a 10 000 USD induláshoz képest
                </div>
              </article>
              <article className="kpi">
                <div className="label">V-Master Alpaca Paper egyenleg</div>
                <div className="value">{formatUsd(data.vmaster.equityUsd)}</div>
                <div className="sub">
                  {data.vmaster.liveAlpaca ? "Élő Alpaca Paper" : "Alpaca kulcsok opcionálisak"} · {data.vmaster.mode}
                </div>
              </article>
              <article className="kpi">
                <div className="label">Nyitott pozíciók és kitettség</div>
                <div className="value">{data.totals.openPositions}</div>
                <div className="sub">Össz-kitettség: {formatUsd(data.totals.grossExposureUsd)}</div>
              </article>
              <article className="kpi">
                <div className="label">6 hónapos teszt visszaszámláló</div>
                <div className="value">{data.countdown.daysRemaining} nap</div>
                <div className="sub">Céldátum: {data.countdown.targetLabel}</div>
              </article>
            </section>

            <nav className="tabs">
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

            {tab === "overview" ? <Overview data={data} macro={macro} onOpenMacro={() => setTab("macro")} /> : null}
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
    </div>
  );
}

function Overview({
  data,
  macro,
  onOpenMacro,
}: {
  data: DeskPayload;
  macro: MacroPayload | null;
  onOpenMacro: () => void;
}) {
  return (
    <div className="grid-2">
      <section className="panel" style={{ gridColumn: "1 / -1" }}>
        <MacroSummary macro={macro} onOpenMacro={onOpenMacro} />
      </section>
      <section className="panel">
        <h2>Hyperliquid egyenleggörbe</h2>
        <EquityChart points={data.hyperliquid.equityCurve} liveEquity={data.hyperliquid.liveEquityUsd} />
      </section>
      <section className="panel">
        <h2>Volumen-szkenner pulzus</h2>
        <p className="muted">Utolsó scan: {formatBudapest(data.scanner.lastScanUtc)}</p>
        <p>
          BTC vs SMA20:{" "}
          <span className={pnlClass(data.regime.btcVsSma20Pct)}>
            {formatPct(data.regime.btcVsSma20Pct)}
          </span>
        </p>
        <MoversTable movers={data.scanner.top5} />
      </section>
      <section className="panel">
        <h2>Hyperliquid nyitott pozíciók</h2>
        <PositionsTable positions={data.hyperliquid.positions} />
      </section>
      <section className="panel">
        <h2>V-Master nyitott pozíciók</h2>
        <VmasterPositions positions={data.vmaster.positions} />
      </section>
    </div>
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
  return (
    <>
      <section className="panel">
        <h2>Hyperliquid paper egyenleggörbe</h2>
        <div className="stats-bar">
          <Stat label="Csúcs egyenleg" value={formatUsd(hl.peakEquityUsd)} />
          <Stat label="Max. visszaesés" value={formatPct(hl.maxDrawdownPct)} tone={hl.maxDrawdownPct} />
          <Stat label="Realizált PnL" value={formatUsd(hl.realizedPnlUsd)} tone={hl.realizedPnlUsd} />
          <Stat label="Nem realizált PnL" value={formatUsd(hl.unrealizedPnlUsd)} tone={hl.unrealizedPnlUsd} />
          <Stat label="Díjak" value={formatUsd(hl.feesUsd)} />
          <Stat label="Funding" value={formatUsd(hl.fundingUsd)} tone={hl.fundingUsd} />
          <Stat label="Kötésszám" value={String(hl.tradeCount)} />
        </div>
        <EquityChart points={hl.equityCurve} liveEquity={hl.liveEquityUsd} />
        <p className="muted" style={{ marginTop: 10 }}>
          Stratégia: {hl.strategy} · Utolsó futás: {formatBudapest(hl.lastRunUtc)} · Árak:{" "}
          {hl.pricesLive ? "élő Hyperliquid mid" : "mentett mark ár"}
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
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Időpont</th>
                <th>Coin</th>
                <th>Oldal</th>
                <th className="num">Mennyiség</th>
                <th className="num">Fill ár</th>
                <th className="num">Névérték</th>
                <th className="num">Díj</th>
                <th className="num">Realizált PnL</th>
                <th>Ok</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((trade, index) => (
                <tr key={`${trade.timestampUtc}-${trade.coin}-${index}`}>
                  <td>{formatBudapest(trade.timestampUtc)}</td>
                  <td>{trade.coin}</td>
                  <td>{trade.side === "BUY" ? "Vétel" : trade.side === "SELL" ? "Eladás" : trade.side}</td>
                  <td className="num">{formatQty(trade.qty)}</td>
                  <td className="num">{formatUsdCompact(trade.fillPx)}</td>
                  <td className="num">{formatUsd(trade.notionalUsd)}</td>
                  <td className="num">{formatUsd(trade.feeUsd, 4)}</td>
                  <td className={`num ${pnlClass(trade.realizedPnlUsd)}`}>{formatUsd(trade.realizedPnlUsd)}</td>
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
        <div className="table-wrap">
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
                  <td>{formatBudapest(order.timestamp)}</td>
                  <td>{order.baaMode}</td>
                  <td>{order.side === "buy" ? "Vétel" : order.side === "sell" ? "Eladás" : order.side}</td>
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
  return (
    <>
      <section className="panel">
        <h2>Volumen-szkenner</h2>
        <div className="stats-bar">
          <Stat label="Utolsó scan" value={formatBudapest(scanner.lastScanUtc)} />
          <Stat
            label="Kriptó küszöb"
            value={`${formatRatio(scanner.thresholds.cryptoRatio)} / ±${formatNumber(scanner.thresholds.cryptoAbsRetPct, 1)}%`}
          />
          <Stat
            label="Részvény küszöb"
            value={`${formatRatio(scanner.thresholds.stockRatio)} / ±${formatNumber(scanner.thresholds.stockAbsRetPct, 1)}%`}
          />
          <Stat label="Kriptó értékelve" value={String(scanner.cryptoEvaluated)} />
          <Stat label="Részvény értékelve" value={String(scanner.stocksEvaluated)} />
          <Stat label="Riasztások" value={String(scanner.triggeredCount)} />
          <Stat label="BTC rezsim" value={data.regime.label} />
        </div>
        {scanner.stocksStatus ? <p className="muted">Részvényscan: {localizeStocksStatus(scanner.stocksStatus)}</p> : null}
      </section>
      <section className="panel">
        <h2>Top 5 mozgó</h2>
        <MoversTable movers={scanner.top5} />
      </section>
      <section className="panel">
        <h2>GitHub Actions ütemezés</h2>
        <div className="schedule">
          <Stat label="Hyperliquid" value={scanner.schedule.hyperliquid} />
          <Stat label="V-Master" value={scanner.schedule.vmaster} />
          <Stat label="Scanner" value={scanner.schedule.scanner} />
        </div>
      </section>
    </>
  );
}

function PositionsTable({ positions }: { positions: HlPosition[] }) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Szimbólum</th>
            <th>Irány</th>
            <th className="num">Mennyiség</th>
            <th className="num">Belépő ár</th>
            <th className="num">Élő ár</th>
            <th className="num">Érték $</th>
            <th className="num">Élő PnL $</th>
            <th className="num">Élő PnL %</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((pos) => (
            <tr key={pos.symbol}>
              <td>{pos.symbol}</td>
              <td>
                <span className={pos.side === "Long" ? "side-long" : "side-short"}>{pos.side}</span>
              </td>
              <td className="num">{formatQty(pos.qty)}</td>
              <td className="num">{formatUsdCompact(pos.avgEntryPx)}</td>
              <td className="num">{formatUsdCompact(pos.livePx)}</td>
              <td className="num">{formatUsd(pos.valueUsd)}</td>
              <td className={`num ${pnlClass(pos.unrealizedPnlUsd)}`}>{formatUsd(pos.unrealizedPnlUsd)}</td>
              <td className={`num ${pnlClass(pos.unrealizedPnlPct)}`}>{formatPct(pos.unrealizedPnlPct)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function VmasterPositions({ positions }: { positions: VmasterPosition[] }) {
  if (positions.length === 0) {
    return <div className="empty-panel">Nincs nyitott V-Master pozíció.</div>;
  }
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Szimbólum</th>
            <th>Irány</th>
            <th className="num">Mennyiség</th>
            <th className="num">Ár</th>
            <th className="num">Érték $</th>
            <th className="num">PnL $</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((pos) => (
            <tr key={pos.symbol}>
              <td>{pos.symbol}</td>
              <td>
                <span className={pos.side === "Short" ? "side-short" : "side-long"}>{pos.side}</span>
              </td>
              <td className="num">{formatQty(pos.qty)}</td>
              <td className="num">{formatUsd(pos.livePx)}</td>
              <td className="num">{formatUsd(pos.marketValueUsd)}</td>
              <td className={`num ${pnlClass(pos.unrealizedPnlUsd)}`}>{formatUsd(pos.unrealizedPnlUsd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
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
                  {formatRatio(mover.volRatio)}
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

function localizeStocksStatus(status: string): string {
  const lower = status.toLowerCase();
  if (lower.includes("market closed") || lower.includes("stale")) {
    return "kihagyva, mert a piac zárva van, vagy az utolsó órás adat túl régi";
  }
  if (lower.startsWith("skipped")) {
    return "kihagyva";
  }
  return status;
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
        <span className="muted">Makró rezsim</span>
        <strong style={{ color: REGIME_META[macro.dominant].color }}>
          {macro.dominantLabel} · {formatPctPlain(macro.probabilities[macro.dominant])}
        </strong>
        <span className="muted">
          Állapotnap: {formatBudapestDate(macro.asOf)} · Risk-Off összesen {formatPctPlain(macro.riskOffProbability)}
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
            <strong style={{ color: REGIME_META[macro.dominant].color }}>{macro.dominantLabel}</strong>
          </div>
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
        <h3 style={{ marginTop: 16 }}>Aktuális rezsim százalékok</h3>
        <div className="regime-pct-bar">
          {REGIME_KEYS.map((key) => (
            <div key={key}>
              <span style={{ color: REGIME_META[key].color }}>{REGIME_META[key].label}</span>
              <strong style={{ color: REGIME_META[key].color }}>{formatPctPlain(macro.probabilities[key])}</strong>
            </div>
          ))}
        </div>
        <p className="muted" style={{ marginTop: 10 }}>
          Növekedési z: {formatNumber(macro.growthZ, 3)} · Inflációs z: {formatNumber(macro.inflationZ, 3)} · Állapotnap:{" "}
          {formatBudapestDate(macro.asOf)}
        </p>
      </section>
      <section className="panel">
        <h2>Piaci proxyk</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Proxy</th>
                <th>Tengely</th>
                <th className="num">Utolsó érték</th>
                <th className="num">EWMA z</th>
                <th>Szerep</th>
              </tr>
            </thead>
            <tbody>
              {macro.proxies.map((proxy) => (
                <tr key={proxy.name}>
                  <td>{proxy.name}</td>
                  <td>{proxy.axis === "growth" ? "Növekedés / kockázat" : "Infláció"}</td>
                  <td className="num">{formatNumber(proxy.last, 4)}</td>
                  <td className="num">{formatNumber(proxy.z, 3)}</td>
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
        <p>
          <strong>V-Master:</strong> {macro.guidance.vmaster}
        </p>
        <p>
          <strong>Hyperliquid:</strong> {macro.guidance.hyperliquid}
        </p>
      </section>
    </>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: number }) {
  return (
    <div className="stat">
      <span className="muted">{label}</span>
      <strong className={tone === undefined ? undefined : pnlClass(tone)}>{value}</strong>
    </div>
  );
}

"use client";

import { useMemo, useState } from "react";
import { formatBudapestShort, formatNumber, formatPct, formatPctPlain, formatRatio, formatUsdCompact, pnlClass } from "@/lib/format";
import { newsLinkLabel } from "@/lib/news";
import { setupPnlBadgeLabel, setupPnlView } from "@/lib/pnl";
import { badgeLabelHu, filterTradeSetups, statusLabelHu } from "@/lib/tradeSetups";
import type { TradeSetup, TradeSetupFeed, TradeSetupFilter } from "@/lib/types";
import { GradePills } from "@/components/GradePills";
import { LivePnlPill } from "@/components/LivePnlPill";

const FILTERS: { id: TradeSetupFilter; label: string }[] = [
  { id: "all", label: "Összes" },
  { id: "catalyst", label: "Hír + Volumen" },
  { id: "commodity", label: "Nyersanyag / Nemesfém" },
  { id: "crypto", label: "Kriptó" },
  { id: "stock", label: "Részvény" },
  { id: "active", label: "Aktív" },
];

function statusClass(status: TradeSetup["status"]): string {
  if (status === "ACTIVE") return "setup-status active";
  if (status === "WAITING_ENTRY") return "setup-status waiting";
  if (status === "TP1_HIT" || status === "TP2_HIT") return "setup-status win";
  if (status === "STOPPED") return "setup-status loss";
  return "setup-status expired";
}

function Level({
  label,
  price,
  pct,
  tone,
}: {
  label: string;
  price: number | null;
  pct: number | null;
  tone?: "entry" | "stop" | "target";
}) {
  return (
    <div className={`setup-level ${tone ?? ""}`.trim()}>
      <span className="micro">{label}</span>
      <strong className="tabular">{price !== null ? formatUsdCompact(price) : "—"}</strong>
      <small className="tabular muted">{pct !== null ? formatPctPlain(pct) : "—"}</small>
    </div>
  );
}

function SetupCard({ setup, onOpen }: { setup: TradeSetup; onOpen?: (id: string) => void }) {
  const pnl = setupPnlView(setup);
  const liveR = pnl.r;
  const showPnl = setup.status === "ACTIVE" || setup.status === "TP1_HIT" || setup.status === "TP2_HIT" || setup.status === "STOPPED" || setup.status === "EXPIRED";
  return (
    <article
      className={`setup-card position-hit ${setup.kind === "catalyst" ? "catalyst" : ""}`}
      role={onOpen ? "button" : undefined}
      tabIndex={onOpen ? 0 : undefined}
      onClick={() => onOpen?.(setup.id)}
      onKeyDown={(event) => {
        if (!onOpen) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onOpen(setup.id);
        }
      }}
    >
      <div className="setup-card-head">
        <div className="setup-title">
          <strong>{setup.symbol}</strong>
          <span className={`asset-badge badge-${setup.assetBadge}`}>{badgeLabelHu(setup.assetBadge)}</span>
          <span className={`dir-badge ${setup.direction === "LONG" ? "up" : "down"}`}>{setup.direction}</span>
          <span className={statusClass(setup.status)}>{statusLabelHu(setup.status)}</span>
        </div>
        <div className="setup-meta tabular">
          {setup.volRatio !== null ? `${formatRatio(setup.volRatio)} vol` : "vol —"}
          {setup.barReturnPct !== null ? ` · ${formatPct(setup.barReturnPct)}` : ""}
        </div>
      </div>
      {showPnl ? <LivePnlPill view={pnl} label={setupPnlBadgeLabel(setup)} /> : null}
      <p className="hint">
        {setup.kind === "catalyst" ? "Hír-katalizátor + volumen-kiugrás" : "Csak volumen-kiugrás, egyező hír nélkül"}
        {setup.updatedAtUtc ? ` · ${formatBudapestShort(setup.updatedAtUtc)}` : ""}
      </p>
      <GradePills
        grade={setup.grade}
        dailyTrend={setup.dailyTrend}
        h4Trend={setup.h4Trend}
        inMidRange={setup.inMidRange}
        reasons={setup.gradeReasons}
      />
      {setup.catalyst ? (
        <div className="setup-catalyst">
          <span className="micro">Katalizátor · {setup.catalyst.sourceHandle}</span>
          <strong>{setup.catalyst.titleHu}</strong>
          {setup.catalyst.url ? (
            <a
              className="subtle-link"
              href={setup.catalyst.url}
              target="_blank"
              rel="noreferrer"
              onClick={(event) => event.stopPropagation()}
            >
              {newsLinkLabel(setup.catalyst.url)}
            </a>
          ) : null}
        </div>
      ) : null}
      <div className="setup-ladder">
        <Level label="Belépő" price={setup.entry} pct={null} tone="entry" />
        <Level label="Stop-Loss (-1R)" price={setup.stopLoss} pct={setup.riskPct} tone="stop" />
        <Level label="Célár 1 (1:2 RR)" price={setup.tp1} pct={setup.tp1Pct} tone="target" />
        <Level label="Célár 2 (1:3 RR)" price={setup.tp2} pct={setup.tp2Pct} tone="target" />
      </div>
      <div className="setup-live">
        <span>
          Spike záró: <strong className="tabular">{setup.spikeClose !== null ? formatUsdCompact(setup.spikeClose) : "—"}</strong>
        </span>
        <span>
          Aktuális ár: <strong className="tabular">{setup.currentPrice !== null ? formatUsdCompact(setup.currentPrice) : "—"}</strong>
        </span>
        <span className={pnlClass(liveR)}>
          {setup.status === "ACTIVE" || setup.status === "TP1_HIT" ? "Élő R" : "R"}:{" "}
          <strong className="tabular">{liveR !== null ? formatNumber(liveR, 2) : "—"}</strong>
        </span>
      </div>
      {setup.invalidationNoteHu ? <p className="hint">{setup.invalidationNoteHu}</p> : null}
      {onOpen ? <p className="chart-hint">Grafikon · belépő, stop, TP1, TP2</p> : null}
    </article>
  );
}

export function TradeSetupsPanel({
  feed,
  compact = false,
  onOpenSetup,
}: {
  feed: TradeSetupFeed;
  compact?: boolean;
  onOpenSetup?: (id: string) => void;
}) {
  const [filter, setFilter] = useState<TradeSetupFilter>(compact ? "active" : "all");
  const items = useMemo(() => filterTradeSetups(feed.setups, filter), [feed.setups, filter]);
  const winRate =
    feed.summary.winRatePct !== null ? formatPctPlain(feed.summary.winRatePct) : feed.summary.closedCount > 0 ? "—" : "még nincs zárás";

  return (
    <section className="panel trade-setups">
      <div className="strategy-card-head">
        <div>
          <h2>Hír + volumen trade setupok</h2>
          <p className="hint">
            Automatikus papírsetupok és jelek, nem élő, valódi pénzes végrehajtás. A motor 0 AI tokent használ, és 15
            percenként frissül.
          </p>
        </div>
        <div className="news-status">
          <span className="status-chip">{feed.live ? "Papírkövetés él" : "A setup-lista most nem érhető el"}</span>
          <span className="tabular muted">Frissítve: {formatBudapestShort(feed.updatedAtUtc)}</span>
        </div>
      </div>
      <div className="kpi-grid setup-kpis">
        <div className="kpi">
          <div className="label">Aktív setupok</div>
          <div className="value">{feed.summary.activeCount}</div>
        </div>
        <div className="kpi">
          <div className="label">Hír-katalizátoros</div>
          <div className="value">{feed.summary.catalystCount}</div>
        </div>
        <div className="kpi">
          <div className="label">Találati arány</div>
          <div className="value">{winRate}</div>
          <div className="sub">
            TP1 {feed.summary.wins2r} · TP2 {feed.summary.wins3r} · Stop {feed.summary.losses}
          </div>
        </div>
        <div className="kpi">
          <div className="label">Összesített R</div>
          <div className={`value ${pnlClass(feed.summary.netR)}`}>{formatNumber(feed.summary.netR, 2)}</div>
        </div>
      </div>
      <div className="tf-row" style={{ margin: "12px 0" }}>
        {FILTERS.map((item) => (
          <button
            key={item.id}
            className={`tf-btn ${filter === item.id ? "active" : ""}`}
            onClick={() => setFilter(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      {items.length === 0 ? (
        <div className="empty-panel">
          {feed.live
            ? "Ebben a szűrőben most nincs megjeleníthető papírsetup."
            : "A trade_setups.json még nem készült el. A következő 15 perces futás után itt jelennek meg a szintek."}
        </div>
      ) : (
        <div className="setup-list">
          {(compact ? items.slice(0, 4) : items).map((setup) => (
            <SetupCard key={setup.id} setup={setup} onOpen={onOpenSetup} />
          ))}
        </div>
      )}
    </section>
  );
}

"use client";

import { formatPct, formatUsd, pnlClass } from "@/lib/format";
import type { DeskPayload, StrategyScorecard } from "@/lib/types";

type StrategyTab = "hyperliquid" | "vmaster" | "scanner";

const CARD_META: Record<
  StrategyTab,
  { title: string; tabLabel: string }
> = {
  hyperliquid: { title: "Hyperliquid RS", tabLabel: "Hyperliquid fül" },
  vmaster: { title: "V-Master", tabLabel: "V-Master fül" },
  scanner: { title: "Szkenner", tabLabel: "Szkenner fül" },
};

function scorecard(data: DeskPayload, id: StrategyTab): StrategyScorecard | undefined {
  return data.strategies.find((item) => item.id === id);
}

function openCount(data: DeskPayload, id: StrategyTab): number {
  if (id === "hyperliquid") return data.hyperliquid.positions.length;
  if (id === "vmaster") return data.vmaster.positions.length;
  return data.scanner.paper.openPositions;
}

function regimeBadge(data: DeskPayload, id: StrategyTab, card: StrategyScorecard | undefined): string {
  if (id === "scanner") {
    const risk = data.scanner.dailyRisk;
    if (risk.dailyStopTriggered) return "Napi stop aktív";
    if (risk.available && risk.dailyPnlPct !== null) {
      return `Napi ${formatPct(risk.dailyPnlPct)} · stop ${formatPct(risk.dailyStopPct)}`;
    }
    return card?.status ?? "Papírkönyv";
  }
  if (id === "vmaster" && data.vmaster.reconciliationStatus !== "Egyeztetve" && card?.equityUsd === null) {
    return "Egyeztetés szükséges";
  }
  return card?.regime || card?.status || "—";
}

export function StrategyCards({
  data,
  onOpen,
}: {
  data: DeskPayload;
  onOpen: (tab: StrategyTab) => void;
}) {
  const order: StrategyTab[] = ["hyperliquid", "vmaster", "scanner"];

  return (
    <section className="strategy-live" aria-label="Papírstratégiák">
      <div className="strategy-live-grid">
        {order.map((id) => {
          const card = scorecard(data, id);
          const meta = CARD_META[id];
          const equity =
            id === "hyperliquid"
              ? data.hyperliquid.liveEquityUsd
              : id === "vmaster"
                ? data.vmaster.equityUsd
                : data.scanner.paper.equityUsd;
          const ret =
            id === "hyperliquid"
              ? data.hyperliquid.totalPnlPct
              : id === "vmaster"
                ? data.vmaster.netPnlPct
                : data.scanner.paper.netPnlPct;
          const badge = regimeBadge(data, id, card);
          const stopTone = id === "scanner" && data.scanner.dailyRisk.dailyStopTriggered;

          return (
            <button
              key={id}
              type="button"
              className="strategy-live-card"
              onClick={() => onOpen(id)}
              aria-label={`${meta.title} megnyitása, ${meta.tabLabel}`}
            >
              <div className="strategy-live-head">
                <strong>{meta.title}</strong>
                <span className={`badge ${stopTone ? "badge-off" : "badge-neutral"}`}>{badge}</span>
              </div>
              <div className="strategy-live-equity tabular">{equity !== null && Number.isFinite(equity) ? formatUsd(equity) : "—"}</div>
              <div className="strategy-live-meta">
                <span className={`tabular ${ret !== null ? pnlClass(ret) : ""}`}>{ret !== null ? formatPct(ret) : "—"}</span>
                <span>{openCount(data, id)} nyitott</span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}

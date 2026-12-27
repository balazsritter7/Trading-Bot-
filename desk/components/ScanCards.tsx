"use client";

import { useState } from "react";
import { formatBudapestShort, formatPct, formatRatio, formatUsdCompact, pnlClass } from "@/lib/format";
import type { ScannerMover, ScannerSpike } from "@/lib/types";

function directionLabel(direction: string | null, barReturnPct: number | null): { text: string; tone: "up" | "down" | "flat" } {
  const raw = (direction ?? "").toUpperCase();
  if (raw.includes("LONG") || raw.includes("UP") || raw === "BUY") return { text: "LONG", tone: "up" };
  if (raw.includes("SHORT") || raw.includes("DOWN") || raw === "SELL") return { text: "SHORT", tone: "down" };
  if (barReturnPct !== null && barReturnPct > 0) return { text: "LONG", tone: "up" };
  if (barReturnPct !== null && barReturnPct < 0) return { text: "SHORT", tone: "down" };
  return { text: "FLAT", tone: "flat" };
}

function level(value: number | null): string {
  return value !== null && Number.isFinite(value) ? formatUsdCompact(value) : "—";
}

export function SpikeCard({ spike }: { spike: ScannerSpike }) {
  const [open, setOpen] = useState(false);
  const dir = directionLabel(spike.direction, spike.barReturnPct);
  return (
    <article className="scan-row">
      <button className="scan-row-main" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
        <span className="scan-left">
          <strong>{spike.symbol}</strong>
          <span className={`dir-badge ${dir.tone}`}>{dir.text}</span>
        </span>
        <span className="scan-mid tabular">
          {spike.volRatio !== null ? `${formatRatio(spike.volRatio)} vol` : "vol —"}
        </span>
        <span className={`scan-right tabular ${pnlClass(spike.barReturnPct)}`}>
          {spike.price !== null ? formatUsdCompact(spike.price) : "—"}
          <small>{spike.barReturnPct !== null ? formatPct(spike.barReturnPct) : "—"}</small>
        </span>
      </button>
      {open ? (
        <div className="scan-detail">
          <div className="level-grid">
            <div>
              <span className="micro">Belépő</span>
              <strong className="tabular">{level(spike.entry)}</strong>
            </div>
            <div>
              <span className="micro">Stop</span>
              <strong className="tabular">{level(spike.stop)}</strong>
            </div>
            <div>
              <span className="micro">Célár 2R</span>
              <strong className="tabular">{level(spike.target)}</strong>
            </div>
          </div>
          {spike.entry === null && spike.stop === null && spike.target === null ? (
            <p className="hint">Belépő, stop és célár csak akkor jelenik meg, ha a mentett scan eltárolta.</p>
          ) : null}
          {spike.barTimeUtc || spike.alertedAtUtc ? (
            <p className="hint">{formatBudapestShort(spike.alertedAtUtc ?? spike.barTimeUtc)}</p>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

export function MoverCards({ movers }: { movers: ScannerMover[] }) {
  const [open, setOpen] = useState<string | null>(null);
  if (movers.length === 0) {
    return <div className="empty-panel">Most nincs megjeleníthető forgalmi lista.</div>;
  }
  return (
    <div className="scan-list">
      {movers.map((mover) => {
        const key = `${mover.assetClass}-${mover.symbol}`;
        const dir = directionLabel(null, mover.barReturnPct);
        const expanded = open === key;
        return (
          <article className="scan-row" key={key}>
            <button className="scan-row-main" onClick={() => setOpen(expanded ? null : key)} aria-expanded={expanded}>
              <span className="scan-left">
                <strong>{mover.symbol}</strong>
                <span className={`dir-badge ${dir.tone}`}>{dir.text}</span>
              </span>
              <span className="scan-mid tabular">{formatRatio(mover.volRatio)} vol</span>
              <span className={`scan-right tabular ${pnlClass(mover.barReturnPct)}`}>
                {formatPct(mover.barReturnPct)}
              </span>
            </button>
            {expanded ? (
              <div className="scan-detail">
                <p className="hint">
                  {mover.assetClass === "stock" ? "Részvény" : "Kriptó"} · a legnagyobb forgalmú lista, nem feltétlenül riasztási jel.
                </p>
              </div>
            ) : null}
          </article>
        );
      })}
    </div>
  );
}

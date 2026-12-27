"use client";

import { formatBudapestShort, formatNumber, formatPct, formatRatio, formatUsdCompact, pnlClass } from "@/lib/format";
import type { ScannerMover, ScannerSpike } from "@/lib/types";

function directionLabel(direction: string | null, barReturnPct: number | null): { text: string; tone: "up" | "down" | "flat" } {
  const raw = (direction ?? "").toUpperCase();
  if (raw.includes("LONG") || raw.includes("UP") || raw === "BUY") return { text: "FEL / LONG", tone: "up" };
  if (raw.includes("SHORT") || raw.includes("DOWN") || raw === "SELL") return { text: "LE / SHORT", tone: "down" };
  if (barReturnPct !== null && barReturnPct > 0) return { text: "FEL", tone: "up" };
  if (barReturnPct !== null && barReturnPct < 0) return { text: "LE", tone: "down" };
  return { text: "OLDALAZ", tone: "flat" };
}

function level(value: number | null): string {
  return value !== null && Number.isFinite(value) ? formatUsdCompact(value) : "—";
}

export function SpikeCard({ spike }: { spike: ScannerSpike }) {
  const dir = directionLabel(spike.direction, spike.barReturnPct);
  return (
    <article className="signal-card">
      <div className="signal-card-head">
        <div>
          <strong>{spike.symbol}</strong>
          <span className="micro">{spike.assetClass === "stock" ? "Részvény" : "Kriptó"}</span>
        </div>
        <span className={`dir-badge ${dir.tone}`}>{dir.text}</span>
      </div>
      <div className="signal-meta">
        <span className="vol-pill">{spike.volRatio !== null ? `${formatRatio(spike.volRatio)} átlag forgalom` : "Forgalom —"}</span>
        <span className={`tabular ${pnlClass(spike.barReturnPct)}`}>
          {spike.barReturnPct !== null ? formatPct(spike.barReturnPct) : "—"}
        </span>
      </div>
      <div className="level-grid">
        <div>
          <span className="micro">Belépő</span>
          <strong className="tabular">{level(spike.entry)}</strong>
        </div>
        <div>
          <span className="micro">Stop-loss</span>
          <strong className="tabular">{level(spike.stop)}</strong>
        </div>
        <div>
          <span className="micro">Célár (2R)</span>
          <strong className="tabular">{level(spike.target)}</strong>
        </div>
      </div>
      {spike.entry === null && spike.stop === null && spike.target === null ? (
        <p className="hint">A belépő, a stop és a célár csak akkor jelenik meg, ha a mentett scan ezeket a szinteket is eltárolta.</p>
      ) : null}
      {spike.barTimeUtc || spike.alertedAtUtc ? (
        <p className="hint">{formatBudapestShort(spike.alertedAtUtc ?? spike.barTimeUtc)}</p>
      ) : null}
    </article>
  );
}

export function MoverCards({ movers }: { movers: ScannerMover[] }) {
  if (movers.length === 0) {
    return <div className="empty-panel">Most nincs megjeleníthető forgalmi lista.</div>;
  }
  return (
    <div className="card-stack">
      {movers.map((mover) => {
        const dir = directionLabel(null, mover.barReturnPct);
        return (
          <article className="signal-card" key={`${mover.assetClass}-${mover.symbol}`}>
            <div className="signal-card-head">
              <div>
                <strong>{mover.symbol}</strong>
                <span className="micro">{mover.assetClass === "stock" ? "Részvény" : "Kriptó"}</span>
              </div>
              <span className={`dir-badge ${dir.tone}`}>{dir.text}</span>
            </div>
            <div className="signal-meta">
              <span className="vol-pill">{formatRatio(mover.volRatio)} átlag forgalom</span>
              <span className={`tabular ${pnlClass(mover.barReturnPct)}`}>{formatPct(mover.barReturnPct)}</span>
            </div>
            <p className="hint">Ez a legnagyobb forgalmú lista, nem feltétlenül riasztási jel. 1 órás ármozgás: {formatNumber(mover.barReturnPct, 2)}%.</p>
          </article>
        );
      })}
    </div>
  );
}

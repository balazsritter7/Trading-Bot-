"use client";

import { driftStatusLabelHu, driftStripText } from "@/lib/deskModules";
import { formatBudapestShort, formatPct } from "@/lib/format";
import type { DriftCheckFeed, DriftStrategy } from "@/lib/types";

function tone(row: DriftStrategy): string {
  if (row.status === "RETIRE") return "retire";
  if (row.status === "WATCH") return "watch";
  if (row.sampleLabel === "Kevés minta") return "sample";
  return "ok";
}

export function DriftCheckStrip({ drift }: { drift: DriftCheckFeed }) {
  const overall = drift.overallStatus;
  const stripTone = overall === "RETIRE" ? "retire" : overall === "WATCH" ? "watch" : drift.available ? "ok" : "idle";
  return (
    <section className={`drift-strip ${stripTone}`} aria-label="Stratégia Drift-figyelő">
      <div className="drift-strip-head">
        <strong>Stratégia Drift-figyelő</strong>
        <span className="micro">
          {drift.available ? driftStatusLabelHu(overall, null) : "NINCS ADAT"}
          {drift.updatedAtUtc ? ` · ${formatBudapestShort(drift.updatedAtUtc)}` : ""}
        </span>
      </div>
      {drift.available && drift.strategies.length > 0 ? (
        <div className="drift-badges">
          {drift.strategies.map((row) => (
            <span className={`drift-badge ${tone(row)}`} key={row.id} title={row.reasonHu}>
              <span>{row.name}</span>
              <strong>{driftStatusLabelHu(row.status, row.sampleLabel)}</strong>
              {row.drawdownPct !== null ? <em className="tabular">{formatPct(row.drawdownPct)}</em> : null}
            </span>
          ))}
        </div>
      ) : (
        <p className="hint">{driftStripText(drift)}</p>
      )}
    </section>
  );
}

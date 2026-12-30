"use client";

import { formatBudapestShort, formatPct } from "@/lib/format";
import { nightWatchLabelHu, nightWatchNeedsAttention } from "@/lib/deskModules";
import type { NightWatchFeed } from "@/lib/types";

export function NightWatchBanner({ watch, killSwitchActive }: { watch: NightWatchFeed; killSwitchActive: boolean }) {
  const kill = killSwitchActive || watch.killSwitchActive;
  const label = nightWatchLabelHu(watch.status, kill);
  const attention = nightWatchNeedsAttention(watch.status, kill);
  const tone = kill || watch.status === "CRITICAL" ? "critical" : watch.status === "WARNING" ? "warning" : watch.status === "OK" ? "ok" : "idle";
  const pnl = watch.dailyPnlPct !== null ? formatPct(watch.dailyPnlPct) : "—";

  if (!attention) {
    return (
      <div className={`night-watch-strip ${tone}`} role="status">
        <span className="night-watch-strip-dot" aria-hidden="true" />
        <span>
          Night Watch: {watch.available ? label : "NINCS ADAT"} · {kill ? "KILL aktív" : "KILL kikapcsolva"} · napi PnL {pnl}
        </span>
      </div>
    );
  }

  return (
    <div className={`night-watch-banner ${tone}`} role="alert">
      <div>
        <strong>Night Watch & KILL kapcsoló</strong>
        <p className="hint">
          Csak olvasási őrség. Új pozíciót nem nyit, és automatikusan nem zár.
          {watch.updatedAtUtc ? ` · ${formatBudapestShort(watch.updatedAtUtc)}` : ""}
          {watch.dailyPnlPct !== null ? ` · napi PnL ${formatPct(watch.dailyPnlPct)}` : ""}
        </p>
        {watch.alerts.length > 0 ? (
          <ul className="night-watch-alerts">
            {watch.alerts.slice(0, 4).map((alert) => (
              <li key={`${alert.code}-${alert.messageHu}`}>{alert.messageHu}</li>
            ))}
          </ul>
        ) : (
          <p className="hint">{kill ? "A KILL kapcsoló aktív: új papírbelépés nincs." : "Figyelmet kérő állapot."}</p>
        )}
      </div>
      <span className={`badge ${tone === "ok" ? "badge-on" : tone === "idle" ? "badge-neutral" : "badge-off"}`}>{label}</span>
    </div>
  );
}

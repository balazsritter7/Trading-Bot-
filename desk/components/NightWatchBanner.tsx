"use client";

import { formatBudapestShort, formatPct } from "@/lib/format";
import { nightWatchLabelHu } from "@/lib/deskModules";
import type { NightWatchFeed } from "@/lib/types";

export function NightWatchBanner({ watch, killSwitchActive }: { watch: NightWatchFeed; killSwitchActive: boolean }) {
  const kill = killSwitchActive || watch.killSwitchActive;
  const label = nightWatchLabelHu(watch.status, kill);
  const tone = kill || watch.status === "CRITICAL" ? "critical" : watch.status === "WARNING" ? "warning" : watch.status === "OK" ? "ok" : "idle";

  if (!watch.available && !kill) {
    return (
      <div className="night-watch-banner idle">
        <div>
          <strong>Night Watch & KILL kapcsoló</strong>
          <p className="hint">A figyelő a következő 15 perces scannerfutás után írja ki az OK / FIGYELEM / KILL állapotot. Számot nem találok ki.</p>
        </div>
        <span className="badge badge-neutral">NINCS ADAT</span>
      </div>
    );
  }

  return (
    <div className={`night-watch-banner ${tone}`}>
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
          <p className="hint">Nincs aktív riasztás.</p>
        )}
      </div>
      <span className={`badge ${tone === "ok" ? "badge-on" : tone === "idle" ? "badge-neutral" : "badge-off"}`}>{label}</span>
    </div>
  );
}

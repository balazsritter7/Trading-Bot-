"use client";

import { formatBudapestShort } from "@/lib/format";
import { countdownHu, exposureLabelHu, planLabelHu } from "@/lib/deskModules";
import type { EventRadarFeed } from "@/lib/types";

export function EventRadarCard({ radar }: { radar: EventRadarFeed }) {
  if (!radar.available) {
    return (
      <section className="panel">
        <h2>Közelgő makró események</h2>
        <div className="empty-panel">Az Event Radar a következő scannerfutás után jelenik meg. Dátumot és árat nem találok ki.</div>
      </section>
    );
  }

  const events = (radar.upcomingEvents.length > 0 ? radar.upcomingEvents : radar.nextEvents).slice(0, 5);
  const exposureClass = radar.exposure === "HIGH" ? "badge-off" : radar.exposure === "MEDIUM" ? "badge-neutral" : "badge-on";

  return (
    <section className="panel">
      <div className="strategy-card-head">
        <div>
          <h2>Közelgő makró események</h2>
          <p className="hint">FOMC, US CPI és NFP a következő napokra. A terv csak olvasási: tartás, csökkentés vagy új belépés szünet. Pozíciót nem zár.</p>
        </div>
        <span className="scanner-badges">
          <span className={`badge ${exposureClass}`}>{exposureLabelHu(radar.exposure)}</span>
          <span className="badge badge-neutral">{planLabelHu(radar.plan)}</span>
        </span>
      </div>
      {radar.planNoteHu ? <p className="hint">{radar.planNoteHu}</p> : null}
      {events.length === 0 ? (
        <div className="empty-panel">A következő 7 napban nincs a naptárban szereplő magas hatású esemény.</div>
      ) : (
        <div className="calendar-list">
          {events.map((event, index) => (
            <article className={`calendar-row ${index === 0 ? "next" : ""}`} key={event.id}>
              <div>
                <span className="micro">{event.kind === "FOMC" ? "Fed" : event.kind === "CPI" ? "Infláció" : "Munkaerőpiac"}</span>
                <strong>{event.title}</strong>
                <p className="hint">
                  {event.unconfirmed ? "Meg nem erősített / feltételes dátum. " : "Hivatalos naptár. "}
                  {event.source ?? ""}
                </p>
              </div>
              <div className="calendar-when">
                <span className="tabular">{formatBudapestShort(event.releaseAtUtc)}</span>
                <span className="countdown-pill">{countdownHu(event.hoursUntil)}</span>
                {event.within24h ? <span className="badge badge-off">24 órán belül</span> : null}
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

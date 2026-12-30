"use client";

import { useState } from "react";
import { formatBudapestShort } from "@/lib/format";
import { countdownHu, exposureLabelHu, planLabelHu } from "@/lib/deskModules";
import type { EventRadarFeed } from "@/lib/types";

export function EventRadarCard({
  radar,
  defaultLimit,
  onOpenMacro,
}: {
  radar: EventRadarFeed;
  defaultLimit?: number;
  onOpenMacro?: () => void;
}) {
  const [expanded, setExpanded] = useState(false);

  if (!radar.available) {
    return (
      <section className="panel">
        <h2>Közelgő makró események</h2>
        <div className="empty-panel">Az Event Radar a következő scannerfutás után jelenik meg. Dátumot és árat nem találok ki.</div>
      </section>
    );
  }

  const allEvents = radar.upcomingEvents.length > 0 ? radar.upcomingEvents : radar.nextEvents;
  const limit = defaultLimit && !expanded ? defaultLimit : allEvents.length;
  const events = allEvents.slice(0, defaultLimit ? limit : Math.max(allEvents.length, 0));
  const hiddenCount = defaultLimit ? Math.max(0, allEvents.length - defaultLimit) : 0;
  const exposureClass = radar.exposure === "HIGH" ? "badge-off" : radar.exposure === "MEDIUM" ? "badge-neutral" : "badge-on";

  return (
    <section className="panel event-radar-card">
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
      {hiddenCount > 0 || onOpenMacro ? (
        <div className="event-radar-actions">
          {hiddenCount > 0 ? (
            <button className="text-btn" type="button" onClick={() => setExpanded((open) => !open)}>
              {expanded ? "Kevesebb esemény" : `További ${hiddenCount} esemény`}
            </button>
          ) : null}
          {onOpenMacro ? (
            <button className="text-btn" type="button" onClick={onOpenMacro}>
              Teljes Event Radar a Makró fülön
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

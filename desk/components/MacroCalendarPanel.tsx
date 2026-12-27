"use client";

import { formatBudapestShort } from "@/lib/format";
import { countdownLabel, upcomingMacroEvents } from "@/lib/macroCalendar";

export function MacroCalendarPanel() {
  const events = upcomingMacroEvents(new Date(), 5);
  if (events.length === 0) {
    return (
      <section className="panel">
        <h2>Makró naptár</h2>
        <div className="empty-panel">A 2027-es kiemelt amerikai megjelenések listája elfogyott. A naptár a hivatalos Fed- és BLS-dátumokból frissül.</div>
      </section>
    );
  }

  return (
    <section className="panel">
      <h2>Makró naptár</h2>
      <p className="hint">A következő öt kiemelt amerikai megjelenés, budapesti idő szerint. Ezek körül gyakran megugrik a piaci mozgás.</p>
      <div className="calendar-list">
        {events.map((event, index) => (
          <article className={`calendar-row ${index === 0 ? "next" : ""}`} key={event.id}>
            <div>
              <span className="micro">{event.kind === "FOMC" ? "Fed" : event.kind === "CPI" ? "Infláció" : "Munkaerőpiac"}</span>
              <strong>{event.title}</strong>
              <p className="hint">{event.note}</p>
            </div>
            <div className="calendar-when">
              <span className="tabular">{formatBudapestShort(event.releaseAtUtc)}</span>
              <span className="countdown-pill">{countdownLabel(event.releaseAtUtc)}</span>
              <span className="badge badge-off">{event.impact} hatás</span>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

export function NextMacroEventPill() {
  const next = upcomingMacroEvents(new Date(), 1)[0];
  if (!next) return null;
  return (
    <span className="status-chip" title={next.note}>
      Következő makró esemény: {next.title} · {countdownLabel(next.releaseAtUtc)}
    </span>
  );
}

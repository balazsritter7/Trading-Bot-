"use client";

import { buildGoLiveReport, type GateStatus } from "@/lib/goLive";
import type { DeskPayload } from "@/lib/types";

function gateClass(status: GateStatus): string {
  if (status === "pass") return "gate-pass";
  if (status === "fail") return "gate-fail";
  return "gate-wait";
}

function gateLabel(status: GateStatus): string {
  if (status === "pass") return "Rendben";
  if (status === "fail") return "Felülvizsgálat";
  return "Még gyűlik";
}

export function GoLiveProgress({ data }: { data: DeskPayload }) {
  const report = buildGoLiveReport(data);
  return (
    <section className="panel go-live-progress">
      <div className="strategy-card-head">
        <div>
          <h2>Papírteszt a 2027. júniusi döntésig</h2>
          <p className="hint">Hat hónap papírkereskedés után dől el, hogy jöhet-e valódi tőke. Most {report.elapsedDays} / {report.targetDays} nap telt el.</p>
        </div>
        <strong className="tabular">{Math.round(report.progressPct)}%</strong>
      </div>
      <div className="progress-track" aria-hidden="true">
        <div className="progress-fill" style={{ width: `${report.progressPct}%` }} />
      </div>
    </section>
  );
}

export function GoLivePanel({ data }: { data: DeskPayload }) {
  const report = buildGoLiveReport(data);
  return (
    <section className="panel">
      <div className="strategy-card-head">
        <div>
          <h2>Élesítésre kész? 6 hónapos mérő</h2>
          <p className="hint">A kapuk csak valós papíradatból számolnak. Ha egy mutatóhoz még kevés a történet, azt külön jelezzük, nem pótoljuk becsült számmal.</p>
        </div>
      </div>
      <GoLiveProgress data={data} />
      <div className="go-live-grid">
        {report.strategies.map((strategy) => (
          <article className="go-live-card" key={strategy.id}>
            <div className="strategy-card-head">
              <h3>{strategy.name}</h3>
              <span className={`status-pill ${strategy.status === "Kézi felülvizsgálatra kész" ? "gate-pass" : strategy.status === "Felülvizsgálat szükséges" || strategy.status === "Óvatos / Felülvizsgálat" ? "gate-fail" : "gate-wait"}`}>
                {strategy.status}
              </span>
            </div>
            <div className="gate-list">
              {strategy.gates.map((gate) => (
                <div className="gate-row" key={gate.label}>
                  <div>
                    <strong>{gate.label}</strong>
                    <p className="hint">{gate.detail}</p>
                  </div>
                  <span className={`status-pill ${gateClass(gate.status)}`}>{gateLabel(gate.status)}</span>
                </div>
              ))}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

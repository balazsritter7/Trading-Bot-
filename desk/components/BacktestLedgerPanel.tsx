"use client";

import { attackerSummaryHu, overfitGateLabelHu } from "@/lib/deskModules";
import { formatBudapestShort, formatNumber } from "@/lib/format";
import type { BacktestLedgerFeed } from "@/lib/types";

const ATTACKER_GATE_COPY =
  "Három Attacker stresszteszt: top 5 ügylet eldobása, 1 gyertyával későbbi belépés, eltolt kezdődátum (10% és 20%).";

function trialSummary(ledger: BacktestLedgerFeed): string {
  const trials = ledger.totalTrials !== null ? String(ledger.totalTrials) : "—";
  const hurdle = ledger.adjustedTStatHurdle !== null ? formatNumber(ledger.adjustedTStatHurdle, 2) : "—";
  return `Próbák összesen: ${trials} · igazított t-stat küszöb: ${hurdle}`;
}

export function BacktestLedgerPanel({ ledger }: { ledger: BacktestLedgerFeed }) {
  if (!ledger.available || ledger.entries.length === 0) {
    return (
      <section className="panel">
        <h2>Overfit Killer / Backtest napló</h2>
        <p className="hint">{trialSummary(ledger)}</p>
        <div className="empty-panel">
          Még nincs kiértékelt stratégia. A 0-token harness alapértelmezett ítélete KILL, és csak a kapuk teljesítése után ad PASS
          jelvényt, beleértve a 3× költségstresszt és a többszörös tesztelés t-stat küszöbét. {ATTACKER_GATE_COPY} A `python -m scanner.overfit_killer --demo` futtatás után itt jelennek meg a sorok.
        </div>
      </section>
    );
  }

  return (
    <section className="panel">
      <h2>Overfit Killer / Backtest napló</h2>
      <p className="hint">
        Minden kipróbált verzió megmarad, a KILL ítéletekkel együtt. Az élesítés előtti kapuk: zárolt 30% OOS, 2× és 3× költségstressz,
        Harvey-Liu-Zhu / Bonferroni t-stat küszöb, és a három Attacker teszt: top 5 ügylet eldobása, 1 gyertyával későbbi belépés, eltolt kezdődátum (10% és 20%).
      </p>
      <p className="hint">{trialSummary(ledger)}</p>
      <div className="watchlist">
        {ledger.entries.slice(0, 8).map((entry) => {
          const attackerLine = attackerSummaryHu(entry.attacker);
          return (
            <div className="watch-row ledger-row" key={`${entry.strategyId}-${entry.version}-${entry.evaluatedAtUtc ?? "na"}`}>
              <div>
                <strong>
                  {entry.strategyId} · {entry.version}
                </strong>
                <span className="micro">
                  {formatBudapestShort(entry.evaluatedAtUtc)}
                  {entry.failedGates.length > 0
                    ? ` · bukott: ${entry.failedGates.map(overfitGateLabelHu).join(", ")}`
                    : " · minden kapu megvan"}
                </span>
                {attackerLine ? <span className="micro">Attacker: {attackerLine}</span> : null}
              </div>
              <div className="watch-right">
                <span className={`badge ${entry.verdict === "PASS" ? "badge-on" : "badge-off"}`}>{entry.verdict}</span>
                <span className="tabular">
                  {entry.trades !== null ? `${entry.trades} ügylet` : "—"} · t {entry.tStat !== null ? formatNumber(entry.tStat, 2) : "—"} · OOS
                  Sharpe {entry.oosSharpe !== null ? formatNumber(entry.oosSharpe, 2) : "—"}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

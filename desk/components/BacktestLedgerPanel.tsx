"use client";

import { formatBudapestShort, formatNumber } from "@/lib/format";
import type { BacktestLedgerFeed } from "@/lib/types";

export function BacktestLedgerPanel({ ledger }: { ledger: BacktestLedgerFeed }) {
  if (!ledger.available || ledger.entries.length === 0) {
    return (
      <section className="panel">
        <h2>Overfit Killer / Backtest napló</h2>
        <div className="empty-panel">
          Még nincs kiértékelt stratégia. A 0-token harness alapértelmezett ítélete KILL, és csak a hat kapu teljesítése után ad PASS jelvényt. A
          `python -m scanner.overfit_killer --demo` futtatás után itt jelennek meg a sorok.
        </div>
      </section>
    );
  }

  return (
    <section className="panel">
      <h2>Overfit Killer / Backtest napló</h2>
      <p className="hint">Minden kipróbált verzió megmarad, a KILL ítéletekkel együtt. Az élesítés előtti kapu a zárolt 30% OOS és a 2× költségstressz.</p>
      <div className="watchlist">
        {ledger.entries.slice(0, 8).map((entry) => (
          <div className="watch-row" key={`${entry.strategyId}-${entry.version}-${entry.evaluatedAtUtc ?? "na"}`}>
            <div>
              <strong>
                {entry.strategyId} · {entry.version}
              </strong>
              <span className="micro">
                {formatBudapestShort(entry.evaluatedAtUtc)}
                {entry.failedGates.length > 0 ? ` · bukott: ${entry.failedGates.join(", ")}` : " · minden kapu megvan"}
              </span>
            </div>
            <div className="watch-right">
              <span className={`badge ${entry.verdict === "PASS" ? "badge-on" : "badge-off"}`}>{entry.verdict}</span>
              <span className="tabular">
                {entry.trades !== null ? `${entry.trades} ügylet` : "—"} · t {entry.tStat !== null ? formatNumber(entry.tStat, 2) : "—"} · OOS
                Sharpe {entry.oosSharpe !== null ? formatNumber(entry.oosSharpe, 2) : "—"}
              </span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

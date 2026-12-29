"use client";

import { formatBudapestShort, formatNumber, formatPct, formatUsd, pnlClass } from "@/lib/format";
import { skipReasonLabelHu } from "@/lib/tradeJournal";
import type { DailyRiskStatus, HyrotraderReadiness, TradeJournalBucket, TradeJournalFeed } from "@/lib/types";
import { GradePills } from "@/components/GradePills";

function BucketLine({ label, bucket }: { label: string; bucket?: TradeJournalBucket }) {
  if (!bucket || bucket.count === 0) {
    return (
      <div className="watch-row">
        <div>
          <strong>{label}</strong>
          <span className="micro">Nincs minta</span>
        </div>
        <div className="watch-right">
          <strong className="tabular">—</strong>
        </div>
      </div>
    );
  }
  return (
    <div className="watch-row">
      <div>
        <strong>{label}</strong>
        <span className="micro">
          {bucket.resolved} feloldott / {bucket.count} sor
        </span>
      </div>
      <div className="watch-right">
        <strong className={`tabular ${pnlClass(bucket.totalR)}`}>{formatNumber(bucket.totalR, 2)} R</strong>
        <span className="tabular">
          {bucket.winRatePct !== null ? `${formatNumber(bucket.winRatePct, 1)}%` : "—"} · átl.{" "}
          {bucket.avgR !== null ? formatNumber(bucket.avgR, 2) : "—"} R
        </span>
      </div>
    </div>
  );
}

export function DailyRiskBanner({ risk }: { risk: DailyRiskStatus }) {
  if (!risk.available) {
    return (
      <div className="notice">
        A napi veszteségstop állapota még nem érhető el. A papírkönyv következő futása után itt látszik a napi PnL és a
        -2,0% limit.
      </div>
    );
  }
  return (
    <div className={`daily-risk-banner ${risk.dailyStopTriggered ? "stopped" : ""}`}>
      <div>
        <strong>{risk.dailyStopTriggered ? "Napi stop aktív" : "Napi veszteségstop"}</strong>
        <p className="hint">
          Napi PnL vs {formatNumber(risk.dailyStopPct, 1).replace(".", ",")}% limit
          {risk.dayUtc ? ` · UTC nap ${risk.dayUtc}` : ""}
        </p>
      </div>
      <div className="watch-right">
        <strong className={`tabular ${pnlClass(risk.dailyPnlPct)}`}>
          {risk.dailyPnlPct !== null ? formatPct(risk.dailyPnlPct) : "—"}
        </strong>
        <span className="tabular">
          {risk.dailyPnlUsd !== null ? formatUsd(risk.dailyPnlUsd) : "—"}
          {risk.dailyStopTriggered ? ` · ${risk.blockedTodayCount} jelzés blokkolva` : ""}
        </span>
      </div>
    </div>
  );
}

export function HyrotraderReadinessCard({ readiness }: { readiness: HyrotraderReadiness }) {
  if (!readiness.available) {
    return (
      <section className="panel">
        <h2>HyroTrader Two-Step Readiness (Márciusi indulás)</h2>
        <div className="empty-panel">A readiness scorecard a következő scanner papír-futás után jelenik meg. Számot nem találok ki.</div>
      </section>
    );
  }
  const tone = readiness.status === "PASS" ? "pass" : readiness.status === "BREACH" ? "fail" : "wait";
  return (
    <section className="panel hyro-card">
      <div className="strategy-card-head">
        <div>
          <h2>HyroTrader Two-Step Readiness (Márciusi indulás)</h2>
          <p className="hint">0-token papírmetrikák a Two-Step szabályokhoz. A számok a mentett paper bookból jönnek.</p>
        </div>
        <span className={`grade-badge ${tone}`}>{readiness.status ?? "FIGYELEM"}</span>
      </div>
      <div className="kpi-grid setup-kpis">
        <div className="kpi">
          <div className="label">Hozam vs Phase 1 / 2</div>
          <div className={`value ${pnlClass(readiness.cumulativeReturnPct)}`}>
            {readiness.cumulativeReturnPct !== null ? formatPct(readiness.cumulativeReturnPct) : "—"}
          </div>
          <div className="sub">
            Cél +{formatNumber(readiness.phase1TargetPct, 0)}% / +{formatNumber(readiness.phase2TargetPct, 0)}%
          </div>
        </div>
        <div className="kpi">
          <div className="label">Legrosszabb napi DD</div>
          <div className={`value ${pnlClass(readiness.worstDailyDdPct)}`}>
            {readiness.worstDailyDdPct !== null ? formatPct(readiness.worstDailyDdPct) : "—"}
          </div>
          <div className="sub">
            Two-Step {formatNumber(readiness.dailyDdLimitPct, 1)}% · Core {formatNumber(readiness.coreDailyDdLimitPct, 1)}%
          </div>
        </div>
        <div className="kpi">
          <div className="label">Statikus DD a $10 000-től</div>
          <div className={`value ${pnlClass(readiness.worstStaticDdPct)}`}>
            {readiness.worstStaticDdPct !== null ? formatPct(readiness.worstStaticDdPct) : "—"}
          </div>
          <div className="sub">Limit {formatNumber(readiness.staticDdLimitPct, 1)}%</div>
        </div>
        <div className="kpi">
          <div className="label">Kereskedési napok</div>
          <div className="value">
            {readiness.tradingDays !== null ? readiness.tradingDays : "—"} / {readiness.minTradingDays}
          </div>
        </div>
        <div className="kpi">
          <div className="label">Nyitott notional</div>
          <div className="value">{readiness.openNotionalUsd !== null ? formatUsd(readiness.openNotionalUsd) : "—"}</div>
          <div className="sub">
            Plafon {readiness.notionalCapUsd !== null ? formatUsd(readiness.notionalCapUsd) : "$20 000"} ·{" "}
            {readiness.notionalMultiplier !== null ? `${formatNumber(readiness.notionalMultiplier, 2)}×` : "—"}
          </div>
        </div>
      </div>
      {readiness.notes.length > 0 ? <p className="hint">{readiness.notes.join(" ")}</p> : null}
    </section>
  );
}

export function TradeJournalPanel({
  journal,
  dailyRisk,
  onOpenSymbol,
}: {
  journal: TradeJournalFeed;
  dailyRisk: DailyRiskStatus;
  onOpenSymbol?: (symbol: string, barTimeUtc: string | null) => void;
}) {
  const grades = ["PASS", "WAIT", "FAIL"];
  const skipReasons = Object.keys(journal.stats.bySkipReason);
  return (
    <section className="panel trade-journal">
      <div className="strategy-card-head">
        <div>
          <h2>Napló / Tanulás</h2>
          <p className="hint">
            Megkötött és kihagyott setupok, 0 AI tokennel. A kihagyott jelek hipotetikus eredménye csak a jelzés utáni
            gyertyákból készül.
          </p>
        </div>
        <div className="news-status">
          <span className="status-chip">{journal.live ? "Napló él" : "A napló most nem érhető el"}</span>
          <span className="tabular muted">Frissítve: {formatBudapestShort(journal.updatedAtUtc)}</span>
        </div>
      </div>
      <DailyRiskBanner risk={dailyRisk} />
      <div className="kpi-grid setup-kpis">
        <div className="kpi">
          <div className="label">Megkötött</div>
          <div className="value">{journal.stats.takenCount}</div>
        </div>
        <div className="kpi">
          <div className="label">Kihagyott</div>
          <div className="value">{journal.stats.skippedCount}</div>
        </div>
        <div className="kpi">
          <div className="label">Szűrő megfogott</div>
          <div className={`value ${pnlClass(journal.stats.filterSavedR)}`}>{formatNumber(journal.stats.filterSavedR, 2)} R</div>
        </div>
        <div className="kpi">
          <div className="label">Kihagyott lehetőség</div>
          <div className={`value ${pnlClass(-journal.stats.missedOpportunityR)}`}>
            {formatNumber(journal.stats.missedOpportunityR, 2)} R
          </div>
        </div>
      </div>
      <div className="learning-cards">
        <article className="learning-card">
          <span className="micro">Mi segít</span>
          <p>{journal.learning.helpsHu}</p>
        </article>
        <article className="learning-card">
          <span className="micro">Mi árt</span>
          <p>{journal.learning.hurtsHu}</p>
        </article>
        <article className="learning-card">
          <span className="micro">Következő javaslat</span>
          <p>{journal.learning.nextHu}</p>
        </article>
      </div>
      <p className="hint">{journal.learning.sampleNoteHu}</p>
      <h3>Eredmény PASS / WAIT / FAIL szerint</h3>
      <div className="watchlist">
        {grades.map((grade) => (
          <BucketLine key={grade} label={grade} bucket={journal.stats.byGrade[grade]} />
        ))}
      </div>
      <h3>Kihagyási okok</h3>
      {skipReasons.length === 0 ? (
        <div className="empty-panel">Még nincs kihagyott setup a naplóban.</div>
      ) : (
        <div className="watchlist">
          {skipReasons.map((reason) => (
            <BucketLine key={reason} label={skipReasonLabelHu(reason)} bucket={journal.stats.bySkipReason[reason]} />
          ))}
        </div>
      )}
      <h3>Legutóbbi naplóbejegyzések</h3>
      {journal.entries.length === 0 ? (
        <div className="empty-panel">
          {journal.live
            ? "A napló üres. A következő scanner futás után itt jelennek meg a megkötött és kihagyott setupok."
            : "A trade_journal.json még nem készült el."}
        </div>
      ) : (
        <div className="scan-list">
          {journal.entries.slice(0, 12).map((entry) => {
            const r = entry.status === "TAKEN" ? entry.rMultiple : entry.hypotheticalR;
            return (
              <article className="scan-row" key={entry.id}>
                <div className="scan-row-bar">
                  <button
                    className="scan-row-main"
                    type="button"
                    onClick={() => onOpenSymbol?.(entry.symbol, entry.barTimeUtc)}
                  >
                    <span className="scan-left">
                      <strong>{entry.symbol}</strong>
                      <span className={`dir-badge ${entry.direction === "SHORT" ? "down" : "up"}`}>{entry.direction}</span>
                      <span className="status-chip">{entry.status === "TAKEN" ? "MEGKÖTVE" : "KIHAGYVA"}</span>
                    </span>
                    <span className="scan-mid tabular">{entry.outcome ?? "OPEN"}</span>
                    <span className={`scan-right tabular ${pnlClass(r)}`}>{r !== null ? `${formatNumber(r, 2)} R` : "—"}</span>
                  </button>
                </div>
                <div className="scan-detail">
                  <GradePills
                    grade={entry.grade}
                    dailyTrend={entry.dailyTrend}
                    h4Trend={entry.h4Trend}
                    inMidRange={entry.inMidRange}
                  />
                  <p className="hint">
                    {entry.status === "SKIPPED" ? skipReasonLabelHu(entry.skipReason) : "Papírkötés"}
                    {entry.timestampUtc ? ` · ${formatBudapestShort(entry.timestampUtc)}` : ""}
                    {entry.status === "SKIPPED" ? " · hipotetikus eredmény" : ""}
                  </p>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

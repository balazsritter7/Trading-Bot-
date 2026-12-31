import type {
  BacktestAttacker,
  BacktestAttackerGate,
  BacktestLedgerEntry,
  BacktestLedgerFeed,
  BacktestShiftedWindow,
  EventRadarEvent,
  EventRadarExposure,
  EventRadarFeed,
  EventRadarPlan,
  NightWatchAlert,
  NightWatchFeed,
  NightWatchStatus,
} from "./types";

function num(value: unknown): number | null {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function asExposure(value: unknown): EventRadarExposure | null {
  return value === "HIGH" || value === "MEDIUM" || value === "LOW" ? value : null;
}

function asPlan(value: unknown): EventRadarPlan | null {
  return value === "HOLD" || value === "TRIM" || value === "PAUSE_NEW_ENTRIES" ? value : null;
}

function asWatchStatus(value: unknown): NightWatchStatus | null {
  return value === "OK" || value === "WARNING" || value === "CRITICAL" ? value : null;
}

function normalizeEvent(raw: Record<string, unknown>): EventRadarEvent | null {
  const kind = str(raw.kind);
  const id = str(raw.id) ?? (kind && str(raw.date) ? `${kind}-${raw.date}` : null);
  if (!id || !kind) return null;
  return {
    id,
    kind,
    title: str(raw.title) ?? kind,
    date: str(raw.date),
    releaseAtUtc: str(raw.release_at_utc),
    unconfirmed: Boolean(raw.unconfirmed),
    hoursUntil: num(raw.hours_until),
    within24h: Boolean(raw.within_24h),
    within7d: Boolean(raw.within_7d),
    source: str(raw.source),
  };
}

export function emptyEventRadar(): EventRadarFeed {
  return {
    available: false,
    updatedAtUtc: null,
    calendarSource: null,
    exposure: null,
    plan: null,
    planNoteHu: null,
    within24h: false,
    hoursToNext: null,
    upcomingEvents: [],
    nextEvents: [],
    openPositionCount: 0,
    relevantPositionCount: 0,
  };
}

export function normalizeEventRadar(raw: unknown): EventRadarFeed {
  if (!raw || typeof raw !== "object") return emptyEventRadar();
  const row = raw as Record<string, unknown>;
  const upcoming = Array.isArray(row.upcoming_events)
    ? row.upcoming_events.flatMap((item) => {
        const event = item && typeof item === "object" ? normalizeEvent(item as Record<string, unknown>) : null;
        return event ? [event] : [];
      })
    : [];
  const next = Array.isArray(row.next_events)
    ? row.next_events.flatMap((item) => {
        const event = item && typeof item === "object" ? normalizeEvent(item as Record<string, unknown>) : null;
        return event ? [event] : [];
      })
    : [];
  return {
    available: true,
    updatedAtUtc: str(row.updated_at_utc),
    calendarSource: str(row.calendar_source),
    exposure: asExposure(row.exposure),
    plan: asPlan(row.plan),
    planNoteHu: str(row.plan_note_hu),
    within24h: Boolean(row.within_24h),
    hoursToNext: num(row.hours_to_next),
    upcomingEvents: upcoming,
    nextEvents: next.length > 0 ? next : upcoming,
    openPositionCount: num(row.open_position_count) ?? 0,
    relevantPositionCount: num(row.relevant_position_count) ?? 0,
  };
}

export function emptyNightWatch(): NightWatchFeed {
  return {
    available: false,
    updatedAtUtc: null,
    status: null,
    killSwitchActive: false,
    alerts: [],
    dailyPnlPct: null,
  };
}

export function normalizeNightWatch(raw: unknown, killSwitchActive = false): NightWatchFeed {
  if (!raw || typeof raw !== "object") {
    return { ...emptyNightWatch(), killSwitchActive };
  }
  const row = raw as Record<string, unknown>;
  const alerts: NightWatchAlert[] = Array.isArray(row.alerts)
    ? row.alerts.flatMap((item) => {
        if (!item || typeof item !== "object") return [];
        const alert = item as Record<string, unknown>;
        const code = str(alert.code);
        if (!code) return [];
        return [
          {
            code,
            severity: str(alert.severity) ?? "WARNING",
            message: str(alert.message) ?? code,
            messageHu: str(alert.message_hu) ?? str(alert.message) ?? code,
          },
        ];
      })
    : [];
  return {
    available: true,
    updatedAtUtc: str(row.updated_at_utc),
    status: asWatchStatus(row.status),
    killSwitchActive: Boolean(row.kill_switch_active) || killSwitchActive,
    alerts,
    dailyPnlPct: num(row.daily_pnl_pct),
  };
}

export function emptyBacktestLedger(): BacktestLedgerFeed {
  return { available: false, updatedAtUtc: null, entries: [] };
}

const OVERFIT_GATE_LABELS_HU: Record<string, string> = {
  reproducibility_drift: "reprodukálhatóság",
  min_sample_size: "mintaméret",
  t_stat: "t-statisztika",
  deflated_sharpe: "deflált Sharpe",
  locked_oos: "zárolt OOS",
  stress_2x_costs: "2× költségstressz",
  drop_top_5_trades: "top 5 ügylet nélkül",
  delayed_entry_1bar: "1 gyertyás késleltetés",
  shifted_start_date: "eltolt kezdődátum",
};

export function overfitGateLabelHu(gate: string): string {
  return OVERFIT_GATE_LABELS_HU[gate] ?? gate;
}

function asBool(value: unknown): boolean | null {
  return typeof value === "boolean" ? value : null;
}

function normalizeAttackerGate(raw: unknown): BacktestAttackerGate | null {
  if (!raw || typeof raw !== "object") return null;
  const row = raw as Record<string, unknown>;
  return {
    passed: asBool(row.passed),
    totalReturn: num(row.total_return),
    sharpe: num(row.sharpe),
  };
}

function normalizeShiftedWindows(raw: unknown): BacktestShiftedWindow[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const row = item as Record<string, unknown>;
    return [
      {
        dropFraction: num(row.drop_fraction),
        totalReturn: num(row.total_return),
        sharpe: num(row.sharpe),
        passed: asBool(row.passed),
      },
    ];
  });
}

export function normalizeBacktestAttacker(raw: unknown): BacktestAttacker | null {
  if (!raw || typeof raw !== "object") return null;
  const row = raw as Record<string, unknown>;
  const shifted = row.shifted_start_date && typeof row.shifted_start_date === "object" ? (row.shifted_start_date as Record<string, unknown>) : null;
  const attacker: BacktestAttacker = {
    dropTop5Trades: normalizeAttackerGate(row.drop_top_5_trades),
    delayedEntry1Bar: normalizeAttackerGate(row.delayed_entry_1bar),
    shiftedStartDate: shifted
      ? {
          passed: asBool(shifted.passed),
          windows: normalizeShiftedWindows(shifted.windows),
        }
      : null,
  };
  if (!attacker.dropTop5Trades && !attacker.delayedEntry1Bar && !attacker.shiftedStartDate) return null;
  return attacker;
}

export function attackerSummaryHu(attacker: BacktestAttacker | null): string | null {
  if (!attacker) return null;
  const mark = (passed: boolean | null) => (passed === true ? "PASS" : passed === false ? "KILL" : "—");
  return [
    `top 5 ügylet nélkül ${mark(attacker.dropTop5Trades?.passed ?? null)}`,
    `1 gyertyás késleltetés ${mark(attacker.delayedEntry1Bar?.passed ?? null)}`,
    `eltolt kezdődátum ${mark(attacker.shiftedStartDate?.passed ?? null)}`,
  ].join(" · ");
}

export function normalizeBacktestLedger(raw: unknown): BacktestLedgerFeed {
  if (!raw || typeof raw !== "object") return emptyBacktestLedger();
  const row = raw as Record<string, unknown>;
  const entries: BacktestLedgerEntry[] = Array.isArray(row.entries)
    ? row.entries.flatMap((item) => {
        if (!item || typeof item !== "object") return [];
        const entry = item as Record<string, unknown>;
        const strategyId = str(entry.strategy_id);
        if (!strategyId) return [];
        const metrics = entry.metrics && typeof entry.metrics === "object" ? (entry.metrics as Record<string, unknown>) : {};
        const oos = entry.locked_oos && typeof entry.locked_oos === "object" ? (entry.locked_oos as Record<string, unknown>) : {};
        const verdict = entry.verdict === "PASS" ? "PASS" : "KILL";
        const attackerRaw = entry.attacker ?? (entry.gates && typeof entry.gates === "object" ? entry.gates : null);
        return [
          {
            evaluatedAtUtc: str(entry.evaluated_at_utc),
            strategyId,
            version: str(entry.version) ?? "—",
            verdict,
            failedGates: Array.isArray(entry.failed_gates) ? entry.failed_gates.map(String) : [],
            trades: num(metrics.trades),
            tStat: num(metrics.t_stat),
            sharpe: num(metrics.sharpe),
            oosSharpe: num(oos.sharpe),
            oosReturnPct: num(oos.total_return_pct),
            attacker: normalizeBacktestAttacker(attackerRaw),
          },
        ];
      })
    : [];
  return {
    available: true,
    updatedAtUtc: str(row.updated_at_utc),
    entries: entries.slice().reverse(),
  };
}

export function exposureLabelHu(exposure: EventRadarExposure | null): string {
  if (exposure === "HIGH") return "MAGAS";
  if (exposure === "MEDIUM") return "KÖZEPES";
  if (exposure === "LOW") return "ALACSONY";
  return "—";
}

export function planLabelHu(plan: EventRadarPlan | null): string {
  if (plan === "PAUSE_NEW_ENTRIES") return "ÚJ BELÉPÉS SZÜNET";
  if (plan === "TRIM") return "CSÖKKENTÉS";
  if (plan === "HOLD") return "TARTÁS";
  return "—";
}

export function nightWatchLabelHu(status: NightWatchStatus | null, kill: boolean): string {
  if (kill) return "KILL AKTÍV";
  if (status === "CRITICAL") return "KRITIKUS";
  if (status === "WARNING") return "FIGYELEM";
  if (status === "OK") return "OK";
  return "NINCS ADAT";
}

export function nightWatchNeedsAttention(status: NightWatchStatus | null, kill: boolean): boolean {
  return kill || status === "WARNING" || status === "CRITICAL";
}

export function countdownHu(hoursUntil: number | null): string {
  if (hoursUntil === null || !Number.isFinite(hoursUntil)) return "—";
  if (hoursUntil <= 0) return "Most";
  if (hoursUntil < 24) return `${Math.max(1, Math.round(hoursUntil))} óra múlva`;
  const days = Math.round(hoursUntil / 24);
  if (days <= 1) return "Holnap";
  return `${days} nap múlva`;
}

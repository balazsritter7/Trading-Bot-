import type { DeskPayload, EquityPoint, HlTrade } from "./types";

export const PAPER_START = "2026-12-22";
export const PAPER_TARGET = "2027-06-22";
export const PAPER_TARGET_DAYS = 182;
export const CLOSED_TRADE_TARGET = 50;
export const MAX_DRAWDOWN_LIMIT = 20;
export const PROFIT_FACTOR_MIN = 1.3;
export const SHARPE_MIN = 1.2;
const MIN_SHARPE_POINTS = 20;

export type GateStatus = "pass" | "fail" | "collecting";

export type GoLiveGate = {
  label: string;
  detail: string;
  status: GateStatus;
};

export type GoLiveStrategy = {
  id: "vmaster" | "hyperliquid" | "scanner";
  name: string;
  status: "Adatgyűjtés alatt" | "Óvatos / Felülvizsgálat" | "Felülvizsgálat szükséges" | "Kézi felülvizsgálatra kész";
  gates: GoLiveGate[];
};

export type GoLiveReport = {
  elapsedDays: number;
  targetDays: number;
  progressPct: number;
  targetLabel: string;
  strategies: GoLiveStrategy[];
};

function budapestToday(now = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Budapest",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

function daysBetween(start: string, end: string): number {
  return Math.round((Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 86_400_000);
}

export function targetDaysBetween(start: string, end: string): number {
  return daysBetween(start, end);
}

function profitFactor(trades: HlTrade[]): number | null {
  const closed = trades.filter((trade) => trade.realizedPnlUsd !== 0);
  if (closed.length < 10) return null;
  const gains = closed.filter((trade) => trade.realizedPnlUsd > 0).reduce((sum, trade) => sum + trade.realizedPnlUsd, 0);
  const losses = Math.abs(
    closed.filter((trade) => trade.realizedPnlUsd < 0).reduce((sum, trade) => sum + trade.realizedPnlUsd, 0),
  );
  if (losses <= 0) return null;
  return gains / losses;
}

function sharpeFromCurve(points: EquityPoint[], periodsPerYear: number): number | null {
  if (points.length < MIN_SHARPE_POINTS) return null;
  const returns: number[] = [];
  for (let i = 1; i < points.length; i += 1) {
    const prev = points[i - 1].equityUsd;
    const next = points[i].equityUsd;
    if (prev > 0 && Number.isFinite(prev) && Number.isFinite(next)) {
      returns.push(next / prev - 1);
    }
  }
  if (returns.length < MIN_SHARPE_POINTS - 1) return null;
  const mean = returns.reduce((sum, value) => sum + value, 0) / returns.length;
  const variance = returns.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (returns.length - 1);
  const std = Math.sqrt(variance);
  if (!Number.isFinite(std) || std <= 1e-12) return null;
  return (mean / std) * Math.sqrt(periodsPerYear);
}

function drawdownGate(maxDrawdownPct: number | null): GoLiveGate {
  if (maxDrawdownPct === null || !Number.isFinite(maxDrawdownPct)) {
    return {
      label: "Legnagyobb visszaesés",
      detail: "Még gyűlik az adat",
      status: "collecting",
    };
  }
  const depth = Math.abs(maxDrawdownPct);
  return {
    label: "Legnagyobb visszaesés",
    detail: `${depth.toFixed(2).replace(".", ",")}% · cél: 20% alatt`,
    status: depth < MAX_DRAWDOWN_LIMIT ? "pass" : "fail",
  };
}

function tradeGate(closed: number | null): GoLiveGate {
  if (closed === null) {
    return { label: "Lezárt kötések", detail: "Még gyűlik az adat", status: "collecting" };
  }
  return {
    label: "Lezárt kötések",
    detail: `${closed} / ${CLOSED_TRADE_TARGET}`,
    status: closed >= CLOSED_TRADE_TARGET ? "pass" : "collecting",
  };
}

function ratioGate(label: string, value: number | null, minimum: number): GoLiveGate {
  if (value === null || !Number.isFinite(value)) {
    return { label, detail: "Még gyűlik az adat", status: "collecting" };
  }
  return {
    label,
    detail: `${value.toFixed(2).replace(".", ",")} · cél: ${String(minimum).replace(".", ",")} fölött`,
    status: value > minimum ? "pass" : "fail",
  };
}

function overallStatus(gates: GoLiveGate[], periodComplete: boolean): GoLiveStrategy["status"] {
  if (gates.some((gate) => gate.status === "fail")) return "Felülvizsgálat szükséges";
  if (!periodComplete || gates.some((gate) => gate.status === "collecting")) return "Adatgyűjtés alatt";
  return "Kézi felülvizsgálatra kész";
}

export function buildGoLiveReport(data: DeskPayload, now = new Date()): GoLiveReport {
  const today = budapestToday(now);
  const elapsedDays = Math.max(0, Math.min(PAPER_TARGET_DAYS, daysBetween(PAPER_START, today)));
  const periodComplete = daysBetween(today, PAPER_TARGET) <= 0;
  const progressPct = Math.max(0, Math.min(100, (elapsedDays / PAPER_TARGET_DAYS) * 100));

  const hlFactor = data.hyperliquid.closedTrades >= 10 ? profitFactor(data.hyperliquid.trades) : null;
  const hlSharpe = sharpeFromCurve(data.hyperliquid.equityCurve, 365);
  const vmSharpe =
    data.vmaster.reconciliationStatus === "Egyeztetve"
      ? sharpeFromCurve(
          data.vmaster.equityCurve.filter((point) => Number.isFinite(point.equityUsd)),
          252,
        )
      : null;

  const hlGates: GoLiveGate[] = [
    {
      label: "Tesztidőszak",
      detail: `${elapsedDays} / ${PAPER_TARGET_DAYS} nap`,
      status: periodComplete ? "pass" : "collecting",
    },
    drawdownGate(data.hyperliquid.maxDrawdownPct),
    tradeGate(data.hyperliquid.closedTrades),
    ratioGate("Profit faktor", hlFactor, PROFIT_FACTOR_MIN),
    ratioGate("Sharpe", hlSharpe, SHARPE_MIN),
  ];

  const vmGates: GoLiveGate[] = [
    {
      label: "Tesztidőszak",
      detail: `${elapsedDays} / ${PAPER_TARGET_DAYS} nap`,
      status: periodComplete ? "pass" : "collecting",
    },
    drawdownGate(data.vmaster.maxDrawdownPct),
    tradeGate(null),
    ratioGate("Profit faktor", null, PROFIT_FACTOR_MIN),
    ratioGate("Sharpe", vmSharpe, SHARPE_MIN),
  ];

  const scannerGates: GoLiveGate[] = [
    {
      label: "Tesztidőszak",
      detail: `${elapsedDays} / ${PAPER_TARGET_DAYS} nap`,
      status: periodComplete ? "pass" : "collecting",
    },
    drawdownGate(data.scanner.paper.available ? data.strategies.find((item) => item.id === "scanner")?.maxDrawdownPct ?? null : null),
    tradeGate(data.scanner.paper.available ? data.scanner.paper.closedTrades : null),
    ratioGate("Profit faktor", null, PROFIT_FACTOR_MIN),
    ratioGate("Sharpe", null, SHARPE_MIN),
  ];

  return {
    elapsedDays,
    targetDays: PAPER_TARGET_DAYS,
    progressPct,
    targetLabel: data.countdown.targetLabel,
    strategies: [
      {
        id: "hyperliquid",
        name: "Hyperliquid RS Long/Short",
        status: overallStatus(hlGates, periodComplete),
        gates: hlGates,
      },
      {
        id: "vmaster",
        name: "V-Master Turbo",
        status: overallStatus(vmGates, periodComplete),
        gates: vmGates,
      },
      {
        id: "scanner",
        name: "Volume Spike Scanner papírkönyv",
        status: overallStatus(scannerGates, periodComplete),
        gates: scannerGates,
      },
    ],
  };
}

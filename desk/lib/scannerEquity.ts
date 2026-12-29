import type { EquityPoint } from "./types";

export type ScannerEquityHistoryRow = {
  timestamp_utc?: string;
  equity_usd?: number;
};

export type ScannerEquityBook = {
  paper_trading_only?: boolean;
  starting_equity_usd?: number;
  equity_usd?: number;
  peak_equity_usd?: number;
  created_at_utc?: string;
  updated_at_utc?: string;
  equity_history?: ScannerEquityHistoryRow[];
};

const DEFAULT_STARTING_EQUITY_USD = 10_000;

function finiteNumber(value: unknown): number | null {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}

function point(
  timestampUtc: string,
  equityUsd: number,
  start: number,
  peak: number,
): EquityPoint {
  return {
    timestampUtc,
    equityUsd,
    returnPct: start !== 0 ? ((equityUsd - start) / start) * 100 : 0,
    drawdownPct: peak > 0 ? ((equityUsd - peak) / peak) * 100 : 0,
    regime: "",
  };
}

export function scannerStartingEquityUsd(book: ScannerEquityBook | null | undefined): number {
  const start = finiteNumber(book?.starting_equity_usd);
  return start !== null && start > 0 ? start : DEFAULT_STARTING_EQUITY_USD;
}

export function buildScannerEquityCurve(book: ScannerEquityBook | null | undefined): EquityPoint[] {
  if (!book || book.paper_trading_only === false) return [];

  const start = scannerStartingEquityUsd(book);
  const live = finiteNumber(book.equity_usd);
  const history = (book.equity_history ?? [])
    .map((row) => ({
      timestampUtc: typeof row.timestamp_utc === "string" ? row.timestamp_utc : "",
      equityUsd: finiteNumber(row.equity_usd),
    }))
    .filter((row) => row.timestampUtc && row.equityUsd !== null)
    .sort((a, b) => a.timestampUtc.localeCompare(b.timestampUtc));

  const points: EquityPoint[] = [];
  let peak = Math.max(finiteNumber(book.peak_equity_usd) ?? 0, start);

  if (history.length === 0) {
    const stamp = book.created_at_utc ?? book.updated_at_utc;
    if (stamp) {
      peak = Math.max(peak, start);
      points.push(point(stamp, start, start, peak));
    }
  } else {
    for (const row of history) {
      peak = Math.max(peak, row.equityUsd as number);
      points.push(point(row.timestampUtc, row.equityUsd as number, start, peak));
    }
  }

  if (live !== null) {
    const last = points[points.length - 1];
    if (!last || Math.abs(last.equityUsd - live) > 0.5) {
      peak = Math.max(peak, live);
      const stamp = book.updated_at_utc ?? last?.timestampUtc ?? new Date().toISOString();
      if (!last || last.timestampUtc !== stamp) {
        points.push(point(stamp, live, start, peak));
      } else {
        points[points.length - 1] = point(stamp, live, start, peak);
      }
    }
  }

  return points;
}

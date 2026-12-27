export type LedgerFill = {
  timestampUtc: string;
  coin: string;
  side: string;
  qty: number;
  fillPx: number;
  feeUsd: number;
  realizedPnlUsd: number;
  reason: string;
  strategy?: string;
  eventId?: string;
};

export type ClosedTrade = {
  coin: string;
  strategy: string;
  openedAtUtc: string;
  closedAtUtc: string;
  side: string;
  qty: number;
  grossPnlUsd: number;
  feesUsd: number;
  fundingUsd: number | null;
  netPnlUsd: number | null;
  fillCount: number;
  partialReductions: number;
};

export type LedgerResult = {
  executionCount: number;
  nonzeroRealizationCount: number;
  partialReductionCount: number;
  closedTrades: ClosedTrade[];
  openPositions: Record<string, number>;
  winningClosed: number;
  winRatePct: number | null;
  profitFactor: number | null;
  sampleNote: string;
  fundingComplete: boolean;
  grossClosedPnlUsd: number;
};

const QTY_EPS = 1e-9;
const STRATEGY = "hyperliquid_core12_rs";

function signedQty(side: string, qty: number): number {
  const upper = side.trim().toUpperCase();
  return upper === "SELL" || upper === "SHORT" ? -Math.abs(qty) : Math.abs(qty);
}

function eventId(fill: LedgerFill): string {
  if (fill.eventId) return fill.eventId;
  return [
    fill.timestampUtc,
    fill.coin,
    fill.side,
    fill.qty.toFixed(10),
    fill.fillPx.toFixed(10),
    fill.reason,
    fill.realizedPnlUsd.toFixed(10),
  ].join("|");
}

export function reconstructLedger(rows: LedgerFill[]): LedgerResult {
  const seen = new Set<string>();
  const fills = rows
    .filter((row) => {
      const id = eventId(row);
      if (seen.has(id)) return false;
      seen.add(id);
      return true;
    })
    .slice()
    .sort((a, b) => a.timestampUtc.localeCompare(b.timestampUtc) || a.coin.localeCompare(b.coin) || eventId(a).localeCompare(eventId(b)));

  const qty = new Map<string, number>();
  const avgPx = new Map<string, number>();
  const meta = new Map<string, { openedAtUtc: string; side: string; qty: number; gross: number; fees: number; fills: number; partials: number }>();
  const closed: ClosedTrade[] = [];
  let nonzero = 0;
  let partials = 0;

  for (const fill of fills) {
    if (Math.abs(fill.realizedPnlUsd) > 0) nonzero += 1;
    const key = `${fill.strategy ?? STRATEGY}::${fill.coin}`;
    let remaining = signedQty(fill.side, fill.qty);
    let feeLeft = fill.feeUsd;
    while (Math.abs(remaining) > QTY_EPS) {
      const prev = qty.get(key) ?? 0;
      if (Math.abs(prev) <= QTY_EPS) {
        qty.set(key, remaining);
        avgPx.set(key, fill.fillPx);
        meta.set(key, {
          openedAtUtc: fill.timestampUtc,
          side: remaining > 0 ? "Long" : "Short",
          qty: Math.abs(remaining),
          gross: 0,
          fees: feeLeft,
          fills: 1,
          partials: 0,
        });
        break;
      }
      if (prev * remaining > 0) {
        const next = prev + remaining;
        avgPx.set(key, (Math.abs(prev) * (avgPx.get(key) ?? fill.fillPx) + Math.abs(remaining) * fill.fillPx) / Math.abs(next));
        qty.set(key, next);
        const current = meta.get(key)!;
        current.qty = Math.abs(next);
        current.fees += feeLeft;
        current.fills += 1;
        break;
      }
      const closeQty = Math.min(Math.abs(prev), Math.abs(remaining));
      const portion = closeQty / Math.abs(remaining);
      const feePart = feeLeft * portion;
      const sign = prev > 0 ? 1 : -1;
      const gross = sign * closeQty * (fill.fillPx - (avgPx.get(key) ?? fill.fillPx));
      const current = meta.get(key)!;
      current.gross += gross;
      current.fees += feePart;
      current.fills += 1;
      const next = prev + (remaining > 0 ? closeQty : -closeQty);
      remaining -= remaining > 0 ? closeQty : -closeQty;
      feeLeft -= feePart;
      if (Math.abs(next) <= QTY_EPS) {
        closed.push({
          coin: fill.coin,
          strategy: fill.strategy ?? STRATEGY,
          openedAtUtc: current.openedAtUtc,
          closedAtUtc: fill.timestampUtc,
          side: current.side,
          qty: current.qty,
          grossPnlUsd: current.gross,
          feesUsd: current.fees,
          fundingUsd: null,
          netPnlUsd: null,
          fillCount: current.fills,
          partialReductions: current.partials,
        });
        qty.set(key, 0);
        avgPx.delete(key);
        meta.delete(key);
      } else {
        current.partials += 1;
        partials += 1;
        qty.set(key, next);
        current.qty = Math.abs(next);
      }
    }
  }

  const openPositions: Record<string, number> = {};
  for (const [key, amount] of qty.entries()) {
    if (Math.abs(amount) > QTY_EPS) openPositions[key.split("::")[1]] = amount;
  }
  const wins = closed.filter((trade) => trade.grossPnlUsd > 0);
  const losses = closed.filter((trade) => trade.grossPnlUsd < 0);
  let profitFactor: number | null = null;
  if (closed.length >= 10 && losses.length > 0) {
    const gain = wins.reduce((sum, trade) => sum + trade.grossPnlUsd, 0);
    const loss = Math.abs(losses.reduce((sum, trade) => sum + trade.grossPnlUsd, 0));
    profitFactor = loss > 0 ? gain / loss : null;
  }
  return {
    executionCount: fills.length,
    nonzeroRealizationCount: nonzero,
    partialReductionCount: partials,
    closedTrades: closed,
    openPositions,
    winningClosed: wins.length,
    winRatePct: closed.length > 0 ? (wins.length / closed.length) * 100 : null,
    profitFactor,
    sampleNote: closed.length > 0 && closed.length < 10 ? "kis minta" : "",
    fundingComplete: false,
    grossClosedPnlUsd: closed.reduce((sum, trade) => sum + trade.grossPnlUsd, 0),
  };
}

export function equityIdentity(
  starting: number,
  realizedGross: number,
  fees: number,
  funding: number,
  unrealized: number,
): number {
  return starting + realizedGross - fees + funding + unrealized;
}

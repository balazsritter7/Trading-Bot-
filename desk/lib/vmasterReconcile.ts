export function reconstructFilledPositions(
  orders: Array<{ symbol: string; side: string; qty: number; status?: string; filledQty?: number }>,
): Record<string, number> {
  const qty: Record<string, number> = {};
  for (const order of orders) {
    const status = (order.status ?? "").toLowerCase();
    if (status !== "filled" && status !== "partially_filled") continue;
    const filled = order.filledQty ?? (status === "filled" ? order.qty : 0);
    if (!filled) continue;
    const signed = order.side.toLowerCase() === "sell" ? -Math.abs(filled) : Math.abs(filled);
    qty[order.symbol] = (qty[order.symbol] ?? 0) + signed;
    if (Math.abs(qty[order.symbol]) < 1e-12) delete qty[order.symbol];
  }
  return qty;
}

export function detectEquityBreaks(
  history: Array<{ date: string; equity: number; brokerConfirmedLoss?: boolean; accountId?: string }>,
): Array<{ date: string; reason: string }> {
  const breaks: Array<{ date: string; reason: string }> = [];
  for (let i = 1; i < history.length; i += 1) {
    const prev = history[i - 1];
    const row = history[i];
    if (row.accountId && prev.accountId && row.accountId !== prev.accountId) {
      breaks.push({ date: row.date, reason: "account_change" });
      continue;
    }
    const ratio = prev.equity > 0 ? row.equity / prev.equity : Number.NaN;
    if (Number.isFinite(ratio) && (ratio < 0.5 || ratio > 2) && !row.brokerConfirmedLoss) {
      breaks.push({ date: row.date, reason: "unexplained_breakpoint" });
    }
  }
  return breaks;
}

export function reconcileAccount(input: {
  brokerEquity: number | null;
  cash: number | null;
  positionsValue: number | null;
  pendingValue?: number | null;
  cashflows?: number | null;
}): { ok: boolean; status: string; equityUsd: number | null } {
  if (input.brokerEquity === null || input.cash === null || input.positionsValue === null) {
    return { ok: false, status: "Egyeztetés szükséges", equityUsd: null };
  }
  const reconstructed = input.cash + input.positionsValue + (input.pendingValue ?? 0) + (input.cashflows ?? 0);
  const ok = Math.abs(reconstructed - input.brokerEquity) <= 1;
  return {
    ok,
    status: ok ? "Egyeztetve" : "Egyeztetés szükséges",
    equityUsd: ok ? input.brokerEquity : null,
  };
}

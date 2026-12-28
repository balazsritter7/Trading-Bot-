import type { HlTrade } from "./types";

export type HlRoundTrip = {
  coin: string;
  side: "LONG" | "SHORT";
  entryPx: number;
  entryAtUtc: string;
  exitPx: number | null;
  exitAtUtc: string | null;
  qty: number;
  pnlUsd: number;
  closed: boolean;
  fills: HlTrade[];
};

const QTY_EPS = 1e-9;

function signedQty(side: string, qty: number): number {
  const upper = side.trim().toUpperCase();
  return upper === "SELL" || upper === "SHORT" ? -Math.abs(qty) : Math.abs(qty);
}

function sideFromSigned(qty: number): "LONG" | "SHORT" {
  return qty < 0 ? "SHORT" : "LONG";
}

export function reconstructHlRoundTrips(trades: HlTrade[], coin: string): HlRoundTrip[] {
  const rows = trades
    .filter((trade) => trade.coin === coin)
    .slice()
    .sort((a, b) => a.timestampUtc.localeCompare(b.timestampUtc));
  const trips: HlRoundTrip[] = [];
  let qty = 0;
  let avg = 0;
  let current: HlRoundTrip | null = null;

  for (const trade of rows) {
    const signed = signedQty(trade.side, trade.qty);
    const next = qty + signed;
    if (Math.abs(qty) < QTY_EPS && Math.abs(next) > QTY_EPS) {
      current = {
        coin,
        side: sideFromSigned(next),
        entryPx: trade.fillPx,
        entryAtUtc: trade.timestampUtc,
        exitPx: null,
        exitAtUtc: null,
        qty: Math.abs(next),
        pnlUsd: trade.realizedPnlUsd,
        closed: false,
        fills: [trade],
      };
      qty = next;
      avg = trade.fillPx;
      continue;
    }
    if (!current) {
      qty = next;
      continue;
    }
    current.fills.push(trade);
    current.pnlUsd += trade.realizedPnlUsd;
    const reducing = Math.abs(next) + QTY_EPS < Math.abs(qty);
    if (reducing) {
      current.exitPx = trade.fillPx;
      current.exitAtUtc = trade.timestampUtc;
    }
    if (Math.abs(next) < QTY_EPS) {
      current.qty = Math.abs(qty);
      current.closed = true;
      current.exitPx = trade.fillPx;
      current.exitAtUtc = trade.timestampUtc;
      trips.push(current);
      current = null;
      qty = 0;
      avg = 0;
      continue;
    }
    if (Math.sign(next) !== Math.sign(qty) && Math.abs(qty) > QTY_EPS) {
      current.qty = Math.abs(qty);
      current.closed = true;
      current.exitPx = trade.fillPx;
      current.exitAtUtc = trade.timestampUtc;
      trips.push(current);
      current = {
        coin,
        side: sideFromSigned(next),
        entryPx: trade.fillPx,
        entryAtUtc: trade.timestampUtc,
        exitPx: null,
        exitAtUtc: null,
        qty: Math.abs(next),
        pnlUsd: 0,
        closed: false,
        fills: [trade],
      };
      qty = next;
      avg = trade.fillPx;
      continue;
    }
    if (!reducing && Math.abs(next) > Math.abs(qty)) {
      avg = (avg * Math.abs(qty) + trade.fillPx * Math.abs(signed)) / Math.abs(next);
      current.entryPx = avg;
      current.qty = Math.abs(next);
    } else {
      current.qty = Math.abs(next);
    }
    qty = next;
  }
  if (current) trips.push(current);
  return trips;
}

export function hlRoundTripAt(trades: HlTrade[], coin: string, timestampUtc: string): HlRoundTrip | null {
  const trips = reconstructHlRoundTrips(trades, coin);
  return (
    trips.find((trip) => trip.fills.some((fill) => fill.timestampUtc === timestampUtc)) ??
    trips.find((trip) => !trip.closed) ??
    trips.at(-1) ??
    null
  );
}

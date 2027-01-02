import type { TradeSetup } from "./types";

function formatHuNumber(value: number, digits: number): string {
  return new Intl.NumberFormat("hu-HU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

function formatSignedPct(value: number, digits = 2): string {
  const formatted = new Intl.NumberFormat("hu-HU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: "exceptZero",
  }).format(value);
  return `${formatted}%`;
}

function pnlTone(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value) || value === 0) {
    return "pnl-flat";
  }
  return value > 0 ? "pnl-pos" : "pnl-neg";
}

/** HyroTrader paper unit: $10,000 equity, 0.5% risk = $50 per 1R. */
export const HYRO_PAPER_EQUITY_USD = 10_000;
export const HYRO_RISK_PCT = 0.5;
export const HYRO_R_USD = (HYRO_PAPER_EQUITY_USD * HYRO_RISK_PCT) / 100;

export type PnlSide = "LONG" | "SHORT" | "Long" | "Short" | string;

export type LivePnlView = {
  usd: number | null;
  pct: number | null;
  r: number | null;
  usdLabel: string;
  pctLabel: string;
  rLabel: string | null;
  riskNote: string | null;
  badgeText: string;
  toneClass: string;
  missing: boolean;
  live: boolean;
};

export function normalizePnlSide(side: PnlSide | null | undefined): "LONG" | "SHORT" {
  const raw = String(side ?? "").toUpperCase();
  return raw === "SHORT" || raw === "SELL" ? "SHORT" : "LONG";
}

export function directionalMovePct(
  side: PnlSide | null | undefined,
  entry: number | null | undefined,
  current: number | null | undefined,
): number | null {
  if (entry === null || entry === undefined || current === null || current === undefined) return null;
  if (!Number.isFinite(entry) || !Number.isFinite(current) || entry === 0) return null;
  const raw = ((current - entry) / entry) * 100;
  return normalizePnlSide(side) === "SHORT" ? -raw : raw;
}

export function formatSignedUsd(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const abs = new Intl.NumberFormat("hu-HU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(Math.abs(value));
  if (value > 0) return `+$${abs}`;
  if (value < 0) return `-$${abs}`;
  return `$${abs}`;
}

export function formatSignedR(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const formatted = formatHuNumber(value, digits);
  if (value > 0 && !formatted.startsWith("+")) return `+${formatted}R`;
  return `${formatted}R`;
}

export function impliedUsdFromR(rMultiple: number | null | undefined): number | null {
  if (rMultiple === null || rMultiple === undefined || !Number.isFinite(rMultiple)) return null;
  return rMultiple * HYRO_R_USD;
}

export function rMultipleFromPrices(
  side: PnlSide | null | undefined,
  entry: number | null | undefined,
  stop: number | null | undefined,
  current: number | null | undefined,
): number | null {
  if (entry === null || entry === undefined || stop === null || stop === undefined || current === null || current === undefined) {
    return null;
  }
  if (!Number.isFinite(entry) || !Number.isFinite(stop) || !Number.isFinite(current)) return null;
  const risk = Math.abs(entry - stop);
  if (risk <= 0) return null;
  return normalizePnlSide(side) === "SHORT" ? (entry - current) / risk : (current - entry) / risk;
}

function toneFromValues(usd: number | null, pct: number | null, r: number | null): string {
  if (usd !== null) return pnlTone(usd);
  if (pct !== null) return pnlTone(pct);
  return pnlTone(r);
}

export function livePnlView(input: {
  usd?: number | null;
  pct?: number | null;
  r?: number | null;
  live?: boolean;
  riskNote?: string | null;
}): LivePnlView {
  const usd = input.usd ?? null;
  const pct = input.pct ?? null;
  const r = input.r ?? null;
  const usdLabel = formatSignedUsd(usd);
  const pctLabel = pct !== null && Number.isFinite(pct) ? formatSignedPct(pct) : "—";
  const rLabel = r !== null && Number.isFinite(r) ? formatSignedR(r) : null;
  const missing = usd === null && pct === null && r === null;
  const parts = [usdLabel !== "—" ? usdLabel : null, pctLabel !== "—" ? pctLabel : null, rLabel].filter(
    (part): part is string => Boolean(part),
  );
  return {
    usd,
    pct,
    r,
    usdLabel,
    pctLabel,
    rLabel,
    riskNote: input.riskNote ?? null,
    badgeText: missing ? "—" : parts.join(" · "),
    toneClass: missing ? "pnl-flat" : toneFromValues(usd, pct, r),
    missing,
    live: input.live ?? true,
  };
}

export function positionPnlView(usd: number | null | undefined, pct: number | null | undefined): LivePnlView {
  return livePnlView({ usd: usd ?? null, pct: pct ?? null, live: true });
}

function setupEntryPx(setup: TradeSetup): number | null {
  return setup.fillPrice ?? setup.entry;
}

function setupIsLive(status: TradeSetup["status"]): boolean {
  return status === "ACTIVE" || status === "TP1_HIT";
}

function setupIsClosed(status: TradeSetup["status"]): boolean {
  return status === "TP2_HIT" || status === "STOPPED" || status === "EXPIRED";
}

function closedExitPx(setup: TradeSetup): number | null {
  if (setup.status === "STOPPED") return setup.stopLoss;
  if (setup.status === "TP1_HIT") return setup.tp1;
  if (setup.status === "TP2_HIT") return setup.tp2;
  if (setup.status === "EXPIRED") return setup.currentPrice;
  return setup.currentPrice;
}

export function setupPnlView(setup: TradeSetup): LivePnlView {
  const live = setupIsLive(setup.status);
  const closed = setupIsClosed(setup.status);
  if (!live && !closed) {
    return livePnlView({ live: false });
  }

  const entry = setupEntryPx(setup);
  const mark = live ? setup.currentPrice : (closedExitPx(setup) ?? setup.currentPrice);
  const pct = directionalMovePct(setup.direction, entry, mark);
  const liveR =
    setup.status === "TP1_HIT"
      ? (rMultipleFromPrices(setup.direction, entry, setup.stopLoss, setup.currentPrice) ?? setup.unrealizedR)
      : setup.unrealizedR;
  const r = live ? liveR : (setup.realizedR ?? setup.unrealizedR);
  const usd = impliedUsdFromR(r);

  return livePnlView({
    usd,
    pct,
    r,
    live,
    riskNote: usd !== null ? "(0,5% risk)" : null,
  });
}

export function setupPnlBadgeLabel(setup: TradeSetup): string {
  if (setupIsLive(setup.status)) return "Élő PnL";
  if (setupIsClosed(setup.status)) return "Realizált PnL";
  return "PnL";
}

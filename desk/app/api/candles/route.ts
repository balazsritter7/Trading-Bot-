import { requireIdentity } from "../../../cursor/identity";
import { parseCandleSnapshot } from "../../../lib/positionEntry";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const COIN = /^[A-Z0-9]{1,16}$/;
const INTERVALS = new Set(["15m", "1h", "4h"]);
const MAX_RANGE_MS = 30 * 24 * 60 * 60 * 1000;

export async function GET(request: Request) {
  const identity = await requireIdentity(request);
  if (identity instanceof Response) return identity;

  const url = new URL(request.url);
  const coin = (url.searchParams.get("coin") ?? "").trim().toUpperCase();
  const interval = url.searchParams.get("interval") ?? "1h";
  if (!COIN.test(coin) || !INTERVALS.has(interval)) {
    return Response.json(
      { ok: false, candles: [], error: "Érvénytelen gyertya-kérés." },
      { status: 400, headers: { "Cache-Control": "private, no-store" } },
    );
  }

  const endParam = url.searchParams.get("end");
  const startParam = url.searchParams.get("start");
  const end = endParam === null ? Date.now() : Number(endParam);
  const requestedStart = startParam === null ? Number.NaN : Number(startParam);
  const endTime = Number.isFinite(end) ? end : Date.now();
  const startTime = Number.isFinite(requestedStart) ? requestedStart : endTime - 7 * 24 * 60 * 60 * 1000;
  if (endTime <= startTime || endTime - startTime > MAX_RANGE_MS) {
    return Response.json(
      { ok: false, candles: [], error: "A gyertyaablak érvénytelen." },
      { status: 400, headers: { "Cache-Control": "private, no-store" } },
    );
  }

  try {
    const response = await fetch("https://api.hyperliquid.xyz/info", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({
        type: "candleSnapshot",
        req: { coin, interval, startTime, endTime },
      }),
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(`hyperliquid candles ${response.status}`);
    }
    const candles = parseCandleSnapshot(await response.json());
    return Response.json(
      { ok: candles.length > 0, coin, interval, candles },
      { headers: { "Cache-Control": "private, no-store" } },
    );
  } catch (error) {
    console.error("candle snapshot failed", error instanceof Error ? error.message : "unknown");
    return Response.json(
      { ok: false, coin, interval, candles: [], error: "A gyertyák most nem érhetők el." },
      { headers: { "Cache-Control": "private, no-store" } },
    );
  }
}

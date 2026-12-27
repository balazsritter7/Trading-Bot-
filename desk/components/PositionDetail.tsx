"use client";

import { useEffect, useMemo, useState } from "react";
import {
  formatBudapest,
  formatPct,
  formatQty,
  formatUsd,
  formatUsdCompact,
  pnlClass,
} from "@/lib/format";
import { tradingViewUrl, type CandlePoint } from "@/lib/positionEntry";

export type PositionFill = {
  timestampUtc: string | null;
  side: string;
  qty: number;
  price: number | null;
  reason: string;
};

export type PositionDetailModel = {
  strategy: "hyperliquid" | "vmaster" | "scanner";
  strategyName: string;
  symbol: string;
  side: "Long" | "Short";
  assetClass?: string | null;
  entryPx: number | null;
  currentPx: number | null;
  entryAtUtc: string | null;
  qty: number;
  valueUsd: number | null;
  unrealizedPnlUsd: number | null;
  unrealizedPnlPct: number | null;
  stopPx: number | null;
  targetPx: number | null;
  fills: PositionFill[];
  fillNote: string | null;
};

function levelPath(
  candles: CandlePoint[],
  plotRight: number,
  height: number,
  pad: number,
  padTop: number,
  extraPrices: number[],
): { points: string; xAt: (t: number) => number; yAt: (price: number) => number; min: number; max: number } | null {
  if (candles.length === 0) return null;
  const min = Math.min(...candles.map((candle) => candle.l), ...extraPrices);
  const max = Math.max(...candles.map((candle) => candle.h), ...extraPrices);
  const span = Math.max(max - min, Math.abs(max) * 0.002, 1e-9);
  const t0 = candles[0].t;
  const t1 = candles[candles.length - 1].t;
  const xAt = (t: number) => pad + ((t - t0) / Math.max(t1 - t0, 1)) * (plotRight - pad);
  const yAt = (price: number) => padTop + (1 - (price - min) / span) * (height - padTop - pad);
  const points = candles.map((candle) => `${xAt(candle.t).toFixed(1)},${yAt(candle.c).toFixed(1)}`).join(" ");
  return { points, xAt, yAt, min, max };
}

function EntryChart({
  detail,
  candles,
  fallback,
  candleFallback,
}: {
  detail: PositionDetailModel;
  candles: CandlePoint[];
  fallback: boolean;
  candleFallback: boolean;
}) {
  const width = 640;
  const height = 220;
  const pad = 16;
  const padTop = 28;
  const padRight = 78;
  const plotRight = width - padRight;
  const plotted = useMemo(() => {
    const prices = [detail.entryPx, detail.currentPx, detail.stopPx, detail.targetPx].filter(
      (value): value is number => value !== null && Number.isFinite(value),
    );
    if (candles.length > 0) {
      return levelPath(candles, plotRight, height, pad, padTop, prices);
    }
    if (prices.length === 0) return null;
    const min = Math.min(...prices);
    const max = Math.max(...prices);
    const span = Math.max(max - min, Math.abs(max) * 0.01, 1e-9);
    const yAt = (price: number) => padTop + (1 - (price - (min - span * 0.15)) / (span * 1.3)) * (height - padTop - pad);
    return { points: "", xAt: () => pad, yAt, min, max };
  }, [candles, detail.currentPx, detail.entryPx, detail.stopPx, detail.targetPx, plotRight]);

  if (!plotted) {
    return <div className="empty-panel">Nincs megjeleníthető árfolyam. Számot nem találok ki.</div>;
  }

  const entryY = detail.entryPx !== null ? plotted.yAt(detail.entryPx) : null;
  const currentY = detail.currentPx !== null ? plotted.yAt(detail.currentPx) : null;
  const entryMs = detail.entryAtUtc ? new Date(detail.entryAtUtc).getTime() : Number.NaN;
  const marker =
    candles.length > 0 && Number.isFinite(entryMs) && detail.entryPx !== null
      ? { x: plotted.xAt(entryMs), y: plotted.yAt(detail.entryPx) }
      : null;
  const profit =
    detail.entryPx !== null && detail.currentPx !== null
      ? detail.side === "Long"
        ? detail.currentPx >= detail.entryPx
        : detail.currentPx <= detail.entryPx
      : null;

  return (
    <div className="entry-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${detail.symbol} belépési árfolyam`}>
        {entryY !== null && currentY !== null ? (
          <rect
            x={pad}
            y={Math.min(entryY, currentY)}
            width={plotRight - pad}
            height={Math.max(Math.abs(currentY - entryY), 1)}
            fill={profit ? "rgba(34, 197, 94, 0.12)" : "rgba(239, 68, 68, 0.12)"}
          />
        ) : null}
        {plotted.points ? (
          <polyline points={plotted.points} fill="none" stroke="#a1a1aa" strokeWidth="1.6" />
        ) : null}
        {entryY !== null ? (
          <>
            <line
              x1={pad}
              x2={plotRight}
              y1={entryY}
              y2={entryY}
              stroke="#fafafa"
              strokeDasharray="4 4"
              strokeWidth="1"
            />
            <text x={pad + 4} y={14} fill="#fafafa" fontSize="11">
              {`Belépés ${formatUsdCompact(detail.entryPx)}`}
            </text>
          </>
        ) : null}
        {detail.stopPx !== null ? (
          <line
            x1={pad}
            x2={plotRight}
            y1={plotted.yAt(detail.stopPx)}
            y2={plotted.yAt(detail.stopPx)}
            stroke="#ef4444"
            strokeDasharray="3 5"
            strokeWidth="1"
          />
        ) : null}
        {detail.targetPx !== null ? (
          <line
            x1={pad}
            x2={plotRight}
            y1={plotted.yAt(detail.targetPx)}
            y2={plotted.yAt(detail.targetPx)}
            stroke="#22c55e"
            strokeDasharray="3 5"
            strokeWidth="1"
          />
        ) : null}
        {marker ? <circle cx={marker.x} cy={marker.y} r="4.5" fill="#fafafa" /> : null}
        {currentY !== null ? (
          <g>
            <circle cx={plotRight} cy={currentY} r="3.5" fill="#fafafa" />
            <text x={width - 6} y={Math.min(height - 8, Math.max(14, currentY + 4))} textAnchor="end" fill="#a1a1aa" fontSize="11">
              {formatUsdCompact(detail.currentPx)}
            </text>
          </g>
        ) : null}
      </svg>
      {candleFallback ? <p className="hint">A gyertyák most nem érhetők el. A belépő és az aktuális ár a mentett adatokból látszik.</p> : null}
      {fallback && !candleFallback ? <p className="hint">Ehhez az eszközhöz a mentett belépő és az aktuális ár látszik. Kitalált gyertyát nem rajzolok.</p> : null}
      {detail.stopPx !== null || detail.targetPx !== null ? (
        <p className="hint">
          {detail.stopPx !== null ? `Stop ${formatUsdCompact(detail.stopPx)}` : ""}
          {detail.stopPx !== null && detail.targetPx !== null ? " · " : ""}
          {detail.targetPx !== null ? `Cél ${formatUsdCompact(detail.targetPx)}` : ""}
        </p>
      ) : null}
    </div>
  );
}

export function PositionDetail({
  detail,
  onClose,
}: {
  detail: PositionDetailModel;
  onClose: () => void;
}) {
  const [candles, setCandles] = useState<CandlePoint[]>([]);
  const [fallback, setFallback] = useState(detail.strategy !== "hyperliquid");

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = previous;
    };
  }, [onClose]);

  useEffect(() => {
    if (detail.strategy !== "hyperliquid") {
      setCandles([]);
      setFallback(true);
      return;
    }
    const start = detail.entryAtUtc ? new Date(detail.entryAtUtc).getTime() - 6 * 60 * 60 * 1000 : Date.now() - 7 * 24 * 60 * 60 * 1000;
    const controller = new AbortController();
    setFallback(false);
    fetch(`/api/candles?coin=${encodeURIComponent(detail.symbol)}&interval=1h&start=${Math.max(0, start)}`, {
      cache: "no-store",
      signal: controller.signal,
    })
      .then(async (response) => {
        const body = (await response.json()) as { ok?: boolean; candles?: CandlePoint[] };
        if (!response.ok || !body.ok || !body.candles?.length) {
          setCandles([]);
          setFallback(true);
          return;
        }
        setCandles(body.candles);
        setFallback(false);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setCandles([]);
        setFallback(true);
      });
    return () => controller.abort();
  }, [detail.entryAtUtc, detail.strategy, detail.symbol]);

  return (
    <div className="position-overlay" onClick={onClose}>
      <aside
        className="position-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="position-detail-title"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="position-drawer-head">
          <div>
            <p className="micro">{detail.strategyName}</p>
            <h2 id="position-detail-title">
              {detail.symbol}{" "}
              <span className={detail.side === "Short" ? "side-short" : "side-long"}>
                {detail.side === "Short" ? "Short" : "Long"}
              </span>
            </h2>
          </div>
          <button className="icon-btn" type="button" onClick={onClose} aria-label="Bezárás">
            ×
          </button>
        </div>
        <div className="position-hero">
          <div>
            <span className="micro">Aktuális ár</span>
            <strong className="tabular">{formatUsdCompact(detail.currentPx)}</strong>
          </div>
          <div>
            <span className="micro">Nyitott eredmény</span>
            <strong className={`tabular ${pnlClass(detail.unrealizedPnlUsd)}`}>
              {formatUsd(detail.unrealizedPnlUsd)}
              {detail.unrealizedPnlPct !== null ? ` · ${formatPct(detail.unrealizedPnlPct)}` : ""}
            </strong>
          </div>
        </div>
        <a className="subtle-link" href={tradingViewUrl(detail.symbol, detail.assetClass)} target="_blank" rel="noreferrer">
          TradingView
        </a>
        <EntryChart
          detail={detail}
          candles={candles}
          fallback={fallback}
          candleFallback={detail.strategy === "hyperliquid" && fallback}
        />
        <div className="position-summary">
          <div>
            <span className="micro">Belépési ár</span>
            <strong className="tabular">{formatUsdCompact(detail.entryPx)}</strong>
          </div>
          <div>
            <span className="micro">Aktuális ár</span>
            <strong className="tabular">{formatUsdCompact(detail.currentPx)}</strong>
          </div>
          <div>
            <span className="micro">Belépés ideje</span>
            <strong className="tabular">{formatBudapest(detail.entryAtUtc)}</strong>
          </div>
          <div>
            <span className="micro">Mennyiség</span>
            <strong className="tabular">{formatQty(detail.qty)}</strong>
          </div>
          <div>
            <span className="micro">Pozícióérték</span>
            <strong className="tabular">{formatUsd(detail.valueUsd)}</strong>
          </div>
          <div>
            <span className="micro">Nyitott eredmény</span>
            <strong className={`tabular ${pnlClass(detail.unrealizedPnlUsd)}`}>{formatUsd(detail.unrealizedPnlUsd)}</strong>
          </div>
        </div>
        <h3>Végrehajtások</h3>
        {detail.fillNote ? <p className="hint">{detail.fillNote}</p> : null}
        {detail.fills.length === 0 ? (
          <div className="empty-panel">Ehhez az eszközhöz nincs mentett végrehajtás.</div>
        ) : (
          <ol className="fill-list">
            {detail.fills.map((fill, index) => (
              <li key={`${fill.timestampUtc ?? "fill"}-${index}`}>
                <span className="tabular">{formatBudapest(fill.timestampUtc)}</span>
                <span className={fill.side.toUpperCase() === "SELL" || fill.side === "Short" ? "side-short" : "side-long"}>
                  {fill.side}
                </span>
                <span className="tabular">{formatQty(fill.qty)}</span>
                <span className="tabular">{formatUsdCompact(fill.price)}</span>
                <span>{fill.reason}</span>
              </li>
            ))}
          </ol>
        )}
      </aside>
    </div>
  );
}

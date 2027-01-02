"use client";

import { useEffect, useMemo, useState } from "react";
import { LivePnlPill } from "@/components/LivePnlPill";
import { TradeChart } from "@/components/TradeChart";
import {
  candleWindow,
  defaultInterval,
  INTERVAL_LABEL_HU,
  supportedIntervals,
  tradingViewUrl,
  type CandleInterval,
  type CandlePoint,
} from "@/lib/candles";
import {
  formatBudapest,
  formatQty,
  formatUsd,
  formatUsdCompact,
} from "@/lib/format";
import type { TradeChartModel } from "@/lib/tradeChart";

export function PositionDetail({
  detail,
  onClose,
}: {
  detail: TradeChartModel;
  onClose: () => void;
}) {
  const intervals = supportedIntervals(detail.assetClass);
  const initialInterval = defaultInterval(detail.entryAtUtc, detail.exitAtUtc, Date.now(), detail.assetClass);
  const [interval, setInterval] = useState<CandleInterval>(
    intervals.includes(initialInterval) ? initialInterval : "1h",
  );
  const [candles, setCandles] = useState<CandlePoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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
    const windowRange = candleWindow(interval, detail.entryAtUtc, detail.exitAtUtc);
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({
      symbol: detail.symbol,
      market: detail.assetClass,
      interval,
      start: String(Math.floor(windowRange.start)),
      end: String(Math.floor(windowRange.end)),
    });
    const load = async (attempt: number) => {
      const response = await fetch(`/api/candles?${params.toString()}`, { cache: "no-store", signal: controller.signal });
      const body = (await response.json()) as { ok?: boolean; candles?: CandlePoint[]; error?: string };
      if (response.ok && body.ok && body.candles?.length) {
        setCandles(body.candles);
        setError(null);
        return;
      }
      if (attempt < 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 450));
        if (controller.signal.aborted) return;
        await load(attempt + 1);
        return;
      }
      setCandles([]);
      setError(body.error ?? "A gyertyák most nem érhetők el.");
    };
    load(0)
      .catch(() => {
        if (controller.signal.aborted) return;
        setCandles([]);
        setError("A gyertyák most nem érhetők el.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [detail.assetClass, detail.entryAtUtc, detail.exitAtUtc, detail.symbol, interval]);

  const liveOpen = detail.exitPx === null || detail.status === "ACTIVE" || detail.status === "TP1_HIT" || detail.status === "OPEN";
  const priceNow = liveOpen ? (detail.currentPx ?? detail.exitPx) : (detail.exitPx ?? detail.currentPx);
  const levels = useMemo(
    () =>
      [
        ["Belépő", detail.entryPx],
        [liveOpen ? "Aktuális ár" : "Kilépő", priceNow],
        [detail.stopLabel ?? "SL", detail.stopPx],
        [detail.tp1Label ?? "TP1", detail.tp1Px],
        [detail.tp2Label ?? "TP2", detail.tp2Px],
      ] as const,
    [detail.entryPx, detail.stopPx, detail.tp1Px, detail.tp2Px, detail.stopLabel, detail.tp1Label, detail.tp2Label, liveOpen, priceNow],
  );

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
              <span className={detail.side === "SHORT" ? "side-short" : "side-long"}>{detail.side}</span>
            </h2>
          </div>
          <button className="icon-btn" type="button" onClick={onClose} aria-label="Bezárás">
            ×
          </button>
        </div>

        <div className="chart-live-pnl">
          <div>
            <span className="micro">Belépő</span>
            <strong className="tabular">{formatUsdCompact(detail.entryPx)}</strong>
          </div>
          <div>
            <span className="micro">{liveOpen ? "Aktuális ár" : "Kilépő"}</span>
            <strong className="tabular">{formatUsdCompact(priceNow)}</strong>
          </div>
          <LivePnlPill
            usd={detail.pnlUsd}
            pct={detail.pnlPct}
            r={detail.pnlR}
            label={liveOpen ? "Élő PnL" : "PnL"}
            riskNote={detail.strategy === "setup" && detail.pnlUsd !== null ? "(0,5% risk)" : null}
            live={liveOpen}
          />
        </div>

        <div className="chart-summary">
          <span className="status-chip">{detail.strategyName}</span>
          <span className={`dir-badge ${detail.side === "LONG" ? "up" : "down"}`}>{detail.side}</span>
          <span className="status-chip">{detail.statusLabel}</span>
          <span className="tabular">Belépő {formatUsdCompact(detail.entryPx)}</span>
          <span className="tabular">{formatBudapest(detail.entryAtUtc)}</span>
          <span className="tabular">
            {liveOpen ? "Aktuális ár" : "Kilépő"} {formatUsdCompact(priceNow)}
          </span>
          {detail.exitAtUtc ? <span className="tabular">{formatBudapest(detail.exitAtUtc)}</span> : null}
          {detail.stopPx !== null ? <span className="tabular">{detail.stopLabel ?? "SL"} {formatUsdCompact(detail.stopPx)}</span> : null}
          {detail.tp1Px !== null ? <span className="tabular">{detail.tp1Label ?? "TP1"} {formatUsdCompact(detail.tp1Px)}</span> : null}
          {detail.tp2Px !== null ? <span className="tabular">{detail.tp2Label ?? "TP2"} {formatUsdCompact(detail.tp2Px)}</span> : null}
          {detail.rrLabel ? <span className="tabular">RR {detail.rrLabel}</span> : null}
        </div>

        <div className="chart-toolbar">
          <div className="tf-row">
            {intervals.map((item) => (
              <button
                key={item}
                className={`tf-btn ${interval === item ? "active" : ""}`}
                type="button"
                onClick={() => setInterval(item)}
              >
                {INTERVAL_LABEL_HU[item]}
              </button>
            ))}
          </div>
          <a className="subtle-link" href={tradingViewUrl(detail.symbol, detail.assetClass)} target="_blank" rel="noreferrer">
            Megnyitás TradingView-n ↗
          </a>
        </div>

        {loading ? <div className="chart-skeleton" aria-hidden="true" /> : null}
        {!loading && candles.length > 0 ? <TradeChart detail={detail} candles={candles} /> : null}
        {!loading && candles.length === 0 ? (
          <div className="chart-fallback">
            <p>{error ?? "A gyertyák most nem érhetők el."} A belépő, stop és cél szintek a mentett adatokból látszanak. Kitalált gyertyát nem rajzolok.</p>
            <div className="level-fallback">
              {levels.map(([label, price]) =>
                price !== null ? (
                  <div key={label}>
                    <span className="micro">{label}</span>
                    <strong className="tabular">{formatUsdCompact(price)}</strong>
                  </div>
                ) : null,
              )}
            </div>
          </div>
        ) : null}

        <div className="position-summary">
          <div>
            <span className="micro">Belépési ár</span>
            <strong className="tabular">{formatUsdCompact(detail.entryPx)}</strong>
          </div>
          <div>
            <span className="micro">{liveOpen ? "Aktuális ár" : "Kilépési ár"}</span>
            <strong className="tabular">{formatUsdCompact(priceNow)}</strong>
          </div>
          <div>
            <span className="micro">Belépés ideje</span>
            <strong className="tabular">{formatBudapest(detail.entryAtUtc)}</strong>
          </div>
          <div>
            <span className="micro">Mennyiség</span>
            <strong className="tabular">{detail.qty ? formatQty(detail.qty) : "—"}</strong>
          </div>
          <div>
            <span className="micro">Pozícióérték</span>
            <strong className="tabular">{formatUsd(detail.valueUsd)}</strong>
          </div>
          <div>
            <span className="micro">{liveOpen ? "Élő PnL" : "PnL"}</span>
            <LivePnlPill
              usd={detail.pnlUsd}
              pct={detail.pnlPct}
              r={detail.pnlR}
              label={liveOpen ? "Élő PnL" : "PnL"}
              riskNote={detail.strategy === "setup" && detail.pnlUsd !== null ? "(0,5% risk)" : null}
              live={liveOpen}
            />
          </div>
        </div>
        <h3>Végrehajtások</h3>
        {detail.fillNote ? <p className="hint">{detail.fillNote}</p> : null}
        {detail.fills.length === 0 ? (
          <div className="empty-panel">Ehhez a setuphoz vagy pozícióhoz nincs külön végrehajtási lista.</div>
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

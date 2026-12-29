"use client";

import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { buildPriceLevels, buildTradeMarkers, candlePriceFormat, toChartTime, type CandlePoint } from "@/lib/candles";
import type { TradeChartModel } from "@/lib/tradeChart";

export function TradeChart({
  detail,
  candles,
}: {
  detail: TradeChartModel;
  candles: CandlePoint[];
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick", Time> | null>(null);
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const linesRef = useRef<IPriceLine[]>([]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const chart = createChart(host, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#09090b" },
        textColor: "#a1a1aa",
        fontFamily: "var(--font-jetbrains), ui-monospace, SFMono-Regular, Menlo, monospace",
      },
      grid: {
        vertLines: { color: "rgba(255,255,255,0.06)" },
        horzLines: { color: "rgba(255,255,255,0.06)" },
      },
      rightPriceScale: { borderColor: "rgba(255,255,255,0.08)" },
      crosshair: { mode: CrosshairMode.Normal },
      localization: {
        locale: "hu-HU",
        timeFormatter: (time: Time) => formatChartTime(time),
      },
      timeScale: {
        borderColor: "rgba(255,255,255,0.08)",
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: Time) => formatChartTime(time),
      },
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: "#22c55e",
      downColor: "#ef4444",
      wickUpColor: "#22c55e",
      wickDownColor: "#ef4444",
      borderVisible: false,
    });
    chartRef.current = chart;
    seriesRef.current = series;
    markersRef.current = createSeriesMarkers(series, []);

    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      markersRef.current = null;
      linesRef.current = [];
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    const series = seriesRef.current;
    const markersApi = markersRef.current;
    if (!chart || !series || !markersApi) return;

    series.applyOptions({
      priceFormat: candlePriceFormat([
        ...candles.map((candle) => candle.c),
        detail.entryPx,
        detail.exitPx,
        detail.stopPx,
        detail.tp1Px,
        detail.tp2Px,
        detail.currentPx,
      ]),
      autoscaleInfoProvider: (original: () => { priceRange: { minValue: number; maxValue: number } } | null) => {
        const base = original();
        const extras = [detail.entryPx, detail.exitPx, detail.stopPx, detail.tp1Px, detail.tp2Px, detail.currentPx].filter(
          (value): value is number => value !== null && Number.isFinite(value),
        );
        if (!base && extras.length === 0) return null;
        const minValue = Math.min(base?.priceRange.minValue ?? extras[0], ...extras);
        const maxValue = Math.max(base?.priceRange.maxValue ?? extras[0], ...extras);
        const pad = Math.max((maxValue - minValue) * 0.08, Math.abs(maxValue) * 0.002, 1e-6);
        return { priceRange: { minValue: minValue - pad, maxValue: maxValue + pad } };
      },
    });

    series.setData(
      candles.map((candle) => ({
        time: toChartTime(candle.t) as UTCTimestamp,
        open: candle.o,
        high: candle.h,
        low: candle.l,
        close: candle.c,
      })),
    );

    markersApi.setMarkers(
      buildTradeMarkers({
        candles,
        side: detail.side,
        entryPx: detail.entryPx,
        entryAtUtc: detail.entryAtUtc,
        exitPx: detail.exitPx,
        exitAtUtc: detail.exitAtUtc,
        exitLabel: detail.outcomeLabel,
        entryPending: detail.entryPending,
      }).map((marker) => ({
        ...marker,
        time: marker.time as UTCTimestamp,
      })),
    );

    for (const line of linesRef.current) series.removePriceLine(line);
    linesRef.current = buildPriceLevels({
      entryPx: detail.entryPx,
      exitPx: detail.exitPx,
      stopPx: detail.stopPx,
      tp1Px: detail.tp1Px,
      tp2Px: detail.tp2Px,
      stopTitle: detail.stopLabel,
      tp1Title: detail.tp1Label,
      tp2Title: detail.tp2Label,
    }).map((level) =>
      series.createPriceLine({
        price: level.price,
        color: level.color,
        lineWidth: 1,
        lineStyle: level.dashed ? LineStyle.Dashed : LineStyle.Solid,
        axisLabelVisible: true,
        title: level.title,
      }),
    );

    chart.timeScale().fitContent();
  }, [candles, detail]);

  return <div className="trade-chart" ref={hostRef} role="img" aria-label={`${detail.symbol} gyertyagrafikon`} />;
}

function formatChartTime(time: Time): string {
  const ms = typeof time === "number" ? time * 1000 : Date.parse(String(time));
  if (!Number.isFinite(ms)) return "";
  return new Intl.DateTimeFormat("hu-HU", {
    timeZone: "Europe/Budapest",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(ms);
}

"use client";

import { useId, useMemo, useState } from "react";
import { formatBudapestShort, formatUsd } from "@/lib/format";
import type { EquityPoint } from "@/lib/types";

type Props = {
  points: EquityPoint[];
  liveEquity: number | null;
  liveLabel?: string;
  baselineUsd?: number | null;
  ariaLabel?: string;
};

export function EquityChart({
  points,
  liveEquity,
  liveLabel = "Élő egyenleg",
  baselineUsd = null,
  ariaLabel = "Papír egyenleggörbe",
}: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const fillId = useId().replace(/:/g, "");
  const width = 920;
  const height = 280;

  const chart = useMemo(() => {
    const pad = { top: 18, right: 16, bottom: 32, left: 64 };
    if (points.length === 0) return null;
    const values = points.map((p) => p.equityUsd);
    if (baselineUsd !== null && Number.isFinite(baselineUsd)) values.push(baselineUsd);
    let min = Math.min(...values);
    let max = Math.max(...values);
    if (max - min < 1) {
      const mid = (min + max) / 2;
      const padUsd = Math.max(Math.abs(mid) * 0.005, 25);
      min = mid - padUsd;
      max = mid + padUsd;
    }
    const span = Math.max(max - min, 1);
    const innerW = width - pad.left - pad.right;
    const innerH = height - pad.top - pad.bottom;
    const coords = points.map((point, index) => {
      const x = pad.left + (points.length === 1 ? innerW / 2 : (index / (points.length - 1)) * innerW);
      const y = pad.top + (1 - (point.equityUsd - min) / span) * innerH;
      return { x, y, point };
    });
    const line = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
    const area = `${line} L${coords[coords.length - 1].x.toFixed(1)},${(height - pad.bottom).toFixed(1)} L${coords[0].x.toFixed(1)},${(height - pad.bottom).toFixed(1)} Z`;
    const ticks = [min, min + span / 2, max];
    const baselineY =
      baselineUsd !== null && Number.isFinite(baselineUsd)
        ? pad.top + (1 - (baselineUsd - min) / span) * innerH
        : null;
    return { coords, line, area, ticks, min, span, innerH, pad, innerW, baselineY };
  }, [baselineUsd, points]);

  if (!chart) {
    return <div className="empty-panel">Nincs megjeleníthető egyenleggörbe.</div>;
  }

  const active = hover !== null ? chart.coords[hover] : chart.coords[chart.coords.length - 1];
  const tooltipLeft = Math.min(78, Math.max(8, (active.x / width) * 100));

  return (
    <div className="chart-wrap">
      <div className="chart-meta">
        <div>
          <span className="micro">{hover !== null ? "Kijelölt pont" : "Aktuális pont"}</span>
          <strong>{formatUsd(active.point.equityUsd)}</strong>
        </div>
        <div>
          <span className="micro">{liveLabel}</span>
          <strong>{formatUsd(liveEquity)}</strong>
        </div>
        {baselineUsd !== null && Number.isFinite(baselineUsd) ? (
          <div>
            <span className="micro">Induló tőke</span>
            <strong>{formatUsd(baselineUsd)}</strong>
          </div>
        ) : null}
        <div>
          <span className="micro">Időpont</span>
          <strong>{formatBudapestShort(active.point.timestampUtc)}</strong>
        </div>
      </div>
      <div className="chart-stage">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="equity-chart"
          role="img"
          aria-label={ariaLabel}
          onMouseLeave={() => setHover(null)}
          onMouseMove={(event) => {
            const rect = event.currentTarget.getBoundingClientRect();
            const x = ((event.clientX - rect.left) / rect.width) * width;
            const ratio = (x - chart.pad.left) / chart.innerW;
            const index = Math.round(Math.min(1, Math.max(0, ratio)) * Math.max(points.length - 1, 0));
            setHover(index);
          }}
        >
          <defs>
            <linearGradient id={fillId} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="rgba(52,211,153,0.28)" />
              <stop offset="100%" stopColor="rgba(52,211,153,0.02)" />
            </linearGradient>
          </defs>
          {chart.ticks.map((tick) => {
            const y = chart.pad.top + (1 - (tick - chart.min) / chart.span) * chart.innerH;
            return (
              <g key={tick}>
                <line x1={chart.pad.left} x2={width - chart.pad.right} y1={y} y2={y} className="chart-grid" />
                <text x={chart.pad.left - 8} y={y + 4} textAnchor="end" className="chart-label">
                  {new Intl.NumberFormat("hu-HU", { maximumFractionDigits: 0, useGrouping: "always" }).format(Math.round(tick))}
                </text>
              </g>
            );
          })}
          {chart.baselineY !== null ? (
            <g>
              <line
                x1={chart.pad.left}
                x2={width - chart.pad.right}
                y1={chart.baselineY}
                y2={chart.baselineY}
                className="chart-baseline"
              />
              <text x={width - chart.pad.right} y={chart.baselineY - 6} textAnchor="end" className="chart-label">
                Induló {formatUsd(baselineUsd)}
              </text>
            </g>
          ) : null}
          <path d={chart.area} className="chart-area" style={{ fill: `url(#${fillId})` }} />
          {points.length > 1 ? <path d={chart.line} className="chart-line" /> : null}
          <circle cx={active.x} cy={active.y} r={4} className="chart-dot" />
          {hover !== null ? (
            <line
              x1={active.x}
              x2={active.x}
              y1={chart.pad.top}
              y2={height - chart.pad.bottom}
              stroke="rgba(255,255,255,0.18)"
              strokeDasharray="3 4"
            />
          ) : null}
          {(points.length === 1 ? [0] : [0, chart.coords.length - 1]).map((index) => (
            <text
              key={`label-${index}`}
              x={chart.coords[index].x}
              y={height - 10}
              textAnchor={points.length === 1 ? "middle" : index === 0 ? "start" : "end"}
              className="chart-label"
            >
              {formatBudapestShort(chart.coords[index].point.timestampUtc)}
            </text>
          ))}
        </svg>
        {hover !== null ? (
          <div className="glass-tooltip" style={{ left: `${tooltipLeft}%`, top: 12 }}>
            <strong>{formatUsd(active.point.equityUsd)}</strong>
            <div>{formatBudapestShort(active.point.timestampUtc)}</div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

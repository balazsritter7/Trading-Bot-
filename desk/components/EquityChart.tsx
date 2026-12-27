"use client";

import { useMemo, useState } from "react";
import { formatBudapestShort, formatUsd } from "@/lib/format";
import type { EquityPoint } from "@/lib/types";

type Props = {
  points: EquityPoint[];
  liveEquity: number;
};

export function EquityChart({ points, liveEquity }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const width = 920;
  const height = 280;

  const chart = useMemo(() => {
    const pad = { top: 18, right: 16, bottom: 32, left: 64 };
    if (points.length === 0) return null;
    const values = points.map((p) => p.equityUsd);
    const min = Math.min(...values);
    const max = Math.max(...values);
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
    return { coords, line, area, ticks, min, span, innerH, pad };
  }, [points]);

  if (!chart) {
    return <div className="empty-panel">Nincs megjeleníthető egyenleggörbe.</div>;
  }

  const active = hover !== null ? chart.coords[hover] : chart.coords[chart.coords.length - 1];

  return (
    <div className="chart-wrap">
      <div className="chart-meta">
        <div>
          <span className="muted">Aktuális pont</span>
          <strong>{formatUsd(active.point.equityUsd)}</strong>
        </div>
        <div>
          <span className="muted">Élő egyenleg</span>
          <strong>{formatUsd(liveEquity)}</strong>
        </div>
        <div>
          <span className="muted">Időpont</span>
          <strong>{formatBudapestShort(active.point.timestampUtc)}</strong>
        </div>
      </div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="equity-chart"
        role="img"
        aria-label="Hyperliquid paper egyenleggörbe"
        onMouseLeave={() => setHover(null)}
      >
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
        <path d={chart.area} className="chart-area" />
        <path d={chart.line} className="chart-line" />
        {chart.coords.map((coord, index) => (
          <circle
            key={coord.point.timestampUtc + index}
            cx={coord.x}
            cy={coord.y}
            r={hover === index ? 5 : 3.5}
            className="chart-dot"
            onMouseEnter={() => setHover(index)}
          />
        ))}
        {chart.coords.map((coord, index) =>
          index === 0 || index === chart.coords.length - 1 || index === hover ? (
            <text
              key={`label-${index}`}
              x={coord.x}
              y={height - 10}
              textAnchor={index === 0 ? "start" : index === chart.coords.length - 1 ? "end" : "middle"}
              className="chart-label"
            >
              {formatBudapestShort(coord.point.timestampUtc)}
            </text>
          ) : null,
        )}
      </svg>
    </div>
  );
}

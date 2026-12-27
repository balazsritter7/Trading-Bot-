"use client";

import { useMemo, useState } from "react";
import { formatBudapestDate, formatNumber } from "@/lib/format";
import type { MacroHistoryPoint } from "@/lib/macroRegime";
import { REGIME_META } from "@/lib/macroRegime";

const SERIES = [
  { key: "riskOnInflation", regime: "risk_on_inflation" },
  { key: "riskOnDisinflation", regime: "risk_on_disinflation" },
  { key: "riskOffInflation", regime: "risk_off_inflation" },
  { key: "riskOffDisinflation", regime: "risk_off_disinflation" },
] as const;

type Props = {
  points: MacroHistoryPoint[];
};

export function MacroChart({ points }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const width = 980;
  const height = 360;

  const chart = useMemo(() => {
    const pad = { top: 18, right: 18, bottom: 36, left: 46 };
    if (points.length === 0) return null;
    const innerW = width - pad.left - pad.right;
    const innerH = height - pad.top - pad.bottom;
    const xAt = (index: number) =>
      pad.left + (points.length === 1 ? innerW / 2 : (index / (points.length - 1)) * innerW);
    const yAt = (value: number) => pad.top + (1 - value / 100) * innerH;
    const lines = SERIES.map((series) => ({
      ...series,
      color: REGIME_META[series.regime].color,
      d: points
        .map((point, index) => `${index === 0 ? "M" : "L"}${xAt(index).toFixed(1)},${yAt(point[series.key]).toFixed(1)}`)
        .join(" "),
    }));
    const ticks = [0, 20, 40, 60, 80, 100];
    const labelIdx = [0, Math.floor((points.length - 1) / 3), Math.floor(((points.length - 1) * 2) / 3), points.length - 1];
    return { pad, innerW, innerH, xAt, yAt, lines, ticks, labelIdx };
  }, [points]);

  if (!chart) {
    return <div className="empty-panel">Nincs megjeleníthető makró rezsim előzmény.</div>;
  }

  const activeIndex = hover ?? points.length - 1;
  const active = points[activeIndex];
  const tooltipLeft = Math.min(72, Math.max(6, (chart.xAt(activeIndex) / width) * 100));

  return (
    <div className="macro-chart-wrap">
      <div className="macro-legend">
        {SERIES.map((series) => (
          <span key={series.key} className="macro-legend-item">
            <i style={{ background: REGIME_META[series.regime].color }} />
            {REGIME_META[series.regime].label}
          </span>
        ))}
      </div>
      <div className="macro-chart-stage">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="macro-chart"
          role="img"
          aria-label="Makró rezsim valószínűségek"
          onMouseLeave={() => setHover(null)}
          onMouseMove={(event) => {
            const rect = event.currentTarget.getBoundingClientRect();
            const x = ((event.clientX - rect.left) / rect.width) * width;
            const ratio = (x - chart.pad.left) / chart.innerW;
            const index = Math.round(Math.min(1, Math.max(0, ratio)) * (points.length - 1));
            setHover(index);
          }}
        >
          {chart.ticks.map((tick) => {
            const y = chart.yAt(tick);
            return (
              <g key={tick}>
                <line x1={chart.pad.left} x2={width - chart.pad.right} y1={y} y2={y} className="chart-grid" />
                <text x={chart.pad.left - 8} y={y + 4} textAnchor="end" className="chart-label">
                  {tick}
                </text>
              </g>
            );
          })}
          {chart.lines.map((line) => (
            <path key={line.key} d={line.d} fill="none" stroke={line.color} strokeWidth="1.8" />
          ))}
          {hover !== null ? (
            <line
              x1={chart.xAt(hover)}
              x2={chart.xAt(hover)}
              y1={chart.pad.top}
              y2={height - chart.pad.bottom}
              stroke="rgba(255,255,255,0.2)"
              strokeDasharray="3 4"
            />
          ) : null}
          {chart.labelIdx.map((index) => (
            <text
              key={`label-${index}`}
              x={chart.xAt(index)}
              y={height - 12}
              textAnchor={index === 0 ? "start" : index === points.length - 1 ? "end" : "middle"}
              className="chart-label"
            >
              {formatBudapestDate(points[index].date)}
            </text>
          ))}
        </svg>
        <div className="glass-tooltip macro-tooltip" style={{ left: `${tooltipLeft}%`, top: 12 }}>
          <strong>{formatBudapestDate(active.date)}</strong>
          {SERIES.map((series) => (
            <div key={series.key} style={{ color: REGIME_META[series.regime].color }}>
              {REGIME_META[series.regime].label}: {formatNumber(active[series.key], 1)}%
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

"use client";

import { livePnlView, type LivePnlView } from "@/lib/pnl";

export function LivePnlPill({
  usd,
  pct,
  r,
  label = "Élő PnL",
  riskNote,
  live = true,
  view,
}: {
  usd?: number | null;
  pct?: number | null;
  r?: number | null;
  label?: string;
  riskNote?: string | null;
  live?: boolean;
  view?: LivePnlView;
}) {
  const pnl = view ?? livePnlView({ usd, pct, r, live, riskNote });
  const tone = pnl.toneClass === "pnl-pos" ? "pos" : pnl.toneClass === "pnl-neg" ? "neg" : "flat";
  return (
    <div className={`live-pnl-pill ${tone}`} role="status" aria-label={`${label} ${pnl.badgeText}`}>
      <span className="live-pnl-kicker">{label}</span>
      <strong className="tabular live-pnl-values">
        <span>{pnl.usdLabel}</span>
        <span>{pnl.pctLabel}</span>
        {pnl.rLabel ? <span>{pnl.rLabel}</span> : null}
      </strong>
      {pnl.riskNote ? <small className="live-pnl-risk">{pnl.riskNote}</small> : null}
    </div>
  );
}

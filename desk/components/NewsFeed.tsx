"use client";

import { useMemo, useState } from "react";
import { formatBudapestShort } from "@/lib/format";
import { newsLinkLabel } from "@/lib/news";
import type { BreakingNewsFeed, BreakingNewsItem, NewsCategory } from "@/lib/types";

const FILTERS: { id: "all" | NewsCategory; label: string }[] = [
  { id: "all", label: "Összes" },
  { id: "hack", label: "Hack / Biztonság" },
  { id: "macro", label: "Makró / Bloomberg" },
  { id: "whale", label: "Bálna" },
];

function severityLabel(severity: BreakingNewsItem["severity"]): string {
  if (severity === "critical") return "Kritikus";
  if (severity === "high") return "Magas";
  return "Közepes";
}

function severityClass(severity: BreakingNewsItem["severity"]): string {
  if (severity === "critical") return "sev-critical";
  if (severity === "high") return "sev-high";
  return "sev-medium";
}

export function NewsFeed({ feed }: { feed: BreakingNewsFeed }) {
  const [filter, setFilter] = useState<"all" | NewsCategory>("all");
  const items = useMemo(
    () => (filter === "all" ? feed.items : feed.items.filter((item) => item.category === filter)),
    [feed.items, filter],
  );

  return (
    <section className="panel">
      <div className="strategy-card-head">
        <div>
          <h2>Hírek és hackek</h2>
          <p className="hint">Kiemelt piaci és biztonsági események. A desk ettől nem kereskedik, csak jelez.</p>
        </div>
        <div className="news-status">
          <span className={`status-chip ${feed.stale ? "news-stale" : ""}`}>
            {feed.stale
              ? "Elavult hírfolyam · a frissítés több mint 60 perce elmaradt"
              : feed.live
                ? `Forrás: ${feed.source}`
                : "Tartalék hírlista · a figyelő működése nem igazolt"}
          </span>
          <span className="tabular muted">Frissítve: {formatBudapestShort(feed.updatedAtUtc)}</span>
        </div>
      </div>
      <div className="tf-row" style={{ marginBottom: 12 }}>
        {FILTERS.map((item) => (
          <button
            key={item.id}
            className={`tf-btn ${filter === item.id ? "active" : ""}`}
            onClick={() => setFilter(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      {items.length === 0 ? (
        <div className="empty-panel">Ebben a kategóriában most nincs riasztás.</div>
      ) : (
        <div className="news-list">
          {items.map((item) => (
            <article className="news-card" key={item.id}>
              <div className="news-card-head">
                <span className={`status-pill ${severityClass(item.severity)}`}>{severityLabel(item.severity)}</span>
                <span className="tabular">{item.sourceHandle}</span>
                <span className="tabular muted">{formatBudapestShort(item.timestampUtc)}</span>
              </div>
              <h3>{item.titleHu}</h3>
              <p>{item.summaryHu}</p>
              <div className="ticker-row">
                {item.tickers.map((ticker) => (
                  <span className="ticker-chip" key={`${item.id}-${ticker}`}>
                    {ticker}
                  </span>
                ))}
              </div>
              {item.volumeReactionNote ? <p className="hint">{item.volumeReactionNote}</p> : null}
              {item.url ? (
                <a className="subtle-link" href={item.url} target="_blank" rel="noreferrer">
                  {newsLinkLabel(item.url)}
                </a>
              ) : null}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

export function LatestNewsStrip({
  feed,
  onOpenNews,
}: {
  feed: BreakingNewsFeed;
  onOpenNews: () => void;
}) {
  const item = feed.items.find((entry) => entry.severity === "critical" || entry.severity === "high") ?? feed.items[0];
  if (!item) {
    return (
      <section className="panel news-strip">
        <span className="micro">Legutóbbi kiemelt hír / hack riasztás</span>
        <p className="hint">Most nincs kiemelt riasztás.</p>
      </section>
    );
  }
  return (
    <button className="panel news-strip news-compact" onClick={onOpenNews}>
      <span className="micro">Hírek</span>
      <strong>{item.titleHu}</strong>
      <span className="hint">
        {feed.stale ? "Elavult · " : ""}
        {item.sourceHandle} · {formatBudapestShort(item.timestampUtc)}
      </span>
    </button>
  );
}

import type {
  TradingAlphaCategory,
  TradingAlphaFeed,
  TradingAlphaHandle,
  TradingAlphaItem,
  TradingAlphaSourceType,
} from "./types";

const TRADING_ALPHA_LIST_URL = "https://x.com/i/lists/2138419801756230023";
const NEWS_STALE_AFTER_MS = 60 * 60 * 1000;
const BLOCKED_HOSTS = new Set(["localhost", "127.0.0.1", "0.0.0.0", "::1"]);

function safeNewsUrl(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "https:") return null;
    if (parsed.username || parsed.password) return null;
    const host = parsed.hostname.toLowerCase();
    if (!host || BLOCKED_HOSTS.has(host) || host.endsWith(".local") || host.endsWith(".internal")) {
      return null;
    }
    if (!host.includes(".")) return null;
    if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

function isNewsFeedStale(updatedAtUtc: string | null | undefined, nowMs = Date.now()): boolean {
  if (!updatedAtUtc) return true;
  const ts = Date.parse(updatedAtUtc);
  if (Number.isNaN(ts)) return true;
  return nowMs - ts > NEWS_STALE_AFTER_MS;
}

export type TradingAlphaJson = {
  updated_at?: string;
  source?: string;
  list_url?: string;
  handles?: Array<{
    handle?: string;
    category?: string;
    category_hu?: string;
    author?: string;
  }>;
  items?: Array<{
    id?: string;
    timestamp_utc?: string;
    author?: string;
    handle?: string;
    category?: string;
    category_hu?: string;
    title?: string;
    summary?: string;
    url?: string;
    source_type?: string;
    source_label?: string;
  }>;
};

const FALLBACK_HANDLES: TradingAlphaJson["handles"] = [
  { handle: "DeItaone", category: "makro", category_hu: "Makró", author: "Walter Bloomberg" },
  { handle: "FirstSquawk", category: "makro", category_hu: "Makró", author: "First Squawk" },
  { handle: "KobeissiLetter", category: "makro", category_hu: "Makró", author: "The Kobeissi Letter" },
  { handle: "NickTimiraos", category: "makro", category_hu: "Makró", author: "Nick Timiraos" },
  { handle: "tier10k", category: "kripto", category_hu: "Kripto", author: "Tier10k" },
  { handle: "HyperliquidX", category: "kripto", category_hu: "Kripto", author: "Hyperliquid" },
  { handle: "lookonchain", category: "kripto", category_hu: "Kripto", author: "Lookonchain" },
  { handle: "coinglass_com", category: "kripto", category_hu: "Kripto", author: "CoinGlass" },
  { handle: "glassnode", category: "kripto", category_hu: "Kripto", author: "Glassnode" },
  { handle: "JavierBlas", category: "nyersanyag", category_hu: "Nyersanyag", author: "Javier Blas" },
  { handle: "RohOnChain", category: "quant_ai", category_hu: "Quant / AI", author: "RohOnChain" },
];

const FALLBACK_FEED: TradingAlphaJson = {
  updated_at: "",
  source: "0-token Trading Alpha curated feed",
  list_url: TRADING_ALPHA_LIST_URL,
  handles: FALLBACK_HANDLES,
  items: [],
};

const ALPHA_CATEGORIES = new Set(["makro", "kripto", "nyersanyag", "quant_ai"]);
const ALPHA_CATEGORY_HU: Record<TradingAlphaCategory, string> = {
  makro: "Makró",
  kripto: "Kripto",
  nyersanyag: "Nyersanyag",
  quant_ai: "Quant / AI",
};

export function emptyTradingAlphaFeed(): TradingAlphaFeed {
  return normalizeTradingAlpha(FALLBACK_FEED, false);
}

export function normalizeTradingAlpha(raw: TradingAlphaJson | null | undefined, fetched: boolean): TradingAlphaFeed {
  const fallback = FALLBACK_FEED;
  const source = raw ?? fallback;
  const handles: TradingAlphaHandle[] = (source.handles ?? fallback.handles ?? [])
    .filter((row) => row.handle && ALPHA_CATEGORIES.has(row.category ?? ""))
    .map((row) => {
      const category = row.category as TradingAlphaCategory;
      return {
        handle: String(row.handle),
        category,
        categoryHu: row.category_hu || ALPHA_CATEGORY_HU[category],
        author: row.author || String(row.handle),
      };
    });
  const items: TradingAlphaItem[] = (source.items ?? [])
    .filter((item) => item.id && item.title && item.timestamp_utc && ALPHA_CATEGORIES.has(item.category ?? ""))
    .flatMap((item) => {
      const category = item.category as TradingAlphaCategory;
      const sourceType: TradingAlphaSourceType | null =
        item.source_type === "rss" || item.source_type === "x" ? item.source_type : null;
      if (!sourceType) return [];
      return [
        {
          id: String(item.id),
          timestampUtc: String(item.timestamp_utc),
          author: item.author || item.handle || "—",
          handle: item.handle || "—",
          category,
          categoryHu: item.category_hu || ALPHA_CATEGORY_HU[category],
          title: String(item.title),
          summary: item.summary ?? "",
          url: safeNewsUrl(item.url),
          sourceType,
          sourceLabel: item.source_label || (sourceType === "x" ? `X @${item.handle ?? ""}` : "RSS"),
        },
      ];
    })
    .sort((a, b) => b.timestampUtc.localeCompare(a.timestampUtc));
  const stale = isNewsFeedStale(source.updated_at ?? null);
  return {
    updatedAtUtc: source.updated_at || null,
    source: source.source ?? "Trading Alpha",
    listUrl: safeNewsUrl(source.list_url) ?? TRADING_ALPHA_LIST_URL,
    live: fetched && !stale,
    stale,
    handles,
    items,
  };
}

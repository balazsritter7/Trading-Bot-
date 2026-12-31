export const NEWS_STALE_AFTER_MS = 60 * 60 * 1000;

const BLOCKED_HOSTS = new Set(["localhost", "127.0.0.1", "0.0.0.0", "::1"]);

export function safeNewsUrl(url: string | undefined): string | null {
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

export function isXNewsUrl(url: string | null | undefined): boolean {
  if (!url) return false;
  try {
    const host = new URL(url).hostname.toLowerCase().replace(/^www\./, "");
    return host === "x.com" || host === "twitter.com" || host === "mobile.twitter.com";
  } catch {
    return false;
  }
}

export function newsLinkLabel(url: string | null | undefined): string {
  return isXNewsUrl(url) ? "X poszt megnyitása ↗" : "Forrás megnyitása ↗";
}

export function isNewsFeedStale(updatedAtUtc: string | null | undefined, nowMs = Date.now()): boolean {
  if (!updatedAtUtc) return true;
  const ts = Date.parse(updatedAtUtc);
  if (Number.isNaN(ts)) return true;
  return nowMs - ts > NEWS_STALE_AFTER_MS;
}

export function formatRelativeHu(iso: string | null | undefined, nowMs = Date.now()): string {
  if (!iso) return "—";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  const deltaSec = Math.round((nowMs - ts) / 1000);
  if (deltaSec < 45) return "most";
  if (deltaSec < 90) return "1 perce";
  if (deltaSec < 3600) return `${Math.round(deltaSec / 60)} perce`;
  if (deltaSec < 5400) return "1 órája";
  if (deltaSec < 86400) return `${Math.round(deltaSec / 3600)} órája`;
  if (deltaSec < 172800) return "tegnap";
  return `${Math.round(deltaSec / 86400)} napja`;
}

export const TRADING_ALPHA_LIST_URL = "https://x.com/i/lists/2138419801756230023";

export const TRADING_ALPHA_FILTERS = [
  { id: "all", label: "Összes" },
  { id: "makro", label: "Makró" },
  { id: "kripto", label: "Kripto" },
  { id: "nyersanyag", label: "Nyersanyag" },
  { id: "quant_ai", label: "Quant / AI" },
] as const;

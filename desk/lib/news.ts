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

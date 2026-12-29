import { requireIdentity } from "../../../cursor/identity";
import { grokBuildIdentityRequired } from "../../../lib/deskIdentity";
import { loadCandles, parseCandleQuery } from "../../../lib/loadCandles";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(request: Request) {
  if (grokBuildIdentityRequired()) {
    const identity = await requireIdentity(request);
    if (identity instanceof Response) return identity;
  }

  const parsed = parseCandleQuery(new URL(request.url));
  if ("error" in parsed) {
    return Response.json(
      { ok: false, candles: [], error: parsed.error },
      { status: 400, headers: { "Cache-Control": "private, no-store" } },
    );
  }

  const payload = await loadCandles(parsed);
  return Response.json(payload, {
    headers: { "Cache-Control": "private, max-age=30" },
  });
}

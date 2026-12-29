import { requireIdentity } from "../../../cursor/identity";
import { grokBuildIdentityRequired } from "../../../lib/deskIdentity";
import { loadMacro } from "../../../lib/macroRegime";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(request: Request) {
  if (grokBuildIdentityRequired()) {
    const identity = await requireIdentity(request);
    if (identity instanceof Response) return identity;
  }

  try {
    const url = new URL(request.url);
    const force = url.searchParams.get("refresh") === "1";
    const payload = await loadMacro(force);
    return Response.json(payload, {
      headers: {
        "Cache-Control": "private, no-store",
      },
    });
  } catch (error) {
    console.error("macro load failed", error instanceof Error ? error.message : "unknown");
    return Response.json(
      { error: "A makró rezsim betöltése nem sikerült. Próbáld újra pár másodperc múlva." },
      { status: 502, headers: { "Cache-Control": "private, no-store" } },
    );
  }
}

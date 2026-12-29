/**
 * Grok Build sets CURSOR_APP_ID and injects the signed identity header.
 * Standalone Vercel sets VERCEL but not CURSOR_APP_ID, so the read-only
 * desk APIs skip requireIdentity there and keep serving public market data.
 */
export function grokBuildIdentityRequired(
  env: NodeJS.ProcessEnv = process.env,
): boolean {
  return typeof env.CURSOR_APP_ID === "string" && env.CURSOR_APP_ID.trim() !== "";
}

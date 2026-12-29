import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { grokBuildIdentityRequired } from "./deskIdentity.ts";

const API_ROUTES = ["desk", "candles", "macro"] as const;

test("Grok Build identity stays required only when CURSOR_APP_ID is set", () => {
  assert.equal(grokBuildIdentityRequired({ CURSOR_APP_ID: "app_123" }), true);
  assert.equal(grokBuildIdentityRequired({ CURSOR_APP_ID: "  app_123  " }), true);
  assert.equal(grokBuildIdentityRequired({}), false);
  assert.equal(grokBuildIdentityRequired({ CURSOR_APP_ID: "" }), false);
  assert.equal(grokBuildIdentityRequired({ CURSOR_APP_ID: "   " }), false);
  assert.equal(grokBuildIdentityRequired({ VERCEL: "1" }), false);
});

test("every desk API route keeps requireIdentity behind the Grok Build gate", async () => {
  for (const route of API_ROUTES) {
    const source = await readFile(path.join(import.meta.dirname, "..", "app", "api", route, "route.ts"), "utf8");
    assert.match(source, /if \(grokBuildIdentityRequired\(\)\)/);
    assert.match(source, /requireIdentity\(request\)/);
    assert.match(source, /if \(identity instanceof Response\) return identity/);
  }
});

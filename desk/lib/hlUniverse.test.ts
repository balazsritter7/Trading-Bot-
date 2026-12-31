import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";

test("Hyperliquid desk copy uses the 26-coin RS universe", async () => {
  const source = await readFile(path.join(import.meta.dirname, "loadDesk.ts"), "utf8");
  assert.match(source, /universe: "26 kriptó, 3 long és 3 short"/);
  assert.doesNotMatch(source, /universe: "12 kriptó, 3 long és 3 short"/);
});

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { assetsInlineLimit } from "../../fontWoff2Only";

describe("fonts are never inlined as data: URIs (CSP font-src 'self')", () => {
  it("returns false for .woff2 and .woff, whatever the case or query", () => {
    for (const path of [
      "/x/noto-sans-tc-118-500-normal.woff2",
      "C:\\x\\noto-sans-tc-118-500-normal.WOFF2",
      "/x/noto.woff",
      "/x/noto.woff2?v=1",
    ]) {
      expect(assetsInlineLimit(path), path).toBe(false);
    }
  });

  it("leaves every other asset to Vite's default limit", () => {
    for (const path of ["/x/logo.svg", "/x/a.png", "/x/b.woff2.map", "/x/woff2"]) {
      expect(assetsInlineLimit(path), path).toBeUndefined();
    }
  });

  it("the build config uses it", () => {
    const config = readFileSync(resolve(__dirname, "../../vite.config.ts"), "utf8");
    expect(config).toMatch(/assetsInlineLimit/);
  });
});

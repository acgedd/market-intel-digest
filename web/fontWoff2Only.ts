import type { Plugin } from "vite";

/**
 * Remove the `, url(...woff) format("woff")` fallback from each `src:` of the @fontsource CSS, so the build
 * bundles only the .woff2 files (every browser we support reads woff2; the .woff copies would double the size).
 */
export function stripWoffFallback(css: string): string {
  return css.replace(/,\s*url\(\s*['"]?[^)'"]*\.woff['"]?\s*\)\s*format\((['"])woff\1\)/g, "");
}

export function fontWoff2Only(): Plugin {
  return {
    name: "font-woff2-only",
    enforce: "pre",
    transform(code, id) {
      const path = id.split("?")[0].replace(/\\/g, "/");
      if (!path.includes("/@fontsource/noto-sans-tc/") || !path.endsWith(".css")) return null;
      return { code: stripWoffFallback(code), map: null };
    },
  };
}

/**
 * i18n mechanism: docs/features/i18n.feature L-02, L-03, L-09, L-11, L-12, L-14 and the glossary of
 * docs/planning/i18n_plan.md section 4. Written before web/src/lib/i18n/ exists (contract: i18n_plan.md 3.4):
 *   zh.ts / en.ts export the catalogs (`zh`, `en`; a default export is accepted too),
 *   index.tsx exports LanguageProvider, useT() -> t(key, params?) and useLang() -> [lang, setLang].
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CJK, LANG_KEY } from "../../test/i18nContract";
import { storeLang } from "../../test/i18nKit";
import * as enModule from "./en";
import { LanguageProvider, useLang, useT } from "./index";
import * as zhModule from "./zh";

type Catalog = Record<string, string>;
const pick = (mod: Record<string, unknown>, name: string): Catalog => (mod[name] ?? mod.default) as Catalog;
const zh = pick(zhModule as Record<string, unknown>, "zh");
const en = pick(enModule as Record<string, unknown>, "en");

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  document.documentElement.removeAttribute("lang");
});

type TFn = (key: string, params?: Record<string, string | number>) => string;

/** Shows the language, a way to switch it, and one translated key. */
function Probe({ k, params }: { k?: string; params?: Record<string, string | number> }) {
  const [lang, setLang] = useLang();
  const t = useT() as unknown as TFn;
  return (
    <div>
      <span data-testid="lang">{lang}</span>
      <button onClick={() => setLang("zh-Hant")}>to-zh</button>
      <button onClick={() => setLang("en")}>to-en</button>
      {k && <span data-testid="out">{t(k, params)}</span>}
    </div>
  );
}

const mount = (k?: string, params?: Record<string, string | number>) =>
  render(
    <LanguageProvider>
      <Probe k={k} params={params} />
    </LanguageProvider>,
  );

describe("language choice (L-02, L-03, L-11)", () => {
  it("L-03 nothing stored: English, and <html lang> is en", () => {
    storeLang(null);
    mount();
    expect(screen.getByTestId("lang")).toHaveTextContent("en");
    expect(document.documentElement.lang).toBe("en");
  });

  it.each(["", "fr", "zh", "zh-TW", "EN", "en-US", "null", "undefined", "{}", " zh-Hant"])(
    "L-03 an invalid stored value %j falls back to English",
    (value) => {
      storeLang(value);
      mount();
      expect(screen.getByTestId("lang")).toHaveTextContent(/^en$/);
      expect(document.documentElement.lang).toBe("en");
    },
  );

  it("L-02 a stored zh-Hant is used", () => {
    storeLang("zh-Hant");
    mount();
    expect(screen.getByTestId("lang")).toHaveTextContent("zh-Hant");
    expect(document.documentElement.lang).toBe("zh-Hant");
  });

  it("L-02 setLang saves the choice in localStorage under mir.lang", async () => {
    storeLang(null);
    mount();
    await userEvent.click(screen.getByRole("button", { name: "to-zh" }));
    expect(localStorage.getItem(LANG_KEY)).toBe("zh-Hant");
    await userEvent.click(screen.getByRole("button", { name: "to-en" }));
    expect(localStorage.getItem(LANG_KEY)).toBe("en");
  });

  it("L-02 the choice survives a reload (a new provider reads the stored value)", async () => {
    storeLang(null);
    const first = mount();
    await userEvent.click(screen.getByRole("button", { name: "to-zh" }));
    first.unmount();
    mount();
    expect(screen.getByTestId("lang")).toHaveTextContent("zh-Hant");
  });

  it("L-11 <html lang> follows the language: zh-Hant for Chinese, en for English", async () => {
    storeLang("en");
    mount();
    expect(document.documentElement.lang).toBe("en");
    await userEvent.click(screen.getByRole("button", { name: "to-zh" }));
    expect(document.documentElement.lang).toBe("zh-Hant");
    await userEvent.click(screen.getByRole("button", { name: "to-en" }));
    expect(document.documentElement.lang).toBe("en");
  });

  it("L-02 switching does not need a page load: the text of a key changes at once", async () => {
    storeLang("en");
    const key = Object.keys(zh).find((k) => zh[k] !== en[k] && !/\{/.test(zh[k]) && CJK.test(zh[k]))!;
    expect(key, "the catalog has at least one key that differs between languages").toBeTruthy();
    mount(key);
    expect(screen.getByTestId("out")).toHaveTextContent(en[key]);
    await userEvent.click(screen.getByRole("button", { name: "to-zh" }));
    expect(screen.getByTestId("out")).toHaveTextContent(zh[key]);
  });
});

describe("catalogs (L-12)", () => {
  const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

  it("L-12 zh and en have exactly the same keys", () => {
    expect(Object.keys(zh).length).toBeGreaterThan(50);
    expect(Object.keys(en).sort()).toEqual(Object.keys(zh).sort());
  });

  it("L-12 every key has a non-empty text in both languages", () => {
    const empty = [zh, en].flatMap((c, i) => Object.entries(c).filter(([, v]) => typeof v !== "string" || v.trim() === "").map(([k]) => `${i ? "en" : "zh"}:${k}`));
    expect(empty).toEqual([]);
  });

  it("L-12 an English text has no Chinese, except the language name 「中文」 itself", () => {
    const bad = Object.entries(en).filter(([, v]) => CJK.test(v) && v !== "中文").map(([k, v]) => `${k}: ${v}`);
    expect(bad).toEqual([]);
  });

  it("L-12 both languages use the same {placeholders} in every key", () => {
    const bad = Object.keys(zh).filter((k) => JSON.stringify(placeholders(zh[k])) !== JSON.stringify(placeholders(en[k] ?? "")));
    expect(bad).toEqual([]);
  });

  it("L-12 the language switch names are the same in both languages: 中文 and English", () => {
    for (const catalog of [zh, en]) {
      const values = Object.values(catalog);
      expect(values).toContain("中文");
      expect(values).toContain("English");
    }
  });

  it("L-12 t(key, params) fills {name} in both languages and leaves no brace behind", async () => {
    const withParams = Object.keys(zh).filter((k) => /\{\w+\}/.test(zh[k]));
    expect(withParams.length, "the catalog has texts with parameters").toBeGreaterThan(3);
    for (const lang of ["zh-Hant", "en"] as const) {
      storeLang(lang);
      for (const key of withParams.slice(0, 8)) {
        const params = Object.fromEntries(placeholders(zh[key]).map((name, i) => [name, `Q${i}Z`]));
        const { unmount } = mount(key, params);
        const out = screen.getByTestId("out").textContent ?? "";
        for (const value of Object.values(params)) expect(out, `${lang} ${key}`).toContain(value as string);
        expect(out, `${lang} ${key}`).not.toMatch(/[{}]/);
        unmount();
      }
    }
  });

  it("L-12 a number parameter is shown as the number", () => {
    const key = Object.keys(zh).find((k) => placeholders(zh[k]).length === 1)!;
    const name = placeholders(zh[key])[0];
    storeLang("en");
    mount(key, { [name]: 1234 });
    expect(screen.getByTestId("out").textContent).toContain("1234");
  });
});

describe("glossary (i18n_plan.md section 4), L-04 wording", () => {
  const englishTerms = [
    "Market Intelligence Dashboard", "Live Activity", "Upload", "Review & Classify", "Newsletter", "Settings",
    "Coming soon", "Sign in", "Sign out", "Username", "Password", "Incorrect username or password",
    "Need to review", "New this week", "Adopted", "Needs manual check", "Search snippet only", "Near-duplicate",
    "Insufficient content", "Summary pending", "Newsletter-ready", "Run now", "Recent runs", "Language",
  ];

  it.each(englishTerms)("L-04 the English catalog has the term %j", (term) => {
    // A term may be part of a longer text, but it must be a text of its own somewhere or at least appear in one.
    const values = Object.values(en);
    expect(values.some((v) => v === term || v.includes(term)), term).toBe(true);
  });

  it("L-04 the two terms the user asked for by name stay distinct: 'Need to review' vs 'Needs manual check'", () => {
    const values = Object.values(en);
    expect(values).toContain("Need to review");
    expect(values).toContain("Needs manual check");
  });

  it("L-04 relevance and readers are translated for display: High, Medium, Low, Sales, R&D, PM, Executive", () => {
    const values = new Set(Object.values(en));
    for (const word of ["High", "Medium", "Low", "Sales", "R&D", "PM", "Executive"]) expect(values.has(word), word).toBe(true);
  });
});

describe("Chinese stays as before (L-09)", () => {
  it("L-09 the Chinese catalog has the names the pages always had", () => {
    const values = Object.values(zh);
    for (const text of ["挑選與歸類", "待挑選", "本週新增", "即時動態", "電子報", "設定", "上傳", "市場情資儀表板", "登入", "登出", "需人工確認", "已採用"]) {
      expect(values.some((v) => v === text), text).toBe(true);
    }
  });

  it("L-09 Chinese mode: a key shows exactly its Chinese text", () => {
    storeLang("zh-Hant");
    const key = Object.keys(zh).find((k) => zh[k] === "挑選與歸類")!;
    mount(key);
    expect(screen.getByTestId("out").textContent).toBe("挑選與歸類");
  });
});

describe("act helper sanity", () => {
  it("L-02 setLang can be called outside a click (act)", () => {
    storeLang(null);
    let set: (l: "zh-Hant" | "en") => void = () => {};
    function Grab() {
      const [, setLang] = useLang();
      set = setLang;
      return null;
    }
    render(
      <LanguageProvider>
        <Grab />
        <Probe />
      </LanguageProvider>,
    );
    act(() => set("zh-Hant"));
    expect(screen.getByTestId("lang")).toHaveTextContent("zh-Hant");
  });
});

describe("font (L-14)", () => {
  // The user chose Montserrat (Light for text, SemiBold for titles), self-hosted, English mode only.
  const css = readFileSync(path.resolve(__dirname, "../../index.css"), "utf8");
  const faces = [...css.matchAll(/@font-face\s*\{([^}]*)\}/g)].map((m) => m[1]);
  const montserrat = faces.filter((f) => /font-family:\s*"Montserrat"/.test(f));
  const enRule = /html:lang\(en\)\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";

  it("L-14 English mode uses the font the user chose, served from our own server", () => {
    expect(montserrat).toHaveLength(2);
    for (const face of montserrat) {
      const src = /src:\s*([^;]*);/.exec(face)?.[1] ?? "";
      // Self-hosted woff2 only: a relative file, no other origin, no data: URI (CSP font-src 'self').
      expect(src).toMatch(/^url\("\.\/assets\/fonts\/montserrat-(light|semibold)\.woff2"\) format\("woff2"\)$/);
      expect(face).toMatch(/font-style:\s*normal/);
      expect(face).toMatch(/font-display:\s*swap/);
    }
    // Text up to 500 uses Light, 600 and up SemiBold: the weight ranges meet with no gap.
    expect(montserrat.some((f) => /font-weight:\s*100 549/.test(f) && f.includes("montserrat-light"))).toBe(true);
    expect(montserrat.some((f) => /font-weight:\s*550 900/.test(f) && f.includes("montserrat-semibold"))).toBe(true);
    // Titles (page and report titles share font-title) are SemiBold in English only.
    expect(css).toMatch(/html:lang\(en\) \.font-title\s*\{\s*font-weight:\s*600;\s*\}/);
    expect(enRule).toMatch(/--font-sans:\s*"Montserrat",/);
    expect(enRule).toMatch(/--font-title:\s*"Montserrat",/);
  });

  it("L-14 Chinese text still falls back to Noto Sans TC or the system Chinese fonts", () => {
    expect(enRule).toMatch(/--font-sans:[^;]*"PingFang TC"[^;]*"Noto Sans TC"/);
    expect(enRule).toMatch(/--font-title:[^;]*"Noto Sans TC"/);
    // Chinese mode is unchanged: the base theme does not mention Montserrat.
    const theme = /@theme\s*\{([\s\S]*?)\n\}/.exec(css)?.[1] ?? "";
    expect(theme).not.toContain("Montserrat");
    expect(theme).toMatch(/--font-title:\s*"Noto Sans TC"/);
  });

  it("L-14 the font files are the committed woff2 subsets with their license", () => {
    const dir = path.resolve(__dirname, "../../assets/fonts");
    for (const name of ["montserrat-light.woff2", "montserrat-semibold.woff2"]) {
      const bytes = readFileSync(path.join(dir, name));
      expect(bytes.subarray(0, 4).toString("latin1")).toBe("wOF2");
      expect(bytes.length).toBeLessThan(60_000);
    }
    expect(readFileSync(path.join(dir, "Montserrat-OFL.txt"), "utf8")).toContain("SIL Open Font License");
  });
});

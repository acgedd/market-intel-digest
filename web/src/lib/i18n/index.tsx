/**
 * Interface language (docs/planning/i18n_plan.md 3.1 and 3.4).
 *
 * - The choice lives in localStorage under `mir.lang` ("zh-Hant" or "en"). Nothing stored, or anything else: English (D1).
 * - `LanguageProvider` keeps it in React state, writes it back, and sets <html lang>.
 * - `useT()` gives `t(key, params?)`. `{name}` in a text is replaced by `params.name`.
 * - `translate()` and `translateCode()` are the same without React, for code that builds a message outside a component
 *   (lib/api.ts, lib/timeout.ts, lib/activityStream.ts). They read the stored choice at the moment they are called.
 * - Outside a provider `useT()` and `useLang()` still work and follow the stored choice, so a small component such as
 *   FramedNotice (shown before the app starts) needs no provider.
 */
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from "react";
import { en } from "./en";
import { zh } from "./zh";

export type Lang = "zh-Hant" | "en";
export type MessageKey = keyof typeof zh;
export type Params = Record<string, string | number>;

export const LANG_STORAGE_KEY = "mir.lang";
export const DEFAULT_LANG: Lang = "en";

const CATALOGS: Record<Lang, Record<MessageKey, string>> = { "zh-Hant": zh, en };

/** Used only when localStorage cannot be written (private mode, blocked storage): the choice then lives in memory. */
let memoryLang: Lang | null = null;

function isLang(value: unknown): value is Lang {
  return value === "zh-Hant" || value === "en";
}

/** The language now: the stored choice, else English. Reads storage every time, so it is always current. */
export function getLang(): Lang {
  // a write that failed leaves the choice in memory only; that choice is newer than whatever storage still holds
  if (memoryLang !== null) return memoryLang;
  try {
    const stored = localStorage.getItem(LANG_STORAGE_KEY);
    if (isLang(stored)) return stored;
  } catch {
    // storage blocked: English
  }
  return DEFAULT_LANG;
}

/** Remember the choice (storage when possible) and tell the other tabs of the app (they see a `storage` event). */
export function storeLang(lang: Lang): void {
  try {
    localStorage.setItem(LANG_STORAGE_KEY, lang);
    memoryLang = null;
  } catch (err) {
    memoryLang = lang;
    console.error("[i18n] could not save the language choice", err);
  }
}

const PLACEHOLDER = /\{(\w+)\}/g;

function fill(text: string, params: Params | undefined): string {
  if (!params) return text;
  // a function as the replacement: `$` in a value (US$...) is not a special pattern then
  return text.replace(PLACEHOLDER, (whole, name: string) => (name in params ? String(params[name]) : whole));
}

export function has(key: string): key is MessageKey {
  return Object.prototype.hasOwnProperty.call(zh, key);
}

/** The text of `key` in `lang` (default: the current language). An unknown key shows the key and warns in the console. */
export function translate(key: MessageKey, params?: Params, lang: Lang = getLang()): string {
  const text = CATALOGS[lang][key];
  if (text === undefined) {
    console.warn("[i18n] missing key", key);
    return String(key);
  }
  return fill(text, params);
}

/** `params` from an API answer: a flat object of strings and numbers; anything else is dropped. */
export function cleanParams(raw: unknown): Params {
  const out: Params = {};
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    for (const [name, value] of Object.entries(raw)) {
      if (typeof value === "string" || (typeof value === "number" && Number.isFinite(value))) out[name] = value;
    }
  }
  return out;
}

const CODE = /^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$/;

/**
 * The text for a code the backend sent (`code` + `params`): the catalog entry of that name.
 * null when the code is not in the catalog or a `{name}` the text needs is missing from `params`. The caller then
 * shows the text the backend sent along (`detail`, `reason`, ...), never the code itself.
 */
export function translateCode(code: unknown, params?: unknown, lang: Lang = getLang()): string | null {
  if (typeof code !== "string" || !CODE.test(code) || !has(code)) return null;
  const given = cleanParams(params);
  const needed = [...CATALOGS[lang][code].matchAll(PLACEHOLDER)].map((m) => m[1]);
  if (needed.some((name) => !(name in given))) return null;
  return fill(CATALOGS[lang][code], given);
}

/**
 * The text to show for something the backend sent: `code` + `params` (the catalog) and `text` (its own Chinese
 * `detail`, `reason`, ...). One rule for every backend-made message:
 *   - Chinese mode: the backend's own text when it sent one (it is the Chinese the pages always showed, so Chinese mode
 *     stays exactly as before); the catalog only when there is no text.
 *   - English mode: the catalog entry for the code; when there is none (unknown code, missing param, no code) the
 *     backend's text, never the code itself.
 * null when neither exists; the caller then uses a generic text.
 */
export function backendText(code: unknown, params: unknown, text: unknown, lang: Lang = getLang()): string | null {
  const own = typeof text === "string" && text.trim() !== "" ? text : null;
  if (lang === "zh-Hant" && own !== null) return own;
  return translateCode(code, params, lang) ?? own;
}

export type TFunction = (key: MessageKey, params?: Params) => string;

interface LanguageApi {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: TFunction;
}

const LanguageContext = createContext<LanguageApi | null>(null);

function makeT(lang: Lang): TFunction {
  return (key, params) => translate(key, params, lang);
}

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(getLang);

  const setLang = useCallback((next: Lang) => {
    storeLang(next);
    setLangState(next);
  }, []);

  // <html lang> follows the language (screen readers and the browser's font choice use it), and so does the tab title
  useLayoutEffect(() => {
    document.documentElement.lang = lang;
    document.title = translate("app.title", undefined, lang);
  }, [lang]);

  // another tab of the app changed the choice
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key === LANG_STORAGE_KEY || event.key === null) setLangState(getLang());
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const value = useMemo<LanguageApi>(() => ({ lang, setLang, t: makeT(lang) }), [lang, setLang]);
  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}

/** `[lang, setLang]`. Outside a provider setLang only saves the choice (a page load is then needed to see it). */
export function useLang(): [Lang, (lang: Lang) => void] {
  const ctx = useContext(LanguageContext);
  return ctx ? [ctx.lang, ctx.setLang] : [getLang(), storeLang];
}

/**
 * `t(key, params?)`. Changes identity only when the language changes, so an effect may list it without refetching
 * on every render (but switching the language does run that effect again: keep `t` out of fetch effects).
 */
export function useT(): TFunction {
  const ctx = useContext(LanguageContext);
  return ctx ? ctx.t : makeT(getLang());
}

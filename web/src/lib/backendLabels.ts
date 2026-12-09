/**
 * Texts the backend computes and sends with a code (docs/planning/i18n_plan.md 3.4): the omitted-comparison sentence, the
 * field label of the number table, the fixed sentence of a quality-check note, the reason a report is left out of the
 * newsletters. One rule for all of them (`backendText`): Chinese mode shows the backend's own text, English mode the
 * catalog entry of the code, and the backend's text when the catalog has no entry. They live here (not in the pages)
 * because they have to look at the Chinese the backend sends, which a page may not contain (L-12).
 */
import { monthDay } from "./format";
import { backendText, getLang, translate, translateCode, type Lang, type MessageKey } from "./i18n";
import { readerKey } from "./reportFilters";

/** The English name of a reader value (業務 -> Sales ...), whatever the interface language is. An unknown value as it is. */
export function englishReaderName(reader: string): string {
  const key = readerKey(reader);
  return key ? translate(key, undefined, "en") : reader;
}

function readerName(reader: string, lang: Lang): string {
  const key = readerKey(reader);
  return key ? translate(key, undefined, lang) : reader;
}

/** "Comparison omitted ..." of a number row. Without a code or a text of its own: the sentence of `fallbackCode`. */
export function omittedReasonText(code: string | null | undefined, reason: string | null | undefined, fallbackCode: string): string {
  const hasReason = typeof reason === "string" && reason.trim() !== "";
  // an older backend sends no code: its own text is shown as it is; with neither, the fixed sentence of the report's kind
  return backendText(code ?? (hasReason ? null : fallbackCode), null, reason) ?? translateCode(fallbackCode) ?? "";
}

/** Which of the three omitted sentences a report gets when the backend sent nothing: see routes_reports.omitted_reason. */
export function omittedFallbackCode(isUpload: boolean, hasSharepoint: boolean): string {
  if (!isUpload) return "omitted.see_source";
  return hasSharepoint ? "omitted.see_sharepoint" : "omitted.internal_no_public";
}

/** The label of a place in the number table ("摘要", "重點 2", "研發理由"). */
export function fieldLabelText(
  place: { field: string; field_code?: string | null; field_params?: Record<string, unknown> | null },
  lang: Lang = getLang(),
): string {
  const params: Record<string, unknown> = { ...(place.field_params ?? {}) };
  // the reader inside "{reader} reason" is a data value (研發): name it in the interface language
  if (typeof params.reader === "string") params.reader = readerName(params.reader, lang);
  return backendText(place.field_code, params, place.field, lang) ?? place.field;
}

/** The reader names a code's params hold ("主管、PM、業務、研發"): named in the interface language, joined with commas in English. */
function readerListIn(text: string, lang: Lang): string {
  if (lang === "zh-Hant") return text;
  return text.split("、").map((name) => readerName(name, lang)).join(", ");
}

/**
 * A text the backend made, shown by its code (the catalog) in English and as the backend wrote it in Chinese; the text
 * of the backend when the catalog has no entry (`backendText`). Params that hold reader names are translated.
 */
export function codedText(
  code: string | null | undefined,
  params: Record<string, unknown> | null | undefined,
  text: string | null | undefined,
  lang: Lang = getLang(),
): string | null {
  const given: Record<string, unknown> = { ...(params ?? {}) };
  for (const name of ["wanted", "got"]) {
    if (code === "english.check.readers_mismatch" && typeof given[name] === "string") given[name] = readerListIn(given[name] as string, lang);
  }
  return backendText(code, given, text, lang);
}

/** A list of warning texts with the parallel list of codes (`warning_codes`, same length; may be missing in an older backend). */
export function warningTexts(
  warnings: readonly string[],
  codes: readonly { code?: string | null; params?: Record<string, unknown> | null }[] | null | undefined,
  lang: Lang = getLang(),
): string[] {
  return warnings.map((text, i) => codedText(codes?.[i]?.code, codes?.[i]?.params, text, lang) ?? text);
}

const NUMBER_TYPE_KEY: Record<string, MessageKey> = {
  市場規模: "numtype.market_size",
  金額: "numtype.amount",
  罰款: "numtype.fine",
  CAGR: "numtype.cagr",
  百分比: "numtype.percentage",
  數量: "numtype.count",
  期限: "numtype.deadline",
};

/** The type of a key number (summarize.KEY_TYPES). The data stays as it is; an unknown type is shown as it is. */
export function keyNumberTypeText(type: string, lang: Lang = getLang()): string {
  const key = NUMBER_TYPE_KEY[type];
  return key ? translate(key, undefined, lang) : type;
}

const QUOTE_AT_END = /：「([\s\S]*)」\s*$/;
const OMITTED_MARK = /（內容省略）/g;

/** The text of a quality-check note: its fixed sentence by code, the quoted source text as it is. null: no note. */
export function qualityNoteText(
  note: string | null | undefined,
  code: string | null | undefined,
  params: Record<string, unknown> | null | undefined,
  lang: Lang = getLang(),
): string | null {
  const given: Record<string, unknown> = { ...(params ?? {}) };
  if (code === "quality.note.quote_not_in_source" && typeof note === "string" && typeof given.quote !== "string") {
    const quoted = QUOTE_AT_END.exec(note);
    if (quoted) given.quote = quoted[1];
  }
  if (lang === "en") {
    // several numbers are joined with the Chinese enumeration comma; the English text uses a comma
    if (typeof given.numbers === "string") given.numbers = given.numbers.replace(/、/g, ", ");
    // the checker writes 「（內容省略）」 where it left a quoted sentence out
    for (const [name, value] of Object.entries(given)) {
      if (typeof value === "string") given[name] = value.replace(OMITTED_MARK, translate("quality.content_omitted", undefined, lang));
    }
  }
  const text = backendText(code, given, note, lang);
  // KNOWN LIMIT: a note that mixes several problems has the code `quality.note.other`, so the catalog has no entry and
  // the Chinese note is shown as it is in English mode (only the omitted mark is translated).
  return text !== null && lang === "en" ? text.replace(OMITTED_MARK, translate("quality.content_omitted", undefined, lang)) : text;
}

/** The code of the reason 「已用於 MM/DD 電子報」: the rows with it get a 加回 button. */
export const USED_CODE = "newsletter.excluded.used";

/** Why an adopted report is not in any newsletter. Params are the flat object the backend sent. */
export function excludedReasonText(x: { reason: string; code?: string | null; params?: Record<string, unknown> | null }): string {
  const params = x.params ?? null;
  // "used in an earlier issue": the date param is YYYY-MM-DD; the text shows month/day
  const shown = x.code === USED_CODE && params && typeof params.date === "string" ? { ...params, date: monthDay(params.date) } : params;
  return backendText(x.code, shown, x.reason) ?? "";
}

/** A reader's tab title in the newsletter page: the backend's title (「研發（R&D）」) in Chinese; in English the reader's name. */
export function newsletterTabTitle(reader: string, title: string, lang: Lang = getLang()): string {
  if (lang === "zh-Hant") return title;
  // a title the backend already wrote without Chinese stays; else the English name of the reader value
  if (!/[⺀-〿㐀-鿿＀-￯]/.test(title)) return title;
  return readerName(reader, lang);
}

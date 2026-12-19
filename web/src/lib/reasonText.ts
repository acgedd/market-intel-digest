/**
 * Reasons the server stores as Chinese sentences (reports.report_error, reports.access_evidence and the reason an
 * uploaded PDF failed), shown in the interface language.
 *
 * The server builds these sentences from fixed phrases (src/mir/fullreport.py WHY_* and EVIDENCE_*, the form evidence,
 * summarize.pdf_not_read_note, budget.exceeded_message, process_report_pdf._reason, upload.STALE_MESSAGE and the
 * messages of the errors they wrap) followed by a URL, an exception name or a reason the AI wrote. In English the known
 * phrases are replaced and the full-width punctuation that joins them becomes ASCII.
 *
 * Left exactly as stored: URLs, the text in ( ) right after a URL (the AI's reason why a PDF is not the report) and
 * button labels in 「 」. That keeps a phrase such as 表單 from being replaced inside an address or the AI's words; the AI
 * reason stays Chinese (it cannot be translated without the AI). Old rows need no rewrite: this works on what is stored.
 *
 * The Chinese here is data (what the server stores), not interface text: tests/test_reason_text_map.py checks that the
 * server's phrases are in this file, so a phrase changed there fails a test until it is added here.
 */
import { translate, type Lang, type MessageKey, type Params } from "./i18n";

type Rule = { pattern: RegExp; key: MessageKey; params: (m: string[]) => Params };

const AMOUNT = "([0-9]+(?:\\.[0-9]+)?)";

/** Sentences with values in them, tried first. */
const TEMPLATES: Rule[] = [
  {
    pattern: new RegExp(`預估費用 US\\$${AMOUNT} 超過單份上限 US\\$${AMOUNT}，沒有讀全文`, "g"),
    key: "reason.pdf_not_read",
    params: (m) => ({ estimate: m[1], limit: m[2] }),
  },
  {
    pattern: new RegExp(`本月 AI 花費 US\\$${AMOUNT} 已達上限 US\\$${AMOUNT}，停止呼叫 AI`, "g"),
    key: "reason.monthly_cap",
    params: (m) => ({ spent: m[1], limit: m[2] }),
  },
  { pattern: /連結的網站在付費網站清單（([^）]*)），沒有連線/g, key: "reason.link_site_restricted", params: (m) => ({ site: m[1] }) },
  { pattern: /網站在付費網站清單（([^）]*)），沒有連線/g, key: "reason.site_restricted", params: (m) => ({ site: m[1] }) },
  { pattern: /網頁要求登入或付費（([^）]*)），沒有連線/g, key: "reason.page_login_or_payment", params: (m) => ({ code: m[1] }) },
  {
    pattern: /已達每篇報告的連線上限（([0-9]+) 次），還有 ([0-9]+) 個連結沒有試/g,
    key: "reason.connection_cap",
    params: (m) => ({ max: m[1], left: m[2] }),
  },
  { pattern: new RegExp(`PDF 超過記憶體上限（${AMOUNT} MB）`, "g"), key: "reason.pdf_memory", params: (m) => ({ mb: m[1] }) },
  { pattern: /只有 ([0-9]+) 字，可能是掃描檔或封面/g, key: "reason.too_little_text", params: (m) => ({ n: m[1] }) },
  { pattern: /（([0-9]+(?:\.[0-9]+)?) 秒）/g, key: "reason.seconds", params: (m) => ({ n: m[1] }) },
];

/** Fixed phrases; longer ones first, so a phrase inside a longer one is not replaced on its own. */
const PHRASES: [string, MessageKey][] = (
  [
    ["處理中斷（伺服器重開或處理程序被終止）", "reason.stale"],
    ["AI 回答被截斷（max_output_tokens 太小）", "reason.cut_off_tokens"],
    ["沒有全文也沒有搜尋摘要，無法摘要", "reason.nothing_to_summarize"],
    ["已達本月 AI 花費上限，沒有重寫", "reason.monthly_no_rewrite"],
    ["這篇報告沒有已保存的 PDF 全文", "reason.no_saved_pdf_text"],
    ["無法確認本月 AI 花費上限", "reason.limit_unreadable"],
    ["報告頁沒有找到 PDF 連結", "reason.no_pdf_on_page"],
    ["需要填表單才能取得", "reason.form_needed"],
    ["連結要求登入或付費", "reason.login_or_payment"],
    ["結果無法寫入資料庫", "reason.store_failed"],
    ["不是 http 或 https 連結", "reason.scheme"],
    ["無法啟動背景處理", "reason.not_started"],
    ["robots.txt 不允許", "reason.robots"],
    ["AI 回傳格式不符", "reason.bad_format"],
    ["沒有找到下載連結", "reason.no_link"],
    ["不支援的壓縮格式", "reason.encoding"],
    ["PDF 與報告不符", "reason.other_document"],
    ["AI 回答被截斷", "reason.cut_off"],
    ["連結含帳號密碼", "reason.credentials"],
    ["連結格式不正確", "reason.malformed"],
    ["找不到這篇報告", "reason.not_found"],
    ["付費網站清單", "reason.restricted_list"],
    ["頁面上有表單", "reason.page_has_form"],
    ["連結不是 PDF", "reason.not_pdf"],
    ["PDF 無法讀取", "reason.unreadable"],
    ["頁數超過上限", "reason.too_many_pages"],
    ["沒有可讀文字", "reason.no_text"],
    ["網頁無法讀取", "reason.page"],
    ["處理時出錯", "reason.processing_error"],
    ["轉址太多次", "reason.redirects"],
    ["沒有讀全文", "reason.pdf_not_read_short"],
    ["拒絕回答", "reason.refused"],
    ["檔案太大", "reason.too_large"],
    ["內部位址", "reason.internal"],
    ["文字過長", "reason.too_long"],
    ["寫入失敗", "reason.write_failed"],
    ["連線失敗", "reason.network"],
    ["下載成功", "reason.downloaded"],
    ["取得失敗", "reason.failed"],
    ["摘要失敗", "reason.summary_failed"],
    ["表單", "reason.form"],
    ["按鈕", "reason.button"],
    ["逾時", "reason.timeout"],
  ] as [string, MessageKey][]
).sort((a, b) => b[0].length - a[0].length);

/** A piece of the stored text: `keep` is shown exactly as stored, the rest is translated. */
type Piece = { text: string; keep: boolean };

const URL_AT = /^https?:\/\/[^\s；（）「」]+/;

/** Where the bracket that opens at `start` closes (nested ones counted), or -1. */
function closing(text: string, start: number, open: string, close: string): number {
  let depth = 0;
  for (let i = start; i < text.length; i++) {
    if (text[i] === open) depth++;
    else if (text[i] === close && --depth === 0) return i;
  }
  return -1;
}

/** URLs, the （…） right after a URL, and the inside of 「…」 are kept; the rest is to translate. */
function split(text: string): Piece[] {
  const pieces: Piece[] = [];
  let plain = "";
  const flush = () => {
    if (plain) pieces.push({ text: plain, keep: false });
    plain = "";
  };
  let i = 0;
  while (i < text.length) {
    const url = URL_AT.exec(text.slice(i));
    if (url && (i === 0 || !/[A-Za-z0-9]/.test(text[i - 1]))) {
      flush();
      pieces.push({ text: url[0], keep: true });
      i += url[0].length;
      if (text[i] === "（") {
        const end = closing(text, i, "（", "）");
        if (end > i) {
          pieces.push({ text: "（", keep: false }, { text: text.slice(i + 1, end), keep: true }, { text: "）", keep: false });
          i = end + 1;
        }
      }
      continue;
    }
    if (text[i] === "「") {
      const end = text.indexOf("」", i + 1);
      if (end > i) {
        plain += "「";
        flush();
        pieces.push({ text: text.slice(i + 1, end), keep: true });
        plain = "」";
        i = end + 1;
        continue;
      }
    }
    plain += text[i];
    i++;
  }
  flush();
  return pieces;
}

/** The known phrases of one piece in English, its full-width punctuation as ASCII. */
function translatePiece(text: string): string {
  let out = text;
  for (const rule of TEMPLATES) {
    out = out.replace(rule.pattern, (...args: unknown[]) => {
      const groups = args.filter((a): a is string => typeof a === "string");
      return translate(rule.key, rule.params(groups), "en");
    });
  }
  for (const [phrase, key] of PHRASES) out = out.split(phrase).join(translate(key, undefined, "en"));
  out = out
    .replace(/」「/g, '" "')
    .replace(/「/g, ' "')
    .replace(/」/g, '"')
    .replace(/：/g, ": ")
    .replace(/；/g, "; ")
    .replace(/（/g, " (")
    .replace(/）/g, ")")
    .replace(/、/g, ", ");
  // what the replacements doubled: "Timed out (8 s): ", "(form: x, y; button "Download")"
  return out.replace(/ {2,}/g, " ").replace(/\( /g, "(").replace(/ \)/g, ")").replace(/ ([:;,])/g, "$1");
}

/** `text` in `lang`. Chinese: unchanged. English: the known phrases replaced (see the top of this file). */
export function localizeReason(text: string, lang: Lang): string;
export function localizeReason(text: string | null | undefined, lang: Lang): string | null | undefined;
export function localizeReason(text: string | null | undefined, lang: Lang): string | null | undefined {
  if (!text || lang !== "en") return text;
  const out = split(text)
    .map((p) => (p.keep ? p.text : translatePiece(p.text)))
    .join("");
  return out.replace(/ {2,}/g, " ").trim();
}

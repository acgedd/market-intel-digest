import { describe, expect, it } from "vitest";
import { CJK } from "../test/i18nContract";
import { localizeReason } from "./reasonText";

const en = (text: string) => localizeReason(text, "en");

describe("localizeReason: reasons the server stores in Chinese", () => {
  it("Chinese interface: the stored text as it is", () => {
    const stored = "PDF 與報告不符：https://a.example/r.pdf（這是產品型錄，不是報告）";
    expect(localizeReason(stored, "zh-Hant")).toBe(stored);
  });

  it("empty and missing values stay as they are", () => {
    expect(localizeReason(null, "en")).toBeNull();
    expect(localizeReason(undefined, "en")).toBeUndefined();
    expect(localizeReason("", "en")).toBe("");
  });

  it("the case seen on the live site: phrase in English, URL kept, the AI's own reason kept", () => {
    expect(en("PDF 與報告不符：https://a.example/x_y-2024.pdf（這是產品型錄，不是報告）")).toBe(
      "The PDF does not match the report: https://a.example/x_y-2024.pdf (這是產品型錄，不是報告)",
    );
  });

  it("several reasons joined by ；", () => {
    expect(en("HTTP 404：https://a.example/a.pdf；robots.txt 不允許：https://b.example/b.pdf；逾時（8 秒）：https://c.example/c")).toBe(
      "HTTP 404: https://a.example/a.pdf; Not allowed by robots.txt: https://b.example/b.pdf; Timed out (8 s): https://c.example/c",
    );
  });

  it.each([
    ["檔案太大（over 75 MB）：https://a.example/a.pdf", "File too large (over 75 MB): https://a.example/a.pdf"],
    ["連結不是 PDF：https://a.example/a", "The link is not a PDF: https://a.example/a"],
    ["PDF 無法讀取（PdfReadError）：https://a.example/a.pdf", "The PDF cannot be read (PdfReadError): https://a.example/a.pdf"],
    ["頁數超過上限（900 pages (limit 500)）：https://a.example/a.pdf", "Too many pages (900 pages (limit 500)): https://a.example/a.pdf"],
    ["內部位址（10.0.0.1）：https://a.example/a", "Internal address (10.0.0.1): https://a.example/a"],
    ["沒有可讀文字（只有 12 字，可能是掃描檔或封面）：https://a.example/a.pdf", "No readable text (only 12 characters, maybe a scan or a cover page): https://a.example/a.pdf"],
    ["文字過長：https://a.example/a.pdf", "Text too long: https://a.example/a.pdf"],
    ["連結含帳號密碼：https://a.example/a", "The link contains a user name or password: https://a.example/a"],
    ["連結格式不正確：https://a.example/a", "Malformed link: https://a.example/a"],
    ["不支援的壓縮格式（br）：https://a.example/a", "Unsupported compression (br): https://a.example/a"],
    ["網頁無法讀取（too large）：https://a.example/a", "The web page cannot be read (too large): https://a.example/a"],
    ["寫入失敗（OSError）：https://a.example/a.pdf", "Could not write the file (OSError): https://a.example/a.pdf"],
    ["結果無法寫入資料庫（OperationalError: database is locked）", "Could not save the result in the database (OperationalError: database is locked)"],
    ["連線失敗（ConnectError）：https://a.example/a", "Connection failed (ConnectError): https://a.example/a"],
    ["不是 http 或 https 連結：ftp://a.example/a", "Not a valid http or https link: ftp://a.example/a"],
    ["轉址太多次：https://a.example/a", "Too many redirects: https://a.example/a"],
  ])("failure %s", (stored, shown) => {
    expect(en(stored)).toBe(shown);
  });

  it.each([
    ["下載成功：https://a.example/r.pdf", "Downloaded: https://a.example/r.pdf"],
    ["取得失敗：HTTP 403：https://a.example/r.pdf", "Download failed: HTTP 403: https://a.example/r.pdf"],
    ["沒有找到下載連結", "No download link found"],
    ["報告頁沒有找到 PDF 連結：https://a.example/report", "No PDF link found on the report page: https://a.example/report"],
    [
      "連結的網站在付費網站清單（gartner.com），沒有連線：https://gartner.com/r",
      "The link's site is on the paid-site list (gartner.com), not contacted: https://gartner.com/r",
    ],
    ["網站在付費網站清單（idc.com），沒有連線", "The site is on the paid-site list (idc.com), not contacted"],
    ["連結要求登入或付費（HTTP 402）：https://a.example/r", "The link asks for a login or payment (HTTP 402): https://a.example/r"],
    [
      "需要填表單才能取得（表單：hubspot、marketo；按鈕「Download」「Get the report」）：https://a.example/r",
      'A form must be filled in to get it (form: hubspot, marketo; button "Download" "Get the report"): https://a.example/r',
    ],
    ["需要填表單才能取得（頁面上有表單）：https://a.example/r", "A form must be filled in to get it (the page has a form): https://a.example/r"],
  ])("access basis %s", (stored, shown) => {
    expect(en(stored)).toBe(shown);
  });

  it.each([
    ["預估費用 US$0.62 超過單份上限 US$0.5，沒有讀全文", "Estimated cost US$0.62 is over the limit for one report (US$0.5); the full text was not read"],
    ["本月 AI 花費 US$10.02 已達上限 US$10，停止呼叫 AI", "This month's AI spending US$10.02 reached the limit US$10; AI calls stopped"],
    ["摘要失敗：output was cut", "Summary failed: output was cut"],
    ["處理時出錯（KeyError）：'x'", "Error while processing (KeyError): 'x'"],
    ["處理中斷（伺服器重開或處理程序被終止）", "Processing stopped (the server restarted or the process was ended)"],
  ])("summary and upload %s", (stored, shown) => {
    expect(en(stored)).toBe(shown);
  });

  it.each([
    ["網頁要求登入或付費（HTTP 402），沒有連線", "The page asks for a login or payment (HTTP 402), not contacted"],
    [
      "已達每篇報告的連線上限（8 次），還有 3 個連結沒有試",
      "Reached the limit of 8 connections for one report; 3 links not tried",
    ],
    ["無法啟動背景處理：OSError", "Could not start the background processing: OSError"],
    [
      "PDF 無法讀取（PDF 超過記憶體上限（256 MB））：https://a.example/a.pdf",
      "The PDF cannot be read (the PDF needs more memory than the limit (256 MB)): https://a.example/a.pdf",
    ],
    ["摘要失敗：AI 回答被截斷（max_output_tokens 太小）", "Summary failed: The AI answer was cut off (max_output_tokens too small)"],
    ["摘要失敗：AI 回傳格式不符（summary：field required）", "Summary failed: The AI answer is not in the expected format (summary: field required)"],
    ["摘要失敗：這篇報告沒有已保存的 PDF 全文", "Summary failed: This report has no saved PDF text"],
    ["摘要失敗：找不到這篇報告", "Summary failed: Report not found"],
    ["摘要失敗：沒有全文也沒有搜尋摘要，無法摘要", "Summary failed: No full text and no search snippet, nothing to summarize"],
    ["摘要失敗：claude-sonnet-5-5 拒絕回答：refusal", "Summary failed: claude-sonnet-5-5 refused to answer: refusal"],
    ["無法確認本月 AI 花費上限：OperationalError", "Could not check this month's AI limit: OperationalError"],
  ])("other stored errors %s", (stored, shown) => {
    expect(en(stored)).toBe(shown);
  });

  it("a URL is kept exactly, even with Chinese or full-width characters in it", () => {
    expect(en("下載成功：https://a.example/表單.pdf")).toBe("Downloaded: https://a.example/表單.pdf");
    expect(en("文字過長：https://a.example/報告、final.pdf")).toBe("Text too long: https://a.example/報告、final.pdf");
  });

  it("the AI's reason after the URL is kept exactly, even when it holds a known phrase", () => {
    expect(en("PDF 與報告不符：https://a.example/r.pdf（這是申請表單頁、按鈕說明：3 : 1）")).toBe(
      "The PDF does not match the report: https://a.example/r.pdf (這是申請表單頁、按鈕說明：3 : 1)",
    );
  });

  it("a button label is kept exactly", () => {
    expect(en("需要填表單才能取得（按鈕「填寫表單下載」）：https://a.example/r")).toBe(
      'A form must be filled in to get it (button "填寫表單下載"): https://a.example/r',
    );
  });

  it("a 、 inside the AI's own Chinese words stays", () => {
    expect(en("PDF 與報告不符：https://a.example/r.pdf（型錄、簡介，不是報告）")).toBe(
      "The PDF does not match the report: https://a.example/r.pdf (型錄、簡介，不是報告)",
    );
  });

  it("text it does not know is left as it is", () => {
    expect(en("HTTP 500：https://a.example/r")).toBe("HTTP 500: https://a.example/r");
    expect(en("something else")).toBe("something else");
  });

  it("no Chinese is left in any program-made sample", () => {
    for (const stored of ["檔案太大：u", "沒有找到下載連結", "需要填表單才能取得（表單：x；按鈕「y」）：u", "逾時（30 秒）：u"]) {
      expect(en(stored), stored).not.toMatch(CJK);
    }
  });
});

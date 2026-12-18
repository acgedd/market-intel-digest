"""Full report, part B: a free PDF is downloaded and read in full (docs/features/full_report.feature, FP-01 ... FP-30).

Backend tests. This file holds the interface contract (below) and the tests of the foundations: settings, database
columns and migrate, the PDF folder, the command line, the deploy bundle. The other areas are in
    tests/test_full_report_b_links.py     find_report_links, detect_form, what the extract step stores
    tests/test_full_report_b_step.py      the full-report step (mir.fullreport.run_fullreport)
    tests/test_full_report_b_summary.py   summary from the PDF text, cost cap, monthly cap, English version
    tests/test_full_report_b_api.py       has_pdf / summary_source, detail fields, GET /api/reports/{id}/pdf
    tests/test_full_report_b_outputs.py   export zip and newsletter labels
    tests/test_full_report_b_pipeline.py  the new pipeline step
    tests/test_full_report_b_hardening.py bounded work on hostile pages and PDFs, text-aware cost estimate
    tests/test_full_report_b_review.py    the rules added after the code and security reviews (marked [R] below)
    tests/test_full_report_b_matching.py  second round [R2]: which links, buttons and PDFs count; outages
    tests/test_full_report_b_upgrade.py   second round [R2]: a PDF that arrives after the summary, redo, duplicates
    tests/test_full_report_b_identity.py  third round [R3]: the AI check that a downloaded PDF is the report, and more
    tests/test_fetch_hardening.py         hostile servers, addresses, pages and texts (marked [S] below)
    tests/full_report_b_support.py        builders shared by these files (not a test module)

INTERFACE CONTRACT (what these tests check; the implementation follows it)
==========================================================================

Scenarios: docs/features/full_report.feature, FP-01 ... FP-30. Part A (FR-xx) is done and its contract is at the top
of tests/test_full_report_a.py; nothing of part A changes. Part C (FG-xx: the client uploads a PDF to an existing
report, the "待下載" count, "不下載") is NOT in this part.

Tests never use the network and never cost money: temporary SQLite, a fake fetch transport (httpx.MockTransport
inside a real PoliteFetcher, as tests/test_extract.py does), a fake AI client, PDFs made in the test
(tests/upload_support.make_pdf), MIR_PDF_DIR pointing into tmp_path.

1. Database (all nullable; init_db / python -m mir.api migrate add them to an older database)
---------------------------------------------------------------------------------------------
reports:
- report_links    TEXT, JSON list of candidate links found on the page at extract time, at most 5:
                  [{"url": <absolute http(s) url>, "text": <link text, at most 120 chars>, "kind": "pdf"|"page"}].
                  "[]" = the page was looked at and has none. NULL = never looked at (report extracted before part B).
- form_fields     TEXT, JSON of what detect_form found on the page ({"signals": [...], "fields": [...], "cta": [...]}),
                  or NULL.
- access_evidence TEXT: one sentence saying why report_access has its value (shown to the client).
- report_error    TEXT: why the full report could not be obtained or read (shown to the client), else NULL.
- pdf_url         TEXT: where the saved PDF was downloaded from (final URL).
- pdf_sha256      String(64), lowercase hex. The file is <MIR_PDF_DIR>/<pdf_sha256>.pdf.
- pdf_bytes Integer, pdf_pages Integer, pdf_source String(16) ("download"; part C adds "upload"),
  pdf_fetched_at DateTime (UTC).
- report_text     TEXT: the text of the whole PDF (never cut in the database, never returned by the API).
- report_text_used_chars Integer: how many characters of report_text the saved summary was written from (set by the
  summary step; NULL when the summary was not written from the PDF).
- report_retries Integer [R]: how often a report was tried again without --redo (NULL or 0: never).
- summary_pdf_sha256 String(64) [R2]: the pdf_sha256 a report_pdf summary was written from. NULL = not recorded: a
  summary from the web page, or a report_pdf summary older than this column, which counts as written from the saved PDF.
- full_text_tries Integer [R2]: failed tries to write the summary again from the saved PDF (NULL again with a new text).
- pdf_title TEXT, pdf_link_text TEXT [R3]: the title stored inside the saved PDF, and the text of the link to it.
- pdf_checked_sha256 String(64) [R3]: the pdf_sha256 that was found to be the report itself (section 6a). NULL or
  another value: not checked yet.
- pdf_refused TEXT, JSON [R3]: {"files": [{"sha256", "url", "reason"}] (the last 5 downloads that were not the report),
  "search_again": bool}. NULL again after a redo. None of these four is returned by the API.

reports.report_access (exists since part A) is now written by the full-report step. report_curation is never written
by it: a manual type or access always wins and stays (FP-26).

New basis value: mir.db.BASIS_REPORT_PDF = "report_pdf" for reports.summary_basis.

2. Settings
-----------
config/fullreport.toml, read by mir.settings.load_fullreport_settings(path=FULLREPORT_SETTINGS_PATH) -> frozen
dataclass FullReportSettings (the path argument is optional, like the other loaders;
mir.settings.FULLREPORT_SETTINGS_PATH is <project>/config/fullreport.toml):
- max_connections_per_report = 3   page and file requests made for one report by the full-report step
                                   (a robots.txt request and the hops of a redirect are not counted)
- link_words    list of lower-case words/phrases that make a link or button a download candidate; the project file
                has at least "download", "get your copy", "white paper", "whitepaper", "e-book", "ebook", "下載",
                "白皮書"
- form_signals  table [form_signals]: name -> list of markers searched in the HTML (case-insensitive); the project
                file has Marketo = ["mktoform", "munchkin"], HubSpot = ["hsforms", "hbspt.forms"], Pardot = ["pardot"],
                Eloqua = ["elqform", "eloqua"]
- relevance_levels = ["高", "中"]
- min_pdf_text_chars = 200
[R] Newer keys; a file without them loads with these defaults:
- max_pdf_text_chars = 3000000     a PDF with more text is not saved
- max_retries = 2                  further tries of a failed report by later runs (0 = none)
- max_reports_per_run = 40         for one run of the pipeline (the command line has its own --limit, default none)
- min_title_match_words = 2        see "matches the report" in section 4
- min_title_match_share = 0.6      [R2] (above 0, at most 1)
- ignored_link_hosts               [R2] facebook.com, x.com, linkedin.com ...: never a candidate (subdomains included)
- tracker_markers                  [R2] munchkin, pardot, eloqua: form markers that only say who counts the visitors
- title_stop_words                 never compared (the, and, for, with, from, report, white, paper, whitepaper,
                                   download, pdf, new, 報告, 白皮書 ...)
- title_generic_words              count, but never alone (state, global, annual, market, technology ...)
- other_document_words             a link or file named like this is another document (terms, privacy, brochure,
                                   sample, flyer, press kit, case study, 樣本 ...; [R3] executive summary, infographic,
                                   press release, platform overview, buyers guide, agenda, 產品手冊, 解決方案 ...),
                                   whole words, singular or plural (studies = study)
[R2] link_words of the project file also has read the report, full report, get the report, get access, 完整報告 ...
Whole numbers of at least 1 (max_retries: 0); lists of strings, stored in lower case; else SettingsError.
config/extract.toml: max_download_seconds = 120 (ExtractSettings; default when missing; a positive number).
The fields have these names; dataclasses.replace(settings, max_connections_per_report=1) works. Missing file, a
missing key, or a wrong type or value (max_connections_per_report not an integer of at least 1, link_words not a
non-empty list of strings, a relevance level outside 高 / 中 / 低, min_pdf_text_chars below 1, a form_signals entry
that is not a list of strings) -> SettingsError, like the other settings.

config/summarize.toml gets a table [full_report] -> new SummarizeSettings fields with defaults, so existing code that
builds SummarizeSettings keeps working and a file without the table loads with the defaults:
- max_report_chars = 300000       only the first N characters of report_text are sent to the AI
- max_cost_usd_per_report = 0.5   estimated input cost above this: the PDF is not read
- chars_per_token = 2.5           for the estimate
- [R2, R3] max_full_text_upgrades_per_run = 3 (0 = none), max_full_text_tries = 2 (at least 1)
- [R3] identity_prompt_version = "report_identity_v1" (letters, digits and _; else SettingsError),
  max_identity_checks_per_run = 40 (0 = none before the summaries)
A value that is not a positive number (max_report_chars: a positive integer) -> SettingsError.

Environment: MIR_PDF_DIR = folder of the saved PDFs; default <project root>/data/pdfs. "~" is expanded.
mir.fullreport.pdf_dir() -> Path (reads the environment at call time, creates nothing);
mir.fullreport.pdf_path(sha256: str) -> Path = pdf_dir() / "<sha256>.pdf"; raises ValueError unless the argument is
exactly 64 characters of 0-9a-f (the whole string: a trailing newline, upper case, a path or ".pdf" is refused).

3. Extract step (src/mir/extract.py)
------------------------------------
Two pure functions (no network, never raise on bad HTML):

find_report_links(body: bytes, base_url: str, settings: FullReportSettings, title: str | None = None) -> list[dict]
(title [R2]: of the report, for the exception of other_document_words; the extract step gives the page's title)
- an <a href> whose URL path ends in .pdf (case-insensitive, query string ignored) is kind "pdf";
- any other <a href> whose visible text, title or aria-label contains one of link_words (case-insensitive) is
  kind "page";
- URLs are made absolute against base_url; only http/https; fragment removed (the query string is kept); mailto:,
  javascript:, data: and links back to base_url itself are dropped; duplicates dropped (first wins);
- [R] links in the frame of the page are left out; so are URLs with a user name or password. [R2] The nearest element
  decides: <header>, <nav>, <footer> (role banner, navigation, contentinfo) is frame, <main>, <article> (role main,
  article) is content; a <header> or <footer> inside content is content, a menu never is;
- [R2] a Latin link word counts at the beginning of a word only (ebook: not in Facebook), a Chinese one anywhere; also
  for cta;
- [R2] left out: links to ignored_link_hosts, and links whose text or URL path has one of other_document_words that the
  title does not have (the text does not count against a file that is itself named like the report);
- "text" is the visible text of the link with runs of white space made one space, at most 120 characters;
- order: [R2] by how many different title words are in the link text and the URL path (0 without a subject word), the
  most first; equals, and everything without a title: all "pdf" before all "page", each in document order; at most 5
  in total, the first ones of that order.

detect_form(body: bytes, settings: FullReportSettings, title: str | None = None) -> dict | None
- signals: names of the form_signals groups with a marker in the HTML, plus "form" when the page has a <form> with an
  email input (type="email" or a name/id containing "email") that is not a search form;
- fields: names (or labels) of the visible inputs of such a form (hidden inputs are left out), at most 20 (empty when
  the form is loaded by script);
- cta: texts (white space made one space, like link texts) of <button> elements and of <a> without a usable href
  (missing, "#", "#form", javascript:) that contain one of link_words, at most 5; [R2] not those that offer another
  document (Download Sample PDF);
- None when all three are empty. Otherwise a dict with exactly these three keys, each a list of strings.

run_extract stores both for an HTML page (report_links JSON, "[]" when none; form_fields JSON or NULL), using
load_fullreport_settings(). When the report's own URL is a PDF, report_links is
[{"url": <final url>, "text": "", "kind": "pdf"}]. Nothing else about the extract step changes (statuses, reasons,
activity rows, extracted_text).

[R] PoliteFetcher: one fetch may take max_download_seconds as a whole: connecting, headers, robots.txt, redirects and
body together [S], without the pauses the fetcher itself makes between two requests; then it is a timeout ("timeout
after <N>s" in the extract step, 逾時（<N> 秒）in the full-report step). A host written with a trailing dot
(gartner.com.) is the same host, for _host and for the restricted list.

[S] What the fetcher and the extract step refuse, for pages, files, redirects and robots.txt alike. Nothing is sent to
such an address; the reason is final (is_retryable is False) unless it says otherwise:
- compression: "Accept-Encoding: gzip" is sent, one layer of gzip is read (several members are one text). Another real
  compression (br, zstd, deflate, compress ...) or a second layer, and [R3] a label that is no compression (aws-chunked,
  pdf) when the body does not begin with %PDF-, < or a byte order mark -> UnsupportedEncoding, "unsupported Content-Encoding: <value>". max_download_mb holds for
  the bytes that arrive and for what they expand to. Gzip data that is cut or broken is a network error (retryable).
- restricted list: checked against the host httpx really contacts (also with another character for the dot). A
  robots.txt that redirects to a restricted site: nobody is contacted, the page counts as forbidden by robots.txt.
- an address with a user name or password -> extract_status blocked, "address with a user name or password ...".
- an address that cannot be read (port, host name, characters, two readers see different hosts, over 8,000
  characters) -> MalformedUrl, extract_status failed.
- a page with a tag of more than 64 KB (quoted values, such as an inline image, not counted) or an absurd number of
  attributes -> PageRefused, "page refused: ...", before any parser sees it; find_report_links gives [] and
  detect_form None. A page of more than 1 MB or 10,000 tags is read in its own process, at most 60 seconds (then "page
  refused: reading it took longer than 60s, stopped"). Only the first 5 MB of a page are read (the activity row says
  so). [R3] A page whose absurd tag is only seen when scripts, styles and comments are read as tags (extract.page_risk)
  is not refused: its text, its links and its form are read in a child process (parse_html_limited,
  read_links_and_form), at most 20 seconds each. find_report_links and detect_form themselves still give [] and None.
- the reason for an internal address names the host, never the address it resolves to. [R3] 64:ff9b::/96 is internal.
final_url and the report's own PDF in report_links: the address before the redirect when the one after it is signed for
a short time (signature, token, credential, [R3] key, ticket, code, hash ... among its parameters) or has a session id in
its path (;jsessionid=).
[R3] Link scoring reads the first 300 characters of the title, once per page, and at most 2,000 links of a page.

4. Full-report step (new module src/mir/fullreport.py)
------------------------------------------------------
run_fullreport(*, engine=None, settings: FullReportSettings | None = None, fetcher: PoliteFetcher | None = None,
               ids: list[int] | None = None, limit: int | None = None, redo: bool = False,
               today=None, run_id: str | None = None, echo=None) -> FullReportSummary
FullReportSummary (a dataclass; only run_id is required): run_id, counts (Counter keyed by the access value written),
report_ids (handled, in order), saved (number of PDFs stored by this run), waiting [R] (selected reports the limit
left for a later run).

CLI: python -m mir fullreport [--ids 1,2] [--limit N] [--redo] (mir.__main__.COMMANDS["fullreport"] ==
"mir.fullreport"; mir.fullreport.main(argv) starts with sys.stdout.reconfigure(encoding="utf-8"), calls
run_fullreport(ids=[1, 2], limit=N, redo=True/False, ...) and returns an int).

Selection: status is not excluded, relevance in relevance_levels, EFFECTIVE type (curation.effective_content_type) is
full_report, source_type != "upload", duplicate_of IS NULL [R2], and reports.report_access IS NULL (never tried) or
worth another try [R, R2]: access failed or form_required, AT LEAST ONE reason in report_error is 逾時, 連線失敗,
HTTP 5xx, [R3] 429 or 408, 寫入失敗 or [R3] a locked database, and report_retries < max_retries. Such a try adds 1 to
report_retries; every other failure is final until redo. redo=True takes reports whatever their auto access is (their
old pdf_* / report_error / access_evidence are replaced, report_retries starts again).
A report of any other type or relevance is never downloaded, even with ids (FP-15).
[R] Order: never tried reports without a summary (id order), never tried reports with one ([R3] in the order of
curation.in_order_of_use: adopted and not used in a newsletter yet, the other adopted ones, the rest; newest first in
each), then the retries (least often tried first, then id); with redo plain id order. limit cuts that list, so reports
that keep failing can never use up a limited run.

[R2] A redo never touches the summary. Same text (whatever the bytes): the summary still counts as written from the
saved PDF, and a cost-cap note in report_error stays. Another text: summary_pdf_sha256 keeps the sha256 the summary
was written from, so the summary step writes it again (section 6); FullReportSummary.waiting_for_rewrite lists every
report that got a PDF its summary was not written from, and the command line prints them.
[R, R2] The old <sha256>.pdf is removed when no other report has that sha256 and the file was neither written nor used
in the last 10 minutes (another process may be saving it; saving a file that is already there renews its time)
(fullreport.remove_unreferenced_pdf). A file that cannot be removed is an error row, never an exception.
[R3] The look for other reports and the removal happen under one write lock, and _store looks under the same lock
whether the file of its report is still there and writes it again if not. So the file of a refused PDF (6a) goes away
at once, unless somebody has used it since the refused report was stored. Every other program that stores a report's
PDF must do the same (lock_for_writing, then _write_pdf, then the row).

For each report, in this order:
1. The report's own host is on the restricted list (ExtractSettings.is_restricted) or its extract result was
   HTTP 401/402 (extract_status == "restricted") -> access paid; NO request at all. The evidence contains
   「付費網站清單」 for the list, and the HTTP status ("HTTP 401" / "HTTP 402", from extract_error) otherwise.
2. Candidates = stored report_links. NULL (old report) -> the page (final_url or url) is fetched once (counts as one
   connection) and find_report_links / detect_form run on it; the results are stored.
3. Try the candidates ([R2] sorted the same way with the report's title, also the ones stored earlier; links found on
   a landing page join that order) while fewer than max_connections_per_report connections were made (a connection = one
   call of PoliteFetcher.fetch for a page or a file):
   - kind "pdf": fetch; the answer is a PDF (content type or %PDF- start) -> check it (below).
     Anything else (an HTML page behind a .pdf link) -> that attempt failed: 連結不是 PDF.
   - kind "page": fetch; if the answer is itself a PDF -> check it. If HTML: find_report_links on it and only its "pdf"
     links are appended to the candidates (ONE level: a page found on a second page is never followed);
     detect_form on it is remembered (the form of the landing page counts as evidence).
   - [R] a URL with a user name or password is never requested and is not a connection: 連結含帳號密碼 (the URL is
     written without them). A file that a redirect to such a URL led to is not used either.
   Every request goes through PoliteFetcher.fetch (GET only, restricted list, robots.txt, SSRF guard, size limit,
   per-site interval, redirects). The module never sends POST/PUT, never fills in or submits a form (FP-05).
4. Checking a downloaded PDF: it starts with %PDF- [R], parse_pdf_isolated (page limit, decompression limits, time
   limit; an encrypted or broken file fails), between min_pdf_text_chars and max_pdf_text_chars [R] characters of
   text, and it matches the report [R]. A PDF that fails is NOT saved; the next candidate is tried.
   [R2] Matches the report (mir.title_match.pdf_matches_title; calling another document 全文 is much worse than missing
   one). Title words = lower-cased runs of letters/digits of 3 or more characters, 2-character terms in capitals or
   with a digit (OT, 5G); a Chinese run without stop and general words is ONE word, found when half of its pairs are.
   No words: title_stop_words. General: title_generic_words and years. Never subject: the words of the host, of the
   publisher, and of the site name after the title's last separator. The rest is the subject. Accepted when ONE holds:
   a. the whole title (without the site name; at least two words or 4 Chinese characters that are no stop words) is in
      the PDF's title or first 3,000 characters (a title of general words only: first 200), or the file name, link text
      or PDF title is a piece of the title of at least 3 words, 2 of them subject words;
   b. link text + file name + PDF title have min_title_match_words title words, one a subject word (a Chinese word of
      4 or more characters that is there completely counts twice), and with the first 3,000 characters
      min_title_match_share of the subject words;
   c. the first 3,000 characters have 0.8 of the subject words and at least 3 of them; not when the page the link is
      on (or the report's own page) has form-and-button evidence;
   d. title and PDF in different scripts: link text + file name have two Latin terms of the title, one a subject word;
      or the link text has a link word in the script of the title, the PDF is the only PDF candidate of the page, on
      the same registered domain, and the page has no form-and-button evidence;
   e. the PDF is the report's own address (url or final_url, or what it leads to), fragments ignored.
   Refused before that (not e): a file name with one of other_document_words the title does not have; such a link text
   when the file name does not name the report; [R3] years in link, file name, PDF title or the first 300 characters
   when none of them is a year of the title. A title without a usable word proves nothing.
   [R3] When the page the link is on, or the report's own page, has form-and-button evidence, a to d do not count:
   accepted only when link text + file name + PDF title have 0.8 of ALL title words (subject, general, years) or one of
   them has the whole title, or the text of the PDF begins with the whole title.
   Only the first 300 characters of the title are used. These rules only decide which file is kept; whether it is the
   report is asked once more in section 6a.
5. First PDF that passes: written to pdf_path(sha256 of the bytes) (folder created if missing; written to a temporary
   name and renamed, no temporary file is left behind; if the file already exists it is not written again: FP-16),
   and the report gets pdf_url, pdf_sha256, pdf_bytes, pdf_pages, pdf_source="download", pdf_fetched_at, report_text,
   report_error=NULL, access free, evidence 下載成功：<pdf url>. Remaining candidates are not tried.
6. No PDF saved -> exactly one of, in this priority:
   - form_required [R]: detect_form of the report's page or of a landing page has at least one entry in signals AND
     one in cta. A landing page also counts when it has no PDF link, the text of the link to it has one of
     link_words, and it has "form" in signals or [R2] a marker of form_signals that is not in tracker_markers. A button
     alone, a tracker alone or a newsletter form alone never counts. [R2] A landing page whose own address has one of
     other_document_words is ignored. Evidence names the signals, the cta text when there is one, and the URL of the
     page the form is on.
   - paid: a candidate was refused as restricted site (evidence contains 「付費網站清單」) or HTTP 401/402 (evidence
     contains "HTTP 401" / "HTTP 402").
   - failed: at least one candidate was tried and failed. report_error = the reasons of the attempts joined with 「；」
     (at most 500 chars). Each reason contains what it was, in these words:
         robots.txt forbids it            robots.txt 不允許
         [R2] robots.txt answers 5xx      HTTP <code>（robots.txt）   (an outage; a robots.txt that times out or
                                          cannot be reached: 逾時, 連線失敗)
         HTTP status                      HTTP <code>
         too large (max_download_mb)      檔案太大
         not a PDF                        連結不是 PDF
         encrypted or broken PDF          PDF 無法讀取
         more than max_pdf_pages pages    頁數超過上限
         timeout                          逾時
         internal address                 內部位址
         too little text                  沒有可讀文字
         write error                      寫入失敗
         [R] too much text                文字過長
         [R] another document             PDF 與報告不符
         [R] user name in the URL         連結含帳號密碼 (also when a redirect leads to one)
         [S] not a valid address          連結格式不正確 (also a link over 2,000 characters; not a connection)
         [S] compression not read         不支援的壓縮格式（<Content-Encoding>）
         [S] page refused                 網頁無法讀取（<why>）
     Evidence: 取得失敗：<first reason>.
   - unknown: no candidate and no qualifying form. Evidence: 沒有找到下載連結.
   [R] report_error lists the failed attempts for form_required and paid too (NULL when none failed; unknown has
   none). Only for access failed is the activity row an error.
   (Not decided here: a "page" candidate that was read but offered no PDF link, with nothing else failing and no
   form. The tests accept failed or unknown for it.)
7. One activity_log row per report, step "fullreport": reason contains report_id=<id> and access=<value>; error= the
   report_error when the access is failed (status error, shown on the dashboard). At the end one row of step
   "fullreport_run" with the counts (its reason has <access>=<count> for every access value that occurred, e.g.
   "free=1 failed=2", like extract_run); it is written even when no report was handled. A report's failure never
   raises and never stops the run; an unexpected exception for one report is caught, written as failed with the
   exception text in report_error, and the run goes on. Anything that looks like an API key is masked (db.redact)
   in report_error and access_evidence too: both are shown on the page.
   [S] No evidence, reason, log row or pdf_url holds a password or a temporary key: an address with a signature-like
   parameter is written without its parameters (extract.display_url), and pdf_url is the address before the redirect
   when the final one is signed. report_text holds at most 100 spaces and 40 digits in a row (fullreport.storable).

5. Pipeline (src/mir/pipeline.py)
---------------------------------
New step right after the relevance step, in both modes:
STEP_KEYS = ("keywords", "search", "extract", "dates", "relevance", "fullreport", "summary", "quality"),
SAMPLED_STEP_KEYS = ("keywords", "search", "extract", "dates", "relevance", "fullreport", "quality", "summary",
"quality"); step name 完整報告 in both. It handles the same ids as the other steps (new reports, or all pending),
costs US$0, count = reports handled, failed = how many ended failed. Its detail lists the counts per access with the
Chinese labels (免費下載 N、需提供個人資料 N、需付費 N、取得失敗 N、未確認 N) and its params hold the same counts under
the access values (free, form_required, paid, failed, unknown); its activity row has the reason code
activity.pipeline_step.fullreport. Failed downloads do not make the step an error (the following steps still run).
[R] One run handles at most max_reports_per_run reports (also with all pending, as the weekly schedule runs it); when
that left some out, the detail says so (還有 N 篇等下次) and params has "waiting": N.
Skipped with "沒有新報告" like the others. Existing tests that list the steps or count the step rows change
accordingly.

6. Summary step (src/mir/summarize.py)
--------------------------------------
A report with non-empty report_text is summarized from it: basis BASIS_REPORT_PDF, content =
report_text[:max_report_chars] (max_input_chars does not apply to it). The input label given to the AI is
完整報告 PDF 全文, or 完整報告 PDF 全文前 <N> 字（全文共 <M> 字） when cut. The number check compares against the
title plus exactly the text that was sent (as today). reports.report_text_used_chars = length sent.

Before the first AI call for such a report: estimate_input_cost_usd(chars, settings) -> float
(chars / chars_per_token tokens at the Sonnet input price in llm.PRICES, which is per million tokens), with
chars = the number of characters that would be sent (after the cut). Above max_cost_usd_per_report: the PDF is not
sent; the report is summarized from the web page as before (basis full_text or snippet_only), report_text_used_chars
stays NULL, and reports.report_error = 預估費用 US$<x> 超過單份上限 US$<y>，沒有讀全文; an activity row of that run
records it (its reason or error contains 沒有讀全文) (FP-21). The saved PDF and the access free stay.

[R] Before each further AI call for a report read from its PDF (rewrite after a failed check, rewrite of reader
reasons): what the report has cost so far + the estimate of one more read > max_cost_usd_per_report -> no call; the
answer so far is kept, summary_check needs_review, summary_check_note ends with 超過單份費用上限，沒有重寫 (and
reader_reason_flag says it for reasons); one activity row of step summarize_result with that text as its error. The
quality check keeps the note while the problem is still there.

Monthly cap (MonthlyBudgetExceeded): unchanged behaviour: the run stops, the report stays without a summary and is
picked up later; nothing is labelled 全文 (FP-22).

[R2] A report summarized from the web page before its PDF arrived, or from a PDF that was replaced by one with another
text, keeps that summary until it is written again. summarize_reports without ids (the weekly run, python -m
mir.summarize) does that after all reports without a summary, at most max_full_text_upgrades_per_run per run and
inside the cost caps (reaching the cap of the run there is no error): select_for_full_text = summarized, relevance in
relevance_levels, no duplicate, saved PDF with text, not written from that PDF, no cost-cap note, full_text_tries <
max_full_text_tries; [R3] in the order of curation.in_order_of_use (adopted and not sent yet, adopted, the rest), in
each the least often tried first, then the newest. report_curation is never touched.
write_summary_from_pdf(report_id, *, config, settings, engine, client, run_id, echo, per_report_cap=True,
accept_needs_review=False) -> SummaryRow does one report and replaces only on success: everything of the old summary
(English version and flags included) is replaced in one transaction, or nothing. It raises MonthlyBudgetExceeded,
ReportTooCostly, SummaryNotReplaced (the new one failed its checks and the old one had passed them), another
OutputError, or LLMError. In a run a failure is one error row (保留原本的摘要) and adds 1 to full_text_tries ([R3] not
for llm.LLMUnavailable, that is no connection, HTTP 401, 403, 408, 409, 429, 5xx, an account without credit, nor for
the monthly cap);
ReportTooCostly stores the note in report_error instead. SummarizeSummary: upgraded (ids), full_text_waiting; the
pipeline step shows both (params upgraded, waiting). Until then the summary shows 僅網頁介紹, or no label when it was
written from an earlier PDF.
6a. [R3] Is the downloaded PDF the report? (src/mir/identity.py)
Before summarize_reports uses the text of a PDF with pdf_source "download" whose pdf_checked_sha256 is not its
pdf_sha256: ONE call_haiku (step report_identity, effort low, structured output, prompts report_identity_v1.md and
report_identity_v1_input.md) with title, publisher, the first 1,000 characters of the page (else the snippet), file
name, link text, title and pages of the PDF, and its first 3,000 characters; all of it neutralized and named as data.
Answer {"verdict": "same" | "different" | "unsure", "reason"}. It comes before the cost cap of one report.
Without ids every summary step first asks about ALL unchecked downloaded PDFs (any relevance, also with a cost-cap note
or used-up tries; the reports without a summary first, then the least often tried), at most max_identity_checks_per_run
and inside the cap of the run; three outages in a row end it. This is separate from the rewrites: an unchecked PDF is
never read, and takes none of their places. With ids (and beyond that number) a report is asked about when its turn
for a summary comes.
- same: pdf_checked_sha256 = pdf_sha256 (asked once per file; kept when a redo finds the same text in other bytes), and
  full_text_tries NULL.
- different, unsure: fullreport.reject_pdf (under the write lock; nothing happens when the report has another PDF by now
  or an uploaded one): every pdf_* column, report_text and full_text_tries NULL, the file removed;
  access form_required when the stored form_fields have a signal and a cta, else failed; report_error
  PDF 與報告不符：<url>（<reason>）, final until redo. A report without a summary is summarized from its page in the same
  run; a summary that is there stays, except one written from an earlier PDF (a redo replaced it): that one has no source
  any more and is cleared (step summarize_reset), so it is written from the page in the same run.
  The file is remembered in pdf_refused. While the report has another candidate and fewer than 5 files were refused,
  the next full-report run searches once more (not counted in report_retries): a refused address is not requested, a
  refused content not saved, both are listed in report_error. redo forgets them.
- no usable answer (LLMError, not JSON, unknown verdict): nothing is decided and nothing is read from the PDF; not asked
  again in this run. It adds 1 to full_text_tries unless it was an outage (llm.LLMUnavailable). A report without a summary is summarized from its page meanwhile (先用網頁內容摘要 in the row).
- MonthlyBudgetExceeded: the run stops, as for every other call.
One activity row of step report_identity_result per answer (status error unless same). Its cost counts in
SummarizeSummary.cost_usd (check_cost_usd, checks: answer -> number) and so in the cap of the run and of the pipeline;
the pipeline step has the params pdf_same, pdf_other, pdf_no_answer. MIR_FAKE_AI answers same.
Not asked: pdf_source "upload"; a report whose own address is the PDF (the download marks it as checked).
write_summary_from_pdf does not ask; it raises PdfNotChecked for a downloaded PDF that was not found to be the report.

reset_summary (--redo) keeps the PDF columns and report_text, and clears report_text_used_chars, summary_pdf_sha256,
full_text_tries and key_numbers.

summarize_en (English version) uses the same source text as the Chinese summary of that report: the PDF text when
summary_basis is report_pdf (its first report_text_used_chars characters when that is set), the web text otherwise
(even if a PDF has arrived since).

7. "Summary source" label (API, export, newsletter)
---------------------------------------------------
summary_source for a report (helper in the backend, one place):
- "report_pdf"  the saved summary has summary_basis == "report_pdf" and was written from the PDF that is saved now [R2]
                (summary_pdf_sha256 is NULL or equals pdf_sha256)                             -> shown as 全文
- "web_intro"   EFFECTIVE type is full_report, it has a summary, and the basis is not report_pdf -> 僅網頁介紹
- null          everything else (News, Short Article, no summary yet): shown exactly as before part B. Also every
                report with source_type "upload" [R]: its summary comes from the uploaded file, never from a web page;
                and a summary from an earlier PDF [R2] (export: 前一版 PDF 全文; its numbers are shown as left out, not
                as missing from the source; the quality check and the English version leave it alone).

API (GET /api/reports, GET /api/curation/reports items, GET /api/reports/{id}):
- list items and detail: "has_pdf": bool (pdf_sha256 is set and is 64 lowercase hex characters; anything else counts
  as no PDF, FP-29), "summary_source": "report_pdf"|"web_intro"|null.
- detail only: "pdf_pages", "pdf_bytes", "pdf_source", "pdf_url", "access_evidence", "report_error",
  "report_text_cut": bool (the summary was written from a cut text: report_text_used_chars < len(report_text)),
  "report_text_used_chars".
- report_text is NEVER in any response (like extracted_text); pdf_sha256 (the file name on the server) is not
  returned either.
- number evidence of a report_pdf summary is looked up in the part of report_text the summary was written from [R]:
  its first report_text_used_chars characters, or max_report_chars when that is NULL (of any other summary in the web
  text, as before); the per-report cap on quoted source text (30 % and at most 2,000 characters) applies to it the
  same way, the 30 % being of that part.
- [R] access_evidence is null while the client's manual access differs from the automatic one.

Export zip: no PDF and no report_text. metadata.csv 摘要依據 column: for an effective Full Report 全文 (report_pdf)
or 僅網頁介紹; other types unchanged (全文 / 僅搜尋摘要). Each report's .md has the same word (僅網頁介紹 appears
only in the .md of such a Full Report), and for a report with a saved PDF a line containing "PDF" saying the PDF is
kept in the system (no file, no file name, no link to it).
Newsletter: a Full Report with web_intro carries the label 僅網頁介紹 on its 標示 line next to the existing labels
(where 僅依搜尋摘要 goes); the type is the effective one; no PDF is attached or linked.

8. PDF route (src/mir/api/routes_reports.py or a new routes file; registered with app.add_api_route)
----------------------------------------------------------------------------------------------------
GET /api/reports/{report_id}/pdf and GET /api/reports/{report_id}/pdf?download=1
- Depends(require_session): 401 without a login (checked before anything else). report_id is BoundedId: 422 above
  the SQLite limit or when it is not a whole number.
- 404 {"code": "report.not_found"} when there is no such report (0 and negative numbers included, as on the detail
  route); 404 {"code": "report.pdf_not_found"} when the report
  has no saved PDF, when pdf_sha256 is not 64 hex characters, or when the file is not on disk, is larger than the
  download limit or does not start with %PDF- [R] (these also write an activity row with status error whose reason
  contains report_id=<id>: it must not pass silently).
- 200: body = the file, sent in pieces and never read into memory as a whole [R]; headers Content-Length,
  Content-Type: application/pdf, X-Content-Type-Options: nosniff, Cache-Control: no-store,
  Content-Disposition: inline; filename="report-<id>.pdf"; filename*=UTF-8''<percent-encoded title>.pdf
  (attachment instead of inline with download=1; any other value of download is 422).
  The title in filename* has path separators (/ and backslash), control characters and double quotes removed; empty
  title -> report-<id>. The header value is ASCII only; decoding the percent-encoded part gives the cleaned title.
- GET only (POST, PUT, PATCH, DELETE are 405); a trailing slash is 404 like every /api/ route; the route appears in
  the route list test as a read route.
- The path is built only from pdf_path(pdf_sha256); nothing from the request reaches the file system.

9. Front end
------------
Types: ReportListItem gets has_pdf: boolean and summary_source: "report_pdf" | "web_intro" | null;
ReportDetail gets pdf_pages, pdf_bytes, pdf_source, pdf_url, access_evidence, report_error, report_text_cut,
report_text_used_chars. (New fields may be optional in the type so old samples still compile.)

web/src/lib/api.ts: reportPdfUrl(id: number, download?: boolean): string ->
/api/reports/<id>/pdf or /api/reports/<id>/pdf?download=1.

Card (CurateCard): data-testid="summary-source-chip", only when summary_source is not null:
report_pdf -> text 全文 / Full text, CHIP (bg-chip); web_intro -> 僅網頁介紹 / Web intro only,
CHIP_WARN (bg-warn-base/16 text-warn).

Detail page (ReportDetailPage):
- data-testid="detail-summary-source": the same label, only when summary_source is not null; when report_text_cut it
  reads 全文前 300,000 字 / First 300,000 characters of the full text (the number is report_text_used_chars,
  formatted with thousands separators).
- data-testid="report-pdf" block, only when has_pdf: heading 完整報告 PDF / Full report PDF, the page count
  (<n> 頁 / <n> pages), link data-testid="pdf-open" (text 新分頁開啟 / Open in new tab, href = reportPdfUrl(id),
  target="_blank", rel contains noopener) and link data-testid="pdf-download" (text 下載 / Download,
  href = reportPdfUrl(id, true), has a download attribute). Both are neutral buttons/links from lib/ui.ts; no new
  colours.
- data-testid="access-evidence": the access_evidence text, for an effective Full Report that has one.
- data-testid="report-error": ALERT_WARN with 取得失敗：<report_error> / Could not get the full report: <report_error>
  when report_error is set; the original link stays visible on the page. No 全文 label in that case unless
  summary_source says so. [R] With has_pdf it is the reason alone, without 取得失敗： / Could not get the full report:
  (the PDF is there; the reason says why it was not read).
Activity page: the new pipeline step has a label (activity.pipeline_step.fullreport: 完整報告 / Full reports) and the
step fullreport / fullreport_run rows show like other steps (zh and en keys both exist; the i18n key parity test
must pass).

10. Deploy
----------
deploy/.env.server.example gains MIR_PDF_DIR: a "~/..." folder outside the program folder (not inside ~/mir/). The
deploy bundle never contains a PDF: the bundle check refuses any file whose name ends in .pdf (any letter case),
data/pdfs included. .gitignore keeps data/pdfs/ (the default folder) out of git. python -m mir.api migrate adds the
columns and names them in its output (reports.report_links, ...).

11. Coverage of scenario ids
----------------------------
A test covers FP-07 when its pytest name contains fp07 (def test_fp07_...) or its Vitest/Playwright title starts
with FP-07. tests/test_full_report_coverage.py and web/src/test/fullReportScenarios.test.ts are extended: the feature
file lists FR-01..FR-19 and FP-01..FP-30, every id has at least one test, and the browser scenarios FP-23 (open /
download buttons) and FP-17 (全文 label) have a Playwright spec.
"""

from __future__ import annotations

import dataclasses
import re
import sqlite3
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from mir import db
from mir.settings import SUMMARIZE_SETTINGS_PATH, SettingsError, load_summarize_settings
from tests.full_report_b_support import FULLREPORT_TOML, fr_settings
from tests.test_curate_api import make_old_db, run_migrate, sqlite_url

ROOT = Path(__file__).resolve().parents[1]
NEW_REPORT_COLUMNS = {"report_links", "form_fields", "access_evidence", "report_error", "pdf_url", "pdf_sha256",
                      "pdf_bytes", "pdf_pages", "pdf_source", "pdf_fetched_at", "report_text",
                      "report_text_used_chars", "report_retries", "summary_pdf_sha256", "full_text_tries", "pdf_title",
                      "pdf_link_text", "pdf_checked_sha256", "pdf_refused"}
GOOD_SHA = "0123456789abcdef" * 4


# ======================================================================
# config/fullreport.toml
# ======================================================================

def write(tmp_path: Path, text: str, name: str = "fullreport.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_fullreport_settings_load_from_a_file(tmp_path):
    from mir.settings import FullReportSettings, load_fullreport_settings

    s = load_fullreport_settings(write(tmp_path, FULLREPORT_TOML))
    assert isinstance(s, FullReportSettings)
    assert s.max_connections_per_report == 3 and s.min_pdf_text_chars == 200
    assert list(s.relevance_levels) == ["高", "中"]
    assert list(s.link_words) == ["download", "get your copy", "white paper", "whitepaper", "e-book", "ebook",
                                  "下載", "白皮書"]
    assert {name: list(markers) for name, markers in dict(s.form_signals).items()} == {
        "Marketo": ["mktoform", "munchkin"], "HubSpot": ["hsforms", "hbspt.forms"], "Pardot": ["pardot"],
        "Eloqua": ["elqform", "eloqua"]}


def test_fullreport_settings_are_frozen_and_can_be_replaced(tmp_path):
    s = fr_settings(tmp_path)
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.max_connections_per_report = 9
    assert dataclasses.replace(s, max_connections_per_report=1).max_connections_per_report == 1
    assert s.max_connections_per_report == 3


def test_fp04_the_project_file_allows_three_connections_and_one_click():
    from mir.settings import FULLREPORT_SETTINGS_PATH, load_fullreport_settings

    assert Path(FULLREPORT_SETTINGS_PATH) == ROOT / "config" / "fullreport.toml"
    s = load_fullreport_settings()
    assert s.max_connections_per_report == 3
    assert list(s.relevance_levels) == ["高", "中"] and s.min_pdf_text_chars == 200
    words = [w for w in s.link_words]
    assert {"download", "get your copy", "white paper", "whitepaper", "e-book", "ebook", "下載", "白皮書"} <= set(words)
    assert all(w == w.lower() and w.strip() == w and w for w in words)
    signals = {name: [m.lower() for m in markers] for name, markers in dict(s.form_signals).items()}
    assert set(signals["Marketo"]) >= {"mktoform", "munchkin"}
    assert set(signals["HubSpot"]) >= {"hsforms", "hbspt.forms"}
    assert "pardot" in signals["Pardot"] and set(signals["Eloqua"]) >= {"elqform", "eloqua"}


def test_fullreport_settings_missing_file(tmp_path):
    from mir.settings import load_fullreport_settings

    with pytest.raises(SettingsError):
        load_fullreport_settings(tmp_path / "nothing-here.toml")


@pytest.mark.parametrize("old, new", [
    ("max_connections_per_report = 3", 'max_connections_per_report = "three"'),
    ("max_connections_per_report = 3", "max_connections_per_report = 0"),
    ("max_connections_per_report = 3", "max_connections_per_report = -1"),
    ("max_connections_per_report = 3", "max_connections_per_report = 2.5"),
    ("max_connections_per_report = 3\n", ""),
    ('link_words = ["download", "get your copy", "white paper", "whitepaper", "e-book", "ebook", "下載", "白皮書"]',
     'link_words = "download"'),
    ('link_words = ["download", "get your copy", "white paper", "whitepaper", "e-book", "ebook", "下載", "白皮書"]',
     "link_words = []"),
    ('link_words = ["download", "get your copy", "white paper", "whitepaper", "e-book", "ebook", "下載", "白皮書"]',
     'link_words = ["download", 5]'),
    ('relevance_levels = ["高", "中"]', 'relevance_levels = ["超高"]'),
    ('relevance_levels = ["高", "中"]', "relevance_levels = []"),
    ("min_pdf_text_chars = 200", "min_pdf_text_chars = -1"),
    ("min_pdf_text_chars = 200", 'min_pdf_text_chars = "many"'),
    ("min_pdf_text_chars = 200\n", ""),
    ('Marketo = ["mktoform", "munchkin"]', 'Marketo = "mktoform"'),
    ('Marketo = ["mktoform", "munchkin"]', "Marketo = [1, 2]"),
])
def test_fullreport_settings_refuse_wrong_values(tmp_path, old, new):
    from mir.settings import load_fullreport_settings

    assert old in FULLREPORT_TOML
    with pytest.raises(SettingsError):
        load_fullreport_settings(write(tmp_path, FULLREPORT_TOML.replace(old, new)))


def test_fullreport_settings_refuse_a_file_that_is_not_toml(tmp_path):
    from mir.settings import load_fullreport_settings

    with pytest.raises(SettingsError):
        load_fullreport_settings(write(tmp_path, "max_connections_per_report = = 3\n"))


# ======================================================================
# config/summarize.toml [full_report]
# ======================================================================

def summarize_toml_without_table() -> str:
    text = SUMMARIZE_SETTINGS_PATH.read_text(encoding="utf-8")
    return re.sub(r"(?ms)^\[full_report\][^\n]*\n.*?(?=^\[|\Z)", "", text)


def test_fp20_fp21_project_summarize_config_has_the_full_report_limits():
    s = load_summarize_settings()
    assert "[full_report]" in SUMMARIZE_SETTINGS_PATH.read_text(encoding="utf-8")
    assert (s.max_report_chars, s.max_cost_usd_per_report, s.chars_per_token) == (300000, 0.5, 2.5)


def test_summarize_settings_built_without_the_new_fields_get_the_defaults():
    from tests.test_summarize import SETTINGS

    assert (SETTINGS.max_report_chars, SETTINGS.max_cost_usd_per_report, SETTINGS.chars_per_token) == (300000, 0.5, 2.5)


def test_a_summarize_file_without_the_table_loads_with_the_defaults(tmp_path):
    text = summarize_toml_without_table()
    assert "[full_report]" not in text
    s = load_summarize_settings(write(tmp_path, text, "summarize.toml"))
    assert (s.max_report_chars, s.max_cost_usd_per_report, s.chars_per_token) == (300000, 0.5, 2.5)


def test_the_full_report_table_changes_the_limits(tmp_path):
    text = (summarize_toml_without_table().rstrip("\n")
            + "\n\n[full_report]\nmax_report_chars = 1200\nmax_cost_usd_per_report = 0.25\nchars_per_token = 4\n")
    s = load_summarize_settings(write(tmp_path, text, "summarize.toml"))
    assert (s.max_report_chars, s.max_cost_usd_per_report, s.chars_per_token) == (1200, 0.25, 4)


@pytest.mark.parametrize("line", [
    "max_report_chars = 0", "max_report_chars = -5", 'max_report_chars = "all"', "max_report_chars = 1.5",
    "max_cost_usd_per_report = 0", "max_cost_usd_per_report = -1", 'max_cost_usd_per_report = "cheap"',
    "chars_per_token = 0", "chars_per_token = -2.5", 'chars_per_token = "x"',
])
def test_the_full_report_table_refuses_wrong_values(tmp_path, line):
    text = summarize_toml_without_table().rstrip("\n") + f"\n\n[full_report]\n{line}\n"
    with pytest.raises(SettingsError):
        load_summarize_settings(write(tmp_path, text, "summarize.toml"))


# ======================================================================
# database: columns, basis value, older databases
# ======================================================================

def test_the_report_table_has_the_new_nullable_columns():
    columns = {c.name: c for c in db.Report.__table__.columns}
    assert NEW_REPORT_COLUMNS <= set(columns)
    assert all(columns[name].nullable for name in NEW_REPORT_COLUMNS)
    assert columns["pdf_sha256"].type.length == 64
    assert db.BASIS_REPORT_PDF == "report_pdf"
    assert columns["summary_basis"].type.length >= len(db.BASIS_REPORT_PDF)


def test_a_new_report_has_none_of_the_new_values(tmp_path):
    engine = db.init_db(db.get_engine(sqlite_url(tmp_path / "new.db")))
    with Session(engine) as session, session.begin():
        session.add(db.Report(id=1, url="https://example.com/a"))
    with Session(engine) as session:
        r = session.get(db.Report, 1)
        assert all(getattr(r, name) is None for name in NEW_REPORT_COLUMNS)


def test_report_text_is_stored_whole(tmp_path):
    engine = db.init_db(db.get_engine(sqlite_url(tmp_path / "long.db")))
    long_text = "全文" * 400_000
    with Session(engine) as session, session.begin():
        session.add(db.Report(id=1, url="https://example.com/a", report_text=long_text, pdf_sha256=GOOD_SHA))
    with Session(engine) as session:
        assert session.get(db.Report, 1).report_text == long_text


def make_pre_b_db(path: Path) -> None:
    """A database with one report whose reports table is as it was before part B (none of the new columns)."""
    make_old_db(path)
    con = sqlite3.connect(path)
    try:
        for (index,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'reports' "
                                    "AND sql IS NOT NULL").fetchall():
            if {row[2] for row in con.execute(f"PRAGMA index_info('{index}')")} & NEW_REPORT_COLUMNS:
                con.execute(f'DROP INDEX "{index}"')
        for name in sorted(NEW_REPORT_COLUMNS & {row[1] for row in con.execute("PRAGMA table_info(reports)")}):
            con.execute(f"ALTER TABLE reports DROP COLUMN {name}")
        con.commit()
        assert not NEW_REPORT_COLUMNS & {row[1] for row in con.execute("PRAGMA table_info(reports)")}
    finally:
        con.close()


def test_fp28_init_db_adds_the_columns_to_an_older_database_and_keeps_the_old_report(tmp_path):
    path = tmp_path / "old.db"
    make_pre_b_db(path)
    engine = db.init_db(create_engine(sqlite_url(path)))
    assert NEW_REPORT_COLUMNS <= {c["name"] for c in inspect(engine).get_columns("reports")}
    with Session(engine) as session:
        old = session.get(db.Report, 1)
        assert old.title == "Old report" and old.report_links is None and old.report_access is None
    engine.dispose()


def test_fp28_migrate_adds_the_columns_to_an_older_database(tmp_path):
    path = tmp_path / "old.db"
    make_pre_b_db(path)
    code, out = run_migrate(path)
    assert code == 0, out
    con = sqlite3.connect(path)
    try:
        columns = {row[1] for row in con.execute("PRAGMA table_info(reports)")}
        titles = [row[0] for row in con.execute("SELECT title FROM reports")]
    finally:
        con.close()
    assert NEW_REPORT_COLUMNS <= columns and titles == ["Old report"]
    assert "reports.report_links" in out and "reports.pdf_sha256" in out      # the upgrade says what it added
    assert "reports.report_retries" in out and "reports.summary_pdf_sha256" in out
    assert "reports.pdf_checked_sha256" in out
    code, out = run_migrate(path)
    assert code == 0 and "不需要升級" in out


# ======================================================================
# FP-29: where the PDFs are kept
# ======================================================================

def test_fp29_the_pdf_folder_comes_from_the_environment_at_call_time(tmp_path, monkeypatch):
    from mir import fullreport

    first, second = tmp_path / "one", tmp_path / "two"
    monkeypatch.setenv("MIR_PDF_DIR", str(first))
    assert fullreport.pdf_dir() == first
    monkeypatch.setenv("MIR_PDF_DIR", str(second))
    assert fullreport.pdf_dir() == second
    assert not first.exists() and not second.exists()              # asking for the folder creates nothing


def test_fp29_the_default_folder_is_data_pdfs_in_the_project(monkeypatch):
    from mir import fullreport

    monkeypatch.delenv("MIR_PDF_DIR", raising=False)
    assert fullreport.pdf_dir() == db.PROJECT_ROOT / "data" / "pdfs"


def test_fp29_a_tilde_in_the_folder_is_the_home_folder(tmp_path, monkeypatch):
    from mir import fullreport

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("MIR_PDF_DIR", "~/mir-pdfs")
    assert fullreport.pdf_dir().resolve() == (tmp_path / "mir-pdfs").resolve()
    assert "~" not in str(fullreport.pdf_dir()) and not (tmp_path / "mir-pdfs").exists()


def test_fp29_the_file_of_a_pdf_is_its_sha256_in_that_folder(tmp_path, monkeypatch):
    from mir import fullreport

    monkeypatch.setenv("MIR_PDF_DIR", str(tmp_path / "pdfs"))
    path = fullreport.pdf_path(GOOD_SHA)
    assert path == tmp_path / "pdfs" / f"{GOOD_SHA}.pdf"
    assert not path.parent.exists()


@pytest.mark.parametrize("bad", [
    "", "x", "../../x", "..\\..\\x", GOOD_SHA[:63], GOOD_SHA + "0", GOOD_SHA.upper(), GOOD_SHA[:63] + "g",
    GOOD_SHA + "\n", "\n" + GOOD_SHA, " " + GOOD_SHA[:63], GOOD_SHA[:60] + "/../", GOOD_SHA + ".pdf",
    GOOD_SHA[:32] + "/" + GOOD_SHA[:31], "C:\\Windows\\win.ini", "/etc/passwd", GOOD_SHA[:63] + "\x00",
    "０" * 64,
], ids=repr)
def test_fp29_a_name_that_is_not_64_hex_characters_never_becomes_a_path(tmp_path, monkeypatch, bad):
    from mir import fullreport

    monkeypatch.setenv("MIR_PDF_DIR", str(tmp_path / "pdfs"))
    with pytest.raises(ValueError):
        fullreport.pdf_path(bad)


@pytest.mark.parametrize("bad", [None, 5, b"0" * 64, ["0" * 64]], ids=repr)
def test_fp29_a_name_that_is_not_text_is_refused_too(tmp_path, monkeypatch, bad):
    from mir import fullreport

    monkeypatch.setenv("MIR_PDF_DIR", str(tmp_path / "pdfs"))
    with pytest.raises((ValueError, TypeError)):
        fullreport.pdf_path(bad)


# ======================================================================
# command line
# ======================================================================

def test_fullreport_is_a_registered_command():
    from mir.__main__ import COMMANDS

    assert COMMANDS["fullreport"] == "mir.fullreport"


@pytest.mark.parametrize("argv, expected", [
    ([], {"ids": None, "limit": None, "redo": False}),
    (["--ids", "1,2"], {"ids": [1, 2], "limit": None, "redo": False}),
    (["--ids", "7", "--limit", "5", "--redo"], {"ids": [7], "limit": 5, "redo": True}),
])
def test_fp28_the_command_passes_its_options_to_the_step(monkeypatch, capsys, argv, expected):
    from mir import fullreport

    calls = []

    def fake_run(**kwargs):
        calls.append(kwargs)
        return fullreport.FullReportSummary(run_id="cli-test")
    monkeypatch.setattr(fullreport, "run_fullreport", fake_run)
    code = fullreport.main(argv)
    assert isinstance(code, int) and code == 0
    assert len(calls) == 1
    assert calls[0].get("ids") == expected["ids"] and calls[0].get("limit") == expected["limit"]
    assert bool(calls[0].get("redo")) is expected["redo"]
    capsys.readouterr()


def test_the_summary_of_a_run_starts_empty():
    from mir import fullreport

    s = fullreport.FullReportSummary(run_id="x")
    assert s.run_id == "x" and dict(s.counts) == {} and s.report_ids == [] and s.saved == 0
    s.counts["free"] += 1                                          # a Counter
    assert s.counts["paid"] == 0


# ======================================================================
# deploy
# ======================================================================

def test_fp29_the_server_settings_example_puts_the_pdfs_outside_the_program_folder():
    text = (ROOT / "deploy" / ".env.server.example").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in text.splitlines() if line.strip() and not line.startswith("#"))
    assert "MIR_PDF_DIR" in values
    folder = values["MIR_PDF_DIR"].strip()
    assert folder.startswith("~/") and len(folder) > 2
    assert folder.rstrip("/") != "~/mir" and not folder.startswith("~/mir/")   # an update unpacks over ~/mir
    assert "\r" not in text                                                    # LF line ends, as before


def bundle_with(tmp_path: Path, name: str):
    from tests.test_deploy_bundle import bundle_tools, good_entries, make_tar

    entries = good_entries() | {name: (b"%PDF-1.4\n%%EOF\n", 0o644)}
    return bundle_tools.check_bundle(make_tar(tmp_path / "bundle.tar.gz", entries))


@pytest.mark.parametrize("name", [
    f"data/pdfs/{GOOD_SHA}.pdf", f"pdfs/{GOOD_SHA}.pdf", "data/report.pdf", "src/mir/manual.pdf",
    "web/dist/assets/whitepaper.PDF", "report.Pdf", f"deploy/{GOOD_SHA}.pdf",
])
def test_fp29_the_deploy_bundle_check_refuses_every_pdf(tmp_path, name):
    problems = bundle_with(tmp_path, name).problems
    assert any(p.startswith(name + "：") for p in problems), problems


def test_fp29_no_pdf_is_tracked_where_the_bundle_takes_its_files():
    """The bundle is made from the tracked files (minus tests/ and docs/): none of them may be a PDF."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    names = [n for n in listed.decode("utf-8").split("\0") if n]
    assert names
    assert [n for n in names if n.lower().endswith(".pdf") and not n.startswith(("tests/", "docs/"))] == []


def test_fp29_git_ignores_the_default_pdf_folder():
    """The default folder is data/pdfs in the project: a downloaded report must never be committed."""
    done = subprocess.run(["git", "check-ignore", "-q", f"data/pdfs/{GOOD_SHA}.pdf"], cwd=ROOT)
    assert done.returncode == 0, "data/pdfs/ is not in .gitignore"

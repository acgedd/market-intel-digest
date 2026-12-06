# Market Intelligence Digest

An automated market-intelligence system for the industrial networking and industrial computing market.
On a weekly schedule, AI searches for industry reports, filters them for relevance, and writes summaries.
In a web dashboard, a person chooses the reports to adopt and files them. The system then drafts four
newsletters, one for each audience: sales, R&D, product management and executives.

The system never sends email. It only writes the content; a person reviews it and sends it.

## How it works

```text
keywords ──► search (Tavily, RSS) ──► extract text ──► date check ──► relevance (Claude Haiku)
                                                                            │
newsletters (Claude Sonnet) ◄── adopt and file (dashboard) ◄── quality checks ◄── summary (Claude Sonnet)
```

1. **Collect.** For each enabled topic in the keyword list, search the web (Tavily) and RSS feeds. URLs are
   normalized so that each report is stored once. Excluded domains are skipped.
2. **Extract.** Download web pages and PDFs and turn them into plain text. The system follows `robots.txt`,
   waits between requests to the same site, and never connects to paywalled sites.
3. **Filter.** The program checks the publication date. Claude Haiku rates relevance (high, medium, low or
   unrelated), and its output is validated with Pydantic.
4. **Summarize.** Claude Sonnet writes a summary, the key points, the numbers it cites, and the readers each
   report is for. A program then checks that every cited number really appears in the source text.
5. **Quality checks.** The program finds near-duplicates, reports with too little content, and resold or
   reposted copies. It decides which reports may be used in a newsletter.
6. **Curate.** In the dashboard, a person adopts or rejects each report and can change its library and
   folder. Adopted reports can be exported as a zip (one Markdown file per report plus `metadata.csv`).
7. **Newsletters.** The program chooses the reports for each audience (at most 8 each). Claude writes only
   the highlights, the "why read this" lines and the short summaries. Titles, dates, links and labels come
   from the program. A number the AI writes must be one of that report's checked numbers. If it is not, the
   AI writes it again once; if it still fails, the newsletter is marked for human review.

Purchased reports can also be uploaded (PDF, PowerPoint, Word, Excel). The system keeps only the extracted
text, never the original file, and marks the report as internal only.

## Ground rules

- Summaries and newsletters must not contain numbers that are not in the source. Every report keeps a
  link to its source.
- Paid or restricted content: the system keeps only the link and the summary, never the file.
- Files marked Confidential are refused. Only the program checks this, from the file name and the document
  properties; the content is never read or sent to an AI for this check.
- The system never sends email and never writes to a mailbox.
- No AI models from China.
- API keys live only in `.env` and are never committed or printed. Log lines that look like keys are masked.
- Every failed step is recorded and shown in the dashboard; nothing fails silently.

## Features

- **Live activity:** every pipeline step is logged and streamed to the dashboard (Server-Sent Events).
- **Curate:** report cards with relevance, status labels, readers and warnings; filters by topic, source,
  relevance, reader, date, decision and library; a count row (to review, new this week, adopted).
- **Report detail:** summary, key points, and every cited number next to the source sentence it came from.
  An English summary is written on request.
- **Newsletters:** four audience drafts, a Markdown preview and editing, and a list of the adopted reports
  that were left out, each with the reason.
- **Upload:** purchased reports, with checks for size, format, Confidential marks, zip bombs, encryption and
  page count. Untrusted files are read in a separate process with a time limit and a memory limit.
- **Settings and schedule:** weekly schedule, monthly AI budget cap, per-run limits, topic switches and a
  "run now" button. The budget is checked before every AI call.

## Tech stack

| Part | Choice |
| --- | --- |
| Language | Python 3.12+ (developed on 3.14) |
| AI | Anthropic Python SDK: Claude Haiku for relevance, Claude Sonnet for summaries, filing and newsletters |
| Search | Tavily API, RSS (feedparser) |
| Extraction | httpx, trafilatura, pypdf, python-pptx, python-docx |
| Data | SQLite, SQLAlchemy; AI output validated with Pydantic |
| Settings | TOML files in `config/` (read with the standard library `tomllib`) |
| Backend | FastAPI, Server-Sent Events |
| Frontend | React, TypeScript, Vite, Tailwind CSS |
| Tests | pytest, Vitest, Playwright (Chromium and WebKit) |

## Getting started

Requirements: Python 3.12 or later, Node.js 24 or later. The commands below are for Windows PowerShell.

### Backend

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt   # every package version is pinned
Copy-Item .env.example .env                                     # then fill in the values
$env:PYTHONPATH = "src"
```

Create the login. This prints three lines for `.env`; the password is never shown on screen:

```powershell
.\.venv\Scripts\python.exe -m mir.api hash-password
```

For local development, also set `COOKIE_SECURE=false` in `.env` (it must be `true` behind https).
Work on a copy of the database, never on the real one:

```powershell
$env:MIR_DB_PATH = "$env:TEMP\mir-dev.db"
.\.venv\Scripts\python.exe -m mir.api migrate   # adds missing tables; backs up first; does nothing if up to date
.\.venv\Scripts\python.exe -m mir api           # http://127.0.0.1:8000
```

### Frontend

```powershell
cd web
npm ci          # installs the exact versions in package-lock.json
npm run dev     # http://127.0.0.1:5173; /api is passed to the backend on port 8000
```

Open `http://127.0.0.1:5173/login`.

### Running the pipeline

These commands call paid APIs (Claude, Tavily). Start small.

```powershell
.\.venv\Scripts\python.exe -m mir run --topics MT-08,CP-02   # the whole pipeline for two topics
.\.venv\Scripts\python.exe -m mir quality                    # quality checks only (no AI, no cost)
.\.venv\Scripts\python.exe -m mir review                     # writes a review file of all summaries (no cost)
```

Each step can also run alone (`python -m mir.search`, `mir.extract`, `mir.filter`, `mir.summarize`).
Per-run cost limits are in `config/filter.toml` and `config/summarize.toml`.

## Tests

Run one suite at a time. Running them together makes them interfere and fail for the wrong reason.

```powershell
.\.venv\Scripts\python.exe -m pytest -q   # backend; fake data and fake clients, no network, no cost
cd web
npm test                                  # frontend unit tests (Vitest)
npm run build                             # type check and production build
npx playwright install chromium webkit    # once, before the first end-to-end run
npm run e2e                               # end-to-end (Chromium, WebKit): temporary database, random login
```

Behaviour with clear rules is specified as Gherkin examples in `docs/features/`. Each scenario has an id
(for example `UC-03`), and a test checks that every id has a test whose name starts with it.

## Configuration

| File | What it controls |
| --- | --- |
| `config/search.toml` | excluded domains, technical modifiers, re-search threshold |
| `config/extract.toml` | User-Agent, paywalled sites, delay per domain, timeouts, size limits |
| `config/filter.toml` | input length sent to the AI, cost cap per run, prompt version |
| `config/summarize.toml` | input limit, cost cap, folder mapping, extra competitors, banned phrases |
| `config/quality.toml` | near-duplicate threshold, resale and repost sites, minimum content length |
| `config/newsletter.toml` | prompt files, reports per newsletter, cost cap, word targets and limits |
| `config/schedule.toml` | time zone, default schedule, monthly AI budget, per-run limits |
| `config/upload.toml` | file size, unpacked size, zip entries, time and memory limits |

Values saved on the dashboard's Settings page override `config/schedule.toml`. Secrets and server
settings are in `.env` (see `.env.example`).

## Security

- Login with a scrypt password hash and a server-side session. After repeated failed logins, further
  attempts are locked out for a while.
- Every write request needs a session, a same-origin check (`Origin` or `Referer` must match the host) and
  a custom header against CSRF. `X-Forwarded-For` and `X-Forwarded-Host` are never trusted.
- Strict Content Security Policy (`'self'` only). Fonts are bundled, so pages make no third-party requests.
- The API never returns a report's full text. Quotes from the source are capped in length.
- The frontend never uses `dangerouslySetInnerHTML`, and external links must be `http` or `https`.

## Project layout

```text
src/mir/            pipeline, AI calls (llm.py is the only place that calls the SDK), prompts
src/mir/api/        FastAPI routes, login, security checks
web/                React dashboard (web/src), end-to-end tests (web/e2e)
tests/              pytest
config/             TOML settings
docs/               plans, decisions and acceptance examples (in Traditional Chinese)
scripts/            deployment bundle build and verification
deploy/             server start scripts and .env template
```

Not in Git: `.env`, databases (`*.db`), the keyword workbook and other files in `data/`, generated files in
`output/`, and the client's requirement documents.

## Deployment

Production runs as one FastAPI process that also serves the built frontend. The deployment bundle has no
tests, no docs and no secrets. An update bundle contains code only and never overwrites the server database.

```powershell
.\scripts\make_deploy_bundle.ps1 -CodeOnly -KeywordsPath <keyword workbook>
.\.venv\Scripts\python.exe scripts\verify_deploy_bundle.py --browser   # checks the bundle with fake data
```

Step-by-step server instructions (in Chinese) are in `docs/planning/deploy_agent37.md`.

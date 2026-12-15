/**
 * End-to-end tests (plan 8.2): the built front end (vite preview) + the real backend on a
 * throwaway test database. Never the real mir.db: tests/e2e_seed.py makes a new database in a
 * mir-e2e-* temp folder and a random account that exists only in this process's environment.
 */
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

const WEB = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(WEB, "..");
const PYTHON =
  process.env.MIR_PYTHON ??
  path.join(ROOT, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const API_PORT = 8010;
const WEB_PORT = 5174;

// The config file is read by the main process and again by each worker: seed only once.
if (!process.env.MIR_E2E_SEED) {
  const out = execFileSync(PYTHON, [path.join(ROOT, "tests", "e2e_seed.py"), "create"], {
    cwd: ROOT,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: path.join(ROOT, "src"), PYTHONIOENCODING: "utf-8" },
  });
  process.env.MIR_E2E_SEED = out.trim().split(/\r?\n/).pop() ?? "";
  process.env.MIR_PYTHON = PYTHON;
  process.env.MIR_ROOT = ROOT;
}
const seed = JSON.parse(process.env.MIR_E2E_SEED) as {
  db: string;
  auth_db: string;
  keywords: string;
  pdf_dir: string;
  username: string;
  password_hash: string;
  pepper: string;
};

// Full report part B: the saved PDFs of this run live in the `pdfs` folder the seed made next to the test database.
// Set here for the seed commands the specs run (they inherit this environment) and below for the backend; a
// MIR_PDF_DIR from the shell or .env must never win, or a test could write into the real data/pdfs.
process.env.MIR_PDF_DIR = seed.pdf_dir;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  globalTeardown: "./e2e/teardown.ts",
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    locale: "zh-TW",
    timezoneId: "Asia/Taipei",
    // i18n (docs/planning/i18n_plan.md 3.4): the app starts in English (D1); existing specs match Chinese text, so
    // every spec starts in zh-Hant. e2e/i18n.spec.ts overrides this with an empty storageState.
    storageState: {
      cookies: [],
      origins: [{ origin: `http://127.0.0.1:${WEB_PORT}`, localStorage: [{ name: "mir.lang", value: "zh-Hant" }] }],
    },
    trace: "retain-on-failure",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "webkit", use: { ...devices["Desktop Safari"] } },
  ],
  webServer: [
    {
      command: `"${PYTHON}" -m mir api --port ${API_PORT}`,
      cwd: ROOT,
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
      stderr: "pipe",
      env: {
        PYTHONPATH: path.join(ROOT, "src"),
        PYTHONIOENCODING: "utf-8",
        MIR_DB_PATH: seed.db,
        MIR_AUTH_DB_PATH: seed.auth_db,
        MIR_ADMIN_USERNAME: seed.username,
        MIR_ADMIN_PASSWORD_HASH: seed.password_hash,
        MIR_SESSION_PEPPER: seed.pepper,
        COOKIE_SECURE: "false",
        DOCS_ENABLED: "false",
        // The e2e backend must never reach Claude (s22: 重新產生 has to end in 501). load_dotenv does not
        // replace a variable that is already set, so an empty value also beats a key in .env or the shell.
        ANTHROPIC_API_KEY: "",
        // s20: the upload specs need the whole pipeline without Claude. MIR_FAKE_AI=1 makes llm.py answer with canned
        // results; the backend only accepts it with an empty ANTHROPIC_API_KEY, a database in the temp folder and no
        // MIR_WEB_DIST (never in real mode).
        MIR_FAKE_AI: "1",
        // s23: the same for Tavily. MIR_SCHEDULER is false on purpose (a value from the shell or .env must not win):
        // the e2e server has no scheduler, so 立即執行一次 can never start a collection. MIR_KEYWORDS gives the
        // settings page its three made-up topics.
        TAVILY_API_KEY: "",
        MIR_SCHEDULER: "false",
        MIR_KEYWORDS: seed.keywords,
        MIR_PDF_DIR: seed.pdf_dir,
      },
    },
    {
      command: "npm run build && npx vite preview",
      cwd: WEB,
      url: `http://127.0.0.1:${WEB_PORT}/login`,
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: "ignore",
      env: { MIR_API_TARGET: `http://127.0.0.1:${API_PORT}`, MIR_PREVIEW_PORT: String(WEB_PORT) },
    },
  ],
});

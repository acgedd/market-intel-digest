import { execFileSync } from "node:child_process";
import path from "node:path";
import type { Page } from "@playwright/test";

interface Seed {
  dir: string;
  db: string;
  /** Full report part B: the folder of saved PDFs of this run (the backend's MIR_PDF_DIR). */
  pdf_dir: string;
  username: string;
  password: string;
}

/** Made by playwright.config.ts (tests/e2e_seed.py create). The password is random and lives only here. */
export const seed = JSON.parse(process.env.MIR_E2E_SEED ?? "{}") as Seed;

export async function login(page: Page, password = seed.password): Promise<void> {
  await page.getByLabel("帳號").fill(seed.username);
  await page.getByLabel("密碼").fill(password);
  await page.getByRole("button", { name: "登入" }).click();
}

/**
 * WebKit only: a request of our own origin that is cut off because the page navigates (or a filter change replaces
 * it) is reported as "<Fetch API | EventSource> cannot load http://127.0.0.1:5174/api/... due to access control
 * checks." The request was aborted on purpose, nothing is wrong with the page; it made curate-filters fail now and
 * then. Only that exact message for our own /api/ is ignored, and only in WebKit.
 */
const WEBKIT_ABORTED = /^(?:\w+: )?(?:Fetch API|EventSource|XMLHttpRequest) cannot load (https?:\s?\/?\/\S+) due to access control checks\.$/;

function isWebkitAbortedRequest(page: Page, message: string): boolean {
  if (page.context().browser()?.browserType().name() !== "webkit") return false;
  const m = WEBKIT_ABORTED.exec(message);
  if (!m) return false;
  try {
    // the report printed it as "http: /127.0.0.1:5174/..."; accept that spelling too
    const url = new URL(m[1].replace(/^(https?):\s*\/(?!\/)/, "$1://"));
    return url.origin === new URL(page.url()).origin && url.pathname.startsWith("/api/");
  } catch {
    return false;
  }
}

/** Uncaught errors in the page (a failed request is not one: those are shown on screen). */
export function collectPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (err) => {
    const message = String(err);
    if (!isWebkitAbortedRequest(page, message)) errors.push(message);
  });
  return errors;
}

/** Write one activity row into the TEST database (the seed script refuses any other file). */
export function addActivity(options: { error?: string; reason?: string }): number {
  const root = process.env.MIR_ROOT ?? path.resolve(process.cwd(), "..");
  const args = [path.join(root, "tests", "e2e_seed.py"), "add-activity", "--db", seed.db];
  if (options.error) args.push("--error", options.error);
  if (options.reason) args.push("--reason", options.reason);
  const out = execFileSync(process.env.MIR_PYTHON ?? "python", args, {
    cwd: root,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: path.join(root, "src"), PYTHONIOENCODING: "utf-8" },
  });
  return Number(out.trim());
}

export interface ZipListing {
  entries: string[];
  top_level: string[];
  reports: { path: string; library: string; category: string; id: number; title: string }[];
  metadata_rows: Record<string, string>[];
  zip_error: string | null;
}

/** The structure of a downloaded export zip, read by tests/e2e_zip_list.py (Python standard library only). */
export function listZip(zipPath: string): ZipListing {
  const root = process.env.MIR_ROOT ?? path.resolve(process.cwd(), "..");
  const out = execFileSync(process.env.MIR_PYTHON ?? "python", [path.join(root, "tests", "e2e_zip_list.py"), zipPath], {
    cwd: root,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: path.join(root, "src"), PYTHONIOENCODING: "utf-8" },
  });
  return JSON.parse(out) as ZipListing;
}

import { execFileSync } from "node:child_process";
import path from "node:path";
import type { Page } from "@playwright/test";

interface Seed {
  dir: string;
  db: string;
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

/** Uncaught errors in the page (a failed request is not one: those are shown on screen). */
export function collectPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(String(err)));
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

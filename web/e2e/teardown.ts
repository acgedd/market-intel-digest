import { execFileSync } from "node:child_process";
import path from "node:path";

/** Remove the temp test folder. On Windows the backend may still hold the SQLite files; the seed
 * script then deletes leftovers older than a day on the next run. */
export default function teardown(): void {
  const raw = process.env.MIR_E2E_SEED;
  const root = process.env.MIR_ROOT;
  if (!raw || !root) return;
  const { dir } = JSON.parse(raw) as { dir: string };
  try {
    execFileSync(
      process.env.MIR_PYTHON ?? "python",
      [path.join(root, "tests", "e2e_seed.py"), "cleanup", "--dir", dir],
      { cwd: root, stdio: "ignore" },
    );
  } catch (err) {
    console.error("[e2e] could not remove the test folder", dir, err);
  }
}

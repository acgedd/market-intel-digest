import { expect, test } from "@playwright/test";
import { addActivity, collectPageErrors, login } from "./helpers";

test("live activity: a new error row written to the database appears in red within seconds", async ({
  page,
  browserName,
}) => {
  test.skip(browserName !== "chromium", "live stream check runs once (Chromium)");
  const errors = collectPageErrors(page);
  await page.goto("/activity");
  await login(page);
  await expect(page).toHaveURL(/\/activity$/);
  await expect(page.getByTestId("stream-status")).toHaveText("已連線", { timeout: 15_000 });
  // The seed wrote one error row (HTTP 404).
  await expect(page.locator("[data-testid=activity-row][data-status=error]")).toHaveCount(1);

  const id = addActivity({ error: "E2E 即時錯誤：連線逾時" });
  const row = page.getByTestId("activity-row").filter({ hasText: `#${id}` });
  await expect(row).toBeVisible({ timeout: 5_000 });
  await expect(row).toHaveAttribute("data-status", "error");
  await expect(row.getByTestId("activity-error")).toHaveText("E2E 即時錯誤：連線逾時");
  await expect(page.getByTestId("activity-row").first()).toContainText(`#${id}`);
  await expect(page.getByTestId("error-toggle")).toContainText("2 筆錯誤");
  expect(errors).toEqual([]);
});

import { expect, test } from "@playwright/test";

test("redirects root to the dashboard and renders the shell", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
});

test("primary navigation reaches every route", async ({ page }) => {
  const routes = [
    ["Instances", /\/instances$/],
    ["Diagnosis", /\/diagnosis$/],
    ["Repairs", /\/repairs$/],
    ["Equity", /\/equity$/],
    ["Experiments", /\/experiments$/],
    ["Analytics", /\/analytics$/],
    ["Settings", /\/settings$/],
  ] as const;

  await page.goto("/dashboard");
  for (const [label, url] of routes) {
    await page.getByRole("link", { name: label }).click();
    await expect(page).toHaveURL(url);
  }
});

test("unknown routes render the not-found state", async ({ page }) => {
  await page.goto("/does-not-exist");
  await expect(page.getByText("Page not found")).toBeVisible();
});

test("metrics render a dash rather than a zero when nothing is computed", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page.getByText("Students")).toBeVisible();
  // With an empty database every metric must read as not-computed.
  await expect(page.locator("text=—").first()).toBeVisible();
});

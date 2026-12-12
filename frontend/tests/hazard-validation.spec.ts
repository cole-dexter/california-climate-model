import { expect, test, type Page } from "@playwright/test";

const validation = (page: Page) => page.getByRole("button", { name: "Forecast validation", exact: true });
const selected = (page: Page) => page.getByRole("region", { name: "Selected threshold results" });
const coverage = (page: Page) => page.getByRole("region", { name: "Forecast timing and coverage" });

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(/^https?:\/\//, (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== baseURL) return route.abort();
    if (url.pathname.startsWith("/api/v1/live/")) return route.fulfill({ json: { status: "unavailable" } });
    return route.continue();
  });
  await page.goto("/dashboard/?view=hazards&units=metric");
});

test.afterEach(async ({ page }) => {
  expect((await page.pageErrors()).map((error) => error.message)).toEqual([]);
});

test("archived forecasts, station misses, units and event times", async ({ page }) => {
  await page.getByRole("button", { name: "Dry lightning", exact: true }).click();
  const request = page.waitForResponse((r) => r.url().endsWith("/validation/hazards"));
  await validation(page).click();
  const study = await (await request).json();
  expect(study.status).toBe("available");
  const heat = study.indicators.find((i: { key: string }) => i.key === "heat");
  await expect(coverage(page)).toContainText(
    study.matched_hours.toLocaleString("en-US") + " of " + study.possible_hours.toLocaleString("en-US"),
  );
  await expect(coverage(page)).toContainText("5–24 hours");
  const file = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download validation study" }).click();
  expect((await file).suggestedFilename()).toBe("hazard-validation.json");
  await expect(selected(page)).toContainText(heat.misses + " of " + (heat.hits + heat.misses));
  await expect(selected(page).getByRole("row", { name: /Mean absolute error/ })).toContainText(
    heat.mae.toLocaleString("en-US", { maximumFractionDigits: 2 }) + " °C",
  );
  await page.getByRole("button", { name: "Change units" }).click();
  await expect(selected(page)).toContainText("100.4 °F");
  await expect(selected(page).getByRole("row", { name: /Mean absolute error/ })).toContainText(
    (heat.mae * 1.8).toLocaleString("en-US", { maximumFractionDigits: 2 }) + " °F",
  );
  await page.getByRole("button", { name: /Hourly precipitation/ }).click();
  await expect(selected(page)).toContainText("0.5 in/h");
  await expect(selected(page)).toContainText("Prior day");
  await page.getByLabel("Event window").selectOption({ label: "January atmospheric river · 2023" });
  await expect(coverage(page)).toContainText("Jan 8, 2023, 10:00 PM PST");
  await expect(coverage(page)).toContainText("Publication cutoff · Jan 9, 2023, 1:00 AM PST");
  await expect(coverage(page)).toContainText("Jan 9, 2023, 3:00 AM PST");
  await page.getByRole("button", { name: /Overnight minimum/ }).click();
  await expect(selected(page)).toContainText("No complete station-nights");
  await expect(selected(page).getByRole("table")).toHaveCount(0);
  await page.getByText("Sources, scores & limits").click();
  await expect(page.getByText(/Iowa Environmental Mesonet/)).toBeVisible();
  await page.getByRole("button", { name: "Outlook", exact: true }).click();
  await expect(page.getByRole("button", { name: "Dry lightning", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  test("an unavailable study can be retried and all thresholds fit", async ({ page }) => {
    let missing = true;
    await page.route("**/validation/hazards", (route) =>
      missing ? route.fulfill({ json: { status: "unavailable", indicators: [] } }) : route.continue(),
    );
    await validation(page).tap();
    await expect(page.getByText(/Hazard validation is unavailable/)).toBeVisible();
    missing = false;
    await page.getByRole("button", { name: "Retry validation" }).tap();
    const rows = page.getByRole("region", { name: "Threshold comparison" }).getByRole("button");
    await expect(rows).toHaveCount(6);
    for (const row of await rows.all()) {
      await row.tap();
      await expect(row).toHaveAttribute("aria-pressed", "true");
      await expect(selected(page).getByRole("table", { name: "Forecast scores" })).toBeInViewport();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
      await page.getByRole("button", { name: /Back to indicators/ }).tap();
      await expect(row).toBeFocused();
    }
    await expect(page.getByText(/cannot establish whether/)).toBeVisible();
  });
});

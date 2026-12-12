import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

test.beforeEach(async ({ page, baseURL }) => {
  // All study endpoints read the app's archived records.
  await page.route(/^https?:\/\//, (route) =>
    new URL(route.request().url()).origin === baseURL ? route.continue() : route.abort(),
  );
  await page.goto("/dashboard/?view=backtest");
});

test.afterEach(async ({ page }) => {
  expect((await page.pageErrors()).map((error) => error.message)).toEqual([]);
});

test("report timing compares identical samples and retains excluded reports for inspection", async ({
  page,
}) => {
  const response = page.waitForResponse("**/validation/report-timing");
  await button(page, "Report timing").click();
  const { summary, reports, metrics } = await (await response).json();
  const chart = page.getByRole("region", { name: "Predicted to reported area" });
  const detail = page.getByRole("region", { name: "Selected report" });
  const scores = page.getByRole("table", { name: "Area estimates by weather source" });
  await expect(chart.getByRole("button")).toHaveCount(summary.paired_count);
  await expect(scores).toContainText(metrics.paired_station.median_factor_error + "×");
  await button(page, "Latest per fire").click();
  await expect(chart.getByRole("button")).toHaveCount(metrics.latest_station.n);
  await expect(scores).toContainText(metrics.latest_hrrr.median_factor_error + "×");
  await button(page, "All reports").click();
  await expect(chart.getByRole("button")).toHaveCount(summary.report_count);
  const excluded = reports.findIndex((r: { station_acres: number | null }) => r.station_acres == null);
  expect(excluded).toBeGreaterThanOrEqual(0);
  await chart.getByRole("button").nth(excluded).click();
  await expect(detail).toContainText("Unscored");
  await expect(detail.getByRole("link", { name: "Source report" })).toHaveAttribute(
    "href",
    reports[excluded].report_url,
  );
  await button(page, "Matched").click();
  await expect(detail).not.toContainText("Unscored");
});

test("phone separates final acres from the discovery-size proxy", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await button(page, "Final size").click();
  const toggle = page.getByRole("checkbox", { name: "Include discovery size" });
  await expect(page.getByText(/21 reached 100 acres/)).toBeVisible();
  await toggle.check();
  const input = page.getByRole("spinbutton", { name: "Discovery area in acres" });
  await input.fill("100");
  await expect(input).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByText(/training incidents within/)).toHaveCount(0);
  const prediction = page.waitForResponse("**/severity/outlook?*discovery_acres=1.5");
  await input.fill("1.5");
  const body = await (await prediction).json();
  expect(body.size_used).toBe(true);
  await expect(page.getByText("Incident size at fire-out · proxy")).toBeVisible();
  await expect(page.getByText(body.size_note)).toBeVisible();
  await expect(page.getByText(new RegExp(body.test_events + " reached 100 acres"))).toBeVisible();
  await expect(page.getByRole("table", { name: "Size model scores" })).toContainText("Combined");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await toggle.uncheck();
  await expect(page.getByText("Recorded final acres · location and time only")).toBeVisible();
  await expect(page.getByText(body.size_note)).toHaveCount(0);
});

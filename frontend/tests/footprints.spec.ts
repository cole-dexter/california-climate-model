import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(/^https?:\/\//, (route) =>
    new URL(route.request().url()).origin === baseURL ? route.continue() : route.abort(),
  );
  await page.goto("/dashboard/?view=backtest");
});

test("both cell sizes show actual hourly polygons, clipping status and a GeoJSON export", async ({ page }) => {
  await page.getByRole("button", { name: "Resolution", exact: true }).click();
  const figure = page.getByRole("img", { name: /modeled footprints at hour 2/ });
  await expect(figure).toBeVisible();
  await expect(figure.locator("g[fill-rule]")).toHaveCount(2);
  await expect(page.getByText("43.4%")).toBeVisible();
  await page.getByRole("button", { name: "Show hour 3", exact: true }).click();
  await expect(page.getByText(/Spread reached the grid edge/)).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "40 m GeoJSON", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("camp_fire_2018-mapped-40m.geojson");
  await page.getByRole("button", { name: "Analytical", exact: true }).click();
  await expect(page.getByText(/Spread reached the grid edge/)).toHaveCount(0);
  await expect(page.getByText("86.6%")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel("Resolution event").selectOption("1");
  await expect(figure).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect(await page.pageErrors()).toEqual([]);
});

test("new reports separates local prospective results from 13 archived station scores", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "New reports" }).click();
  const chart = page.getByRole("group", { name: "Station skill" });
  await expect(chart.getByRole("button")).toHaveCount(13);
  await chart.getByRole("button", { name: /KSAC/ }).click();
  await expect(page.getByText(/SACRAMENTO\/EXECUTIV ·/)).toBeVisible();
  await expect(page.getByText(/No forecasts have been recorded/)).toBeVisible();
  await page.getByText(/How to record next-day/).click();
  await expect(page.getByText(/prospective verify/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect(await page.pageErrors()).toEqual([]);
});

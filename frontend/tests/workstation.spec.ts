import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const desk = "/dashboard/?view=workstation&scenario=baseline&month=10&lat=39.8103&lon=-121.4358&hour=3";

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(/^https?:\/\//, (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== baseURL) return route.abort();
    if (url.pathname.startsWith("/api/v1/live/") || url.pathname.startsWith("/api/v1/environment/")) {
      return route.fulfill({ json: { status: "unavailable" } });
    }
    return route.continue();
  });
});
test.afterEach(async ({ page }) => expect(await page.pageErrors()).toEqual([]));

test("save, compare, export and restore a complete study without changing the clock", async ({ page }) => {
  await page.goto(desk + "&mode=2d&ignitions=39.814,-121.44&fuel=7.5&seed=61");
  await page.getByLabel("Run name").fill("Butte baseline");
  await button(page,"Save run").click();
  await expect(page.getByText(/Saved “Butte baseline”/)).toBeVisible();
  await page.getByLabel("Scenario", { exact: true }).selectOption("diablo_wind");
  const compare = page.getByRole("table", { name: "Saved and current results" });
  const temperatures = compare.getByRole("row", { name: /Temperature/ }).locator("td");
  await expect(temperatures).toHaveCount(2);
  expect(await temperatures.first().textContent()).not.toEqual(await temperatures.last().textContent());
  await button(page, "Next hour").click();
  await page.reload();
  await button(page, "Reopen").click();
  await expect(page.getByLabel("Scenario",{exact:true})).toHaveValue("baseline");
  await expect(page).toHaveURL(/hour=3&/);
  const file = page.waitForEvent("download");
  await button(page, "Export study").click();
  const result = JSON.parse(readFileSync(await (await file).path(), "utf8"));
  expect(result.run.version).toBe("4.0.0.dev0");
  expect(result.settings.seed).toBe(61);
  expect(result.settings.moisture).toBe(7.5);
  expect(result.spread.grid_status.ignitions_used).toBe(2);
  expect(result.county.name).toBe("Butte");
  expect(result.hazards.result.hourly[3].timestamp).toBe(result.run.valid);
  expect(result.weather.timeline[3].temperature_c).toBe(result.run.temp);
  await button(page, "Remove").click();
  await button(page, "Confirm removal").click();
  await expect(compare).toHaveCount(0);
  await button(page, "Open outlook").click();
  await button(page, "View hour on map").click();
  await expect(page).toHaveURL(/hour=3&/);
});

test("mobile workstation keeps replay geography and supports weather-only and unavailable live states", async ({ page }) => {
  await page.setViewportSize({width:360,height:800});
  await page.goto("/dashboard/?replay=camp_fire_2018&hour=2&view=workstation");
  await expect(page.getByRole("heading", {name: "Butte County"})).toBeVisible();
  await button(page,"Climate history").click();
  await expect(page.getByLabel("County", { exact: true })).toHaveValue("06007");
  await button(page,"Workstation").click();
  await page.getByLabel("Historical event").selectOption("atmospheric_river_2023");
  await expect(page.getByText(/covers weather and hazards only/)).toBeVisible();
  await button(page,"Save run").click();
  await expect(page.getByRole("table",{name:"Saved and current results"})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await button(page,"Live CA").click();
  await expect(page.getByRole("heading", {name:"Weather unavailable"})).toBeVisible();
  await expect(button(page,"Save run")).toBeDisabled();
  await button(page,"Reopen").click();
  await expect(page.getByText(/covers weather and hazards only/)).toBeVisible();
});

test("browser storage restrictions leave the run and study export usable", async ({page}) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", { get: () => { throw new Error("blocked"); } });
  });
  await page.goto(desk);
  await button(page, "Save run").click();
  await expect(page.getByText(/Could not save changes/)).toBeVisible();
  await expect(button(page, "Export study")).toBeEnabled();
});

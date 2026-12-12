import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const upload = (page: Page, contents: unknown) =>
  page.getByLabel("Study JSON file").setInputFiles({
    name: "study.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(contents)),
  });
const desk = "/dashboard/?view=workstation&hour=3&seed=61&month=10";
async function download(page: Page) {
  const pending = page.waitForEvent("download");
  await button(page, "Export study").click();
  const file = await pending;
  return JSON.parse(readFileSync(await file.path(), "utf8"));
}

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(/^https?:\/\//, (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== baseURL) return route.abort();
    if (url.pathname.startsWith("/api/v1/live/")) return route.fulfill({ json: { status: "unavailable" } });
    return route.continue();
  });
});
test.afterEach(async ({ page }) => expect(await page.pageErrors()).toEqual([]));

test("imported hours stay local and a stored-weather rerun uses the exported spread request", async ({
  page,
}) => {
  await page.goto(desk + "&mode=2d&scenario=baseline&ignitions=34.14,-118.80&dynamic_moisture=1");
  const study = await download(page);
  const selector = page.getByLabel("Scenario", { exact: true });
  await selector.selectOption("diablo_wind");
  await expect(button(page, "Export study")).toBeEnabled();
  const dialog = page.getByRole("dialog");
  const sent: string[] = [];
  page.on("request", (req) => {
    if (new URL(req.url()).pathname.startsWith("/api/")) sent.push(req.url());
  });
  await upload(page, study);
  await expect(dialog.getByRole("heading", { name: "Stored weather" })).toBeVisible();
  await dialog.getByRole("button", { name: "Next hour" }).click();
  await expect(dialog.getByLabel("Forecast hour")).toHaveValue("4");
  await expect(page).toHaveURL(/hour=3&/);
  expect(sent).toEqual([]);
  const rerun = page.waitForRequest("**/fire-risk/spread-2d");
  await dialog.getByRole("button", { name: "Rerun with stored weather" }).click();
  expect((await rerun).postDataJSON()).toEqual(study.spread_request.payload);
  await expect(dialog.getByText(/New result/)).toBeVisible();
  await button(page, "Load controls").click();
  await expect(selector).toHaveValue("baseline");
  await expect(page).toHaveURL(/hour=3&/);
  await expect(dialog).toHaveCount(0);
});

test("legacy 3.0 files work on phones even when current weather is unavailable", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await page.goto(desk + "&replay=camp_fire_2018");
  const study = await download(page);
  study.run.version = "3.0.0";
  delete study.spread_request;
  for (const key of [
    "dynamic_moisture",
    "terrain_wind",
    "physical_spotting",
    "adaptive_resolution",
    "incremental",
  ])
    delete study.settings[key];
  await button(page, "Live CA").click();
  await expect(page.getByText("Weather unavailable")).toBeVisible();
  await upload(page, study);
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/v3.0.0/)).toBeVisible();
  await expect(dialog.getByLabel("Replay hour")).toHaveValue("3");
  expect(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth)).toBe(true);
  await button(page, "Close study").click();
  await expect(dialog).toHaveCount(0);
});

test("study import rejects altered weather, unsafe requests and oversized files", async ({ page }) => {
  await page.goto(desk);
  const source = await download(page);
  for (const broken of [
    { ...source, format: "wrong" },
    { ...source, run: { ...source.run, area: source.run.area + 1 } },
    { ...source, spread_request: { endpoint: "https://example.com", payload: {} } },
    {
      ...source,
      weather: {
        ...source.weather,
        timeline: [{ ...source.weather.timeline[0], temperature_c: "<script>" }],
      },
    },
  ]) {
    await upload(page, broken);
    await expect(page.getByText(/Invalid study/)).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await button(page, "Dismiss import error").click();
  }
  await page
    .getByLabel("Study JSON file")
    .setInputFiles({
      name: "study.json",
      mimeType: "application/json",
      buffer: Buffer.alloc(16 * 1024 * 1024 + 1),
    });
  await expect(page.getByText(/16 MiB/)).toBeVisible();
});

test("ensemble, elliptical and weather-only studies keep their model scope", async ({ page }) => {
  for (const [flags, model] of [
    ["&mode=mc&members=5", "Monte Carlo"],
    ["&mode=elliptical", "Rothermel ellipse"],
    ["&replay=atmospheric_river_2023", "Weather only"],
  ]) {
    await page.goto(desk + flags);
    const study = await download(page);
    await upload(page, study);
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText(model, { exact: false })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Rerun with stored weather" })).toHaveCount(
      study.spread ? 1 : 0,
    );
    await button(page, "Close study").click();
  }
});

import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const terrain = "/dashboard/?view=terrain";

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(/^https?:\/\//, (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== baseURL) return route.abort();
    if (url.pathname.startsWith("/api/v1/live/"))
      return route.fulfill({ json: { status: "unavailable" } });
    return route.continue();
  });
});

test.afterEach(async ({ page }) => expect(await page.pageErrors()).toEqual([]));

test("terrain rotates the archived surface, switches layers and follows the weather clock", async ({
  page,
}) => {
  await page.goto(terrain);
  const ground = page.getByRole("img", { name: /Elevation surface/ });
  await expect(ground).toBeVisible();
  await expect(page.getByText("USGS 3DEP (archived)")).toBeVisible();
  await expect(button(page, "Wind traces")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await button(page, "Wind traces").click();
  await expect(button(page, "Wind traces")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  const before = await ground.screenshot();
  await ground.press("ArrowLeft");
  expect((await ground.screenshot()).equals(before)).toBe(false);
  await button(page, "Overhead view").click();
  await expect(page.getByLabel("Vertical scale")).toBeDisabled();
  await ground.click({
    position: {
      x: (await ground.boundingBox())!.width / 2 + 40,
      y: (await ground.boundingBox())!.height / 2,
    },
  });
  await expect(button(page, "Recenter")).toBeVisible();
  await button(page, "Recenter").click();
  await button(page, "Reset camera").click();
  await expect(page.getByLabel("Vertical scale")).toBeEnabled();
  await button(page, "Fuels").click();
  await expect(page.getByText("chaparral", { exact: true })).toBeVisible();
  await button(page, "Coverage").click();
  await expect(page.getByText("Elevation only", { exact: true })).toBeVisible();
  await button(page, "Play").click();
  await expect(page.getByRole("slider", { name: "Forecast hour" })).toHaveValue(
    "1",
  );
  await button(page, "Pause").click();
  await expect(page).toHaveURL(/hour=1&/);
});

test("phone terrain uses replay location, historical fuels and local units", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(terrain + "&replay=camp_fire_2018&hour=2");
  await expect(page.getByText(/39.8103° N/)).toBeVisible();
  await expect(page.getByText(/LANDFIRE 2016/)).toBeVisible();
  await expect(page.getByLabel("Replay hour")).toHaveValue("2");
  await button(page, "Change units").click();
  await expect(page.getByText(/394 ft spacing/)).toBeVisible();
  await button(page, "Fuels").click();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(360);
});

test("missing terrain preserves hourly weather and missing weather disables wind", async ({
  page,
}) => {
  await page.route("**/api/v1/terrain/**", (route) => route.abort());
  await page.goto(terrain);
  await expect(
    page.getByRole("heading", { name: "Mapped terrain unavailable" }),
  ).toBeVisible();
  await expect(page.getByLabel("Forecast hour")).toBeVisible();
  await page.unroute("**/api/v1/terrain/**");
  await button(page, "Retry terrain").click();
  await expect(page.getByText(/LANDFIRE 2025/)).toBeVisible();
  await page.goto(terrain + "&live=1");
  await expect(
    page.getByRole("heading", { name: "Point weather unavailable" }),
  ).toBeVisible();
  await expect(button(page, "Wind traces")).toBeDisabled();
  await expect(button(page, "Play")).toHaveCount(0);
  await expect(page.getByText(/LANDFIRE 2025/)).toBeVisible();
});

test("terrain scenarios track replay hours and clear after changed inputs", async ({
  page,
}) => {
  await page.goto(terrain + "&replay=camp_fire_2018&hour=2");
  await button(page, "Run scenario").click();
  await expect(page.getByText(/first run/)).toBeVisible();
  await expect(page.getByText(/Burned in 5 of 5 runs/)).toBeVisible();
  await expect(page.getByText(/routed flow/)).toBeVisible();
  await expect(page.getByText(/Median area/)).toBeVisible();
  await expect(page.getByText(/Peak so far/)).toBeVisible();
  await expect(page.getByText("New area · hour 2")).toBeVisible();
  await page.getByLabel("Elliptical surface spread").check();
  await page.getByLabel("Track embers through changing winds").check();
  await page.getByLabel(/Growth marker/).fill("100");
  await page.getByLabel(/Mix rain and snow/).check();
  await page.getByLabel(/Routing time/).fill("12");
  await page.getByLabel(/Initial snow water/).fill("100");
  await expect(page.getByText(/Peak so far/)).toHaveCount(0);
  await button(page, "Run scenario").click();
  await expect(page.getByText(/Peak so far/)).toBeVisible();
  await expect(
    page.getByText(/Elliptical spread · wind-following embers/),
  ).toBeVisible();
  await expect(page.getByText(/runs reached your/)).toBeVisible();
  await expect(page.getByText(/12 h routing/)).toBeVisible();
  await expect(page.getByText(/snowfall water/)).toBeVisible();
  const download = page.waitForEvent("download");
  await button(page, "Export scenario").click();
  expect((await download).suggestedFilename()).toBe("terrain-scenario.json");
  await page.setViewportSize({ width: 320, height: 780 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  await page.getByLabel("Five ember runs").uncheck();
  await expect(
    page.getByLabel("Track embers through changing winds"),
  ).not.toBeChecked();
  await expect(
    page.getByLabel("Track embers through changing winds"),
  ).toBeDisabled();
  await expect(page.getByText(/first run/)).toHaveCount(0);
  await expect(button(page, "Run scenario")).toBeVisible();
});

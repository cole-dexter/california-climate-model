import { expect, test, type Page } from "@playwright/test";

const menu = (page: Page) => page.getByRole("combobox", { name: "Map layer" });
const scale = (page: Page) => page.locator(".wx-scale");

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(/^https?:\/\//, (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== baseURL) return route.abort();
    if (url.pathname.startsWith("/api/v1/live/") || url.searchParams.get("live") === "true") {
      return route.fulfill({ json: { status: "unavailable", points: [] } });
    }
    return route.continue();
  });
});

test.afterEach(async ({ page }) => {
  expect((await page.pageErrors()).map((e) => e.message)).toEqual([]);
});

test("five statewide hazards use the selected simulation grid, legend and comparison", async ({ page }) => {
  const grid = page.waitForResponse((r) => r.url().includes("/climate/statewide-snapshot?"));
  await page.goto("/dashboard/?units=metric&scenario=heat_dome");
  const snapshot = await (await grid).json();
  const hazards = [
    ["fosberg_ffwi", "Fosberg FFWI", "FFWI", "0", "100"],
    ["hdw_index", "Surface HDW", "hPa·m/s", "0", "≥600"],
    ["heat_exposure_c", "Heat exposure", "°C", "≤0", "≥55"],
    ["wet_bulb_c", "Wet bulb", "°C", "≤-10", "≥35"],
    ["wind_chill_c", "Wind chill", "°C", "≤-25", "≥10"],
  ];
  const gradients = new Set<string>();
  for (const [key, name, unit, lo, hi] of hazards) {
    expect(snapshot.hazard_fields).toContain(key);
    await menu(page).selectOption({ label: name });
    await expect(scale(page)).toContainText(unit);
    await expect(scale(page).locator(".wx-ramp")).toBeVisible();
    const ticks = scale(page).locator(".wx-ticks span");
    await expect(ticks.first()).toHaveText(lo);
    await expect(ticks.last()).toHaveText(hi);
    gradients.add(
      await scale(page)
        .locator(".wx-ramp")
        .evaluate((node) => getComputedStyle(node).backgroundImage),
    );
  }
  expect(gradients.size).toBe(5);
  await page.getByRole("button", { name: "Change units" }).click();
  await expect(scale(page)).toContainText("°F");
  await expect(scale(page).locator(".wx-ticks span")).toHaveText(["≤-13", "18.5", "≥50"]);
  await page.getByRole("button", { name: "Compare scenarios" }).click();
  await expect(page.locator(".wx-labels")).not.toContainText("no grid");
  await page.getByRole("button", { name: "About Wind chill layer" }).click();
  const info = page.getByRole("region", { name: "Layer details" });
  await expect(info).toContainText("50°F");
  await expect(info).toContainText("3 mph");
  await expect(info).toContainText(snapshot.hazard_engine === "rust-rayon" ? "Rust (Rayon)" : "Python");
  await expect(info.getByText(/of \d+ grid points/)).toHaveCount(2);
  await expect(info).toContainText("ms");
  await page.getByRole("button", { name: "Close map settings" }).click();
  await menu(page).selectOption("hdw_index");
  await expect(scale(page)).toContainText("hPa·m/s");
});

test.describe("mobile hazard layers", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test("live zeros render, nulls leave a gap, and unavailable indices preserve weather", async ({ page }) => {
    const reading = {
      lat: 37,
      lon: -120,
      temperature_c: 9,
      wind_speed_ms: 2,
      wind_direction_deg: 100,
      fosberg_ffwi: 0,
      hdw_index: 2,
      heat_exposure_c: 9,
      wet_bulb_c: null,
      wind_chill_c: 8,
    };
    let failed = false;
    await page.route("**/climate/statewide-snapshot?*", (route) =>
      route.fulfill({
        json: {
          status: "live",
          source: "Open-Meteo hourly forecast",
          timestamp: "2026-07-01T16:00:00Z",
          points: [reading, { ...reading, lat: 38, lon: -121, fosberg_ffwi: null }],
          hazard_fields: ["fosberg_ffwi", "hdw_index", "heat_exposure_c", "wet_bulb_c", "wind_chill_c"],
          hazard_engine: failed ? "unavailable" : "rust-rayon",
          hazard_compute_ms: 0.15,
        },
      }),
    );
    await page.goto("/dashboard/?live=1&units=us");
    await menu(page).selectOption("fosberg_ffwi");
    await expect(scale(page).locator(".wx-ramp")).toBeInViewport();
    await page.getByRole("button", { name: "About Fosberg FFWI layer" }).tap();
    const info = page.getByRole("region", { name: "Layer details" });
    await expect(info).toContainText("1 of 2 grid points");
    await expect(info).toContainText("Rust (Rayon) · 0.15 ms");
    await page.getByRole("button", { name: "Close map settings" }).tap();
    await menu(page).selectOption("wet_bulb_c");
    await expect(scale(page)).toContainText("No grid data");
    await expect(scale(page).locator(".wx-ramp")).toHaveCount(0);
    await menu(page).selectOption("heat_exposure_c");
    await expect(scale(page).locator(".wx-ticks span")).toHaveText(["≤32", "81.5", "≥131"]);
    await expect(scale(page)).toContainText("Open-Meteo");
    failed = true;
    await page.getByRole("button", { name: "Refresh live data" }).tap();
    await expect(scale(page)).toContainText("No grid data");
    await menu(page).selectOption("temperature_c");
    await expect(scale(page).locator(".wx-ramp")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });
});

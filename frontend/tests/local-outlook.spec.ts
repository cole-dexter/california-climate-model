import { test, expect, type Page } from "@playwright/test";

const start = Date.UTC(2026, 6, 10, 12);
const at = (h: number) => new Date(start + h * 3600000).toISOString();
const hours = Array.from({ length: 24 }, (_, i) => ({
  start: at(i),
  weather: 0.0003 + 0.005 * Math.exp(-0.5 * ((i - 10) / 3.8) ** 2),
  calendar: 0.00055 + 0.0024 * Math.exp(-0.5 * ((i - 9) / 4) ** 2),
  temp_c: 24 + Math.round(8 * Math.cos(((i - 10) * Math.PI) / 12)),
  vpd_kpa: 1.6 + i * 0.05,
  wind_ms: 4,
  gust_ms: 6 + i * 0.2,
  thunder_pct: 2,
  precip_pct: 1,
  rain_mm: 0,
  interval_start: at(i - (i % 3)),
  guidance_day: 1,
}));
const forecast = {
  start: at(0),
  end: at(24),
  weather: 1 - hours.reduce((a, v) => a * (1 - v.weather), 1),
  calendar: 1 - hours.reduce((a, v) => a * (1 - v.calendar), 1),
  hours,
  second_day_hours: 0,
  nearby: [{ tile: 2213, east: 0, north: 0, weather: 0.012, calendar: 0.01 }],
};
const feeds = {
  status: "partial",
  checked_at: at(-1),
  older_candidates: 1,
  truncated: false,
  radius_km: 40,
  reports: [
    {
      event_id: "nifc:demo",
      name: "Example report",
      latitude: 39.8,
      longitude: -121.615,
      providers: ["nifc"],
      distance_miles: 4.5,
    },
  ],
  signals: [
    {
      latest: at(-2),
      support: "single_scan",
      satellites: ["goes"],
      latitude: 39.755,
      longitude: -121.614,
      pixels: 2,
      distance_km: 9,
      nearby_report: null,
      examples: [{ code: "goes", quality: "mask 10", observed_at: at(-2), retrieved_at: at(-1) }],
    },
  ],
  sources: {
    goes: { status: "received", name: "GOES-18 ABI", latest: at(-2), retrieved_at: at(-1), matches: 2 },
  },
};

async function setup(page: Page, baseURL: string, outage = false, shorter = false) {
  await page.clock.setFixedTime(new Date(at(-1)));
  const starts: object[] = [];
  let checks = 0;
  await page.route(/^https?:\/\//, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== baseURL) return route.abort();
    if (url.pathname.startsWith("/api/v1/live/")) return route.fulfill({ json: { status: "unavailable" } });
    if (url.pathname === "/api/v1/monitors" && request.method() === "GET")
      return route.fulfill({
        json: {
          monitors: [
            {
              id: 1,
              label: "Saved ridge",
              latitude: 39.7592,
              longitude: -121.6106,
              wildfire_radius_miles: 28,
              enabled: true,
            },
          ],
        },
      });
    if (!url.pathname.startsWith("/api/v1/local/")) return route.continue();
    const input = request.postDataJSON();
    if (url.pathname.endsWith("/signals"))
      return route.fulfill({
        json: outage ? { ...feeds, reports: [], signals: [], status: "unavailable" } : feeds,
      });
    if (url.pathname.endsWith("/conditions")) {
      checks++;
      return route.fulfill({
        json: {
          evaluated_at: at(-1),
          feeds: { nws: { status: "live", supplemental: true } },
          nws_current: [],
          nws_upcoming: [
            {
              event: "Fire Weather Watch",
              onset: at(1),
              expires: at(7),
              issuer: "NWS",
              url: "https://www.weather.gov/",
            },
          ],
          current_weather: { temperature: 28, fwi: 10 },
          coverage_complete: false,
          air_quality: { us_aqi: 44 },
        },
      });
    }
    if (url.pathname.endsWith("/scenario")) {
      starts.push(input);
      return route.fulfill({
        json: {
          status: "modeled",
          members: 12,
          station: "KOVE",
          start: at(0),
          distance_km: 4.5,
          results: [1, 3, 6].map((hour) => ({
            hour,
            reached: hour,
            unresolved: 1,
            not_reached_in_window: 11 - hour,
          })),
        },
      });
    }
    if (input.fetch === false) return route.continue();
    if (outage)
      return route.fulfill({ json: { status: "source_unavailable", context: null, forecast: null } });
    const grid = await route.fetch({ postData: { ...input, fetch: false } });
    const map = await grid.json();
    await route.fulfill({
      json: {
        ...map,
        generated_at: at(-1),
        forecast: shorter
          ? {
              ...forecast,
              hours: hours.slice(0, 7),
              end: at(7),
              prior_cycle: true,
              window: "partial",
              second_day_hours: 7,
            }
          : forecast,
        status: "available",
        source: { cycle: at(-6), received: at(-2), published: at(-5) },
      },
    });
  });
  await page.goto("/dashboard/?view=local&lat=39.754&lon=-121.615&units=metric");
  return { starts, checks: () => checks };
}

async function grab(page: Page, name: string) {
  if (process.env.CA_SCREEN_DIR)
    await page.screenshot({ fullPage: true, path: process.env.CA_SCREEN_DIR + "/" + name + ".png" });
}
test.afterEach(async ({ page }) => expect(await page.pageErrors()).toEqual([]));

test("the outlook separates forecast, report, detection, optional point check and scenario", async ({
  page,
  baseURL,
}) => {
  const state = await setup(page, baseURL!);
  await expect(page.getByRole("heading", { name: "Local fire outlook" })).toBeVisible();
  await expect(page.locator(".lc-risk")).toContainText("Chance of at least one");
  await expect(page.locator(".lc-stream")).toContainText("NIFC candidate");
  expect(state.checks()).toBe(0);
  expect(page.url()).not.toContain("lat=");
  await grab(page, "local");
  const bars = page.getByRole("group", { name: "Hourly discovery estimates" }).getByRole("button");
  await expect(bars).toHaveCount(24);
  await bars.nth(1).click();
  await page.keyboard.press("ArrowRight");
  await expect(bars.nth(2)).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Map layer").selectOption("Terrain");
  const grid = page.getByRole("group", { name: "Explore 1 km cells with arrow keys" });
  await expect(page.getByRole("button", { name: "Test a start" })).toBeDisabled();
  await grid.focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await page.getByRole("button", { name: "Test a start" }).click();
  expect(state.starts).toHaveLength(0);
  await page.getByRole("button", { name: "Run 12 scenarios" }).click();
  await expect(page.getByRole("table")).toContainText("Unresolved");
  expect(state.starts).toHaveLength(1);
  await page.getByRole("button", { name: "Check this point" }).click();
  await expect(page.getByText("Upcoming · Fire Weather Watch")).toBeVisible();
  expect(state.checks()).toBe(1);
  await page.getByLabel("Outlook location").selectOption("1");
  await expect(page.locator(".lc-whatif table")).toHaveCount(0);
  await expect(page.getByText("Upcoming · Fire Weather Watch")).toHaveCount(0);
  expect(page.url()).not.toContain("121.6106");
});

test("the offline map survives a forecast outage", async ({ page, baseURL }) => {
  await setup(page, baseURL!, true);
  await expect(page.getByText("Forecast unavailable")).toBeVisible();
  await expect(page.getByText("Feeds unavailable")).toBeVisible();
  await expect(page.locator(".lc-raster svg")).toBeVisible();
  await expect(page.locator(".lc-risk")).toHaveCount(0);
  await grab(page, "local-offline");
});

test("short guidance is labeled and keyboard exploration wraps at the last valid hour", async ({
  page,
  baseURL,
}) => {
  await setup(page, baseURL!, false, true);
  await expect(page.getByText(/Only 7 future hours remain/)).toBeVisible();
  await expect(page.locator(".lc-tag").first()).toContainText("7 h");
  const bars = page.getByRole("group", { name: "Hourly discovery estimates" }).getByRole("button");
  await expect(bars).toHaveCount(7);
  await bars.last().focus();
  await page.keyboard.press("ArrowRight");
  await expect(bars.first()).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(bars.last()).toBeFocused();
});

test("a laptop waking late hides stale values without sending another point request", async ({
  page,
  baseURL,
}) => {
  const state = await setup(page, baseURL!);
  await page.getByRole("button", { name: /Nearby activity/ }).click();
  await expect(page.getByRole("region", { name: "Nearby observations" })).toBeFocused();
  await page.getByRole("button", { name: "Official weather alerts" }).click();
  await page.getByRole("button", { name: "Check this point" }).click();
  await expect(page.getByText("Upcoming · Fire Weather Watch")).toBeVisible();
  await page.clock.setFixedTime(new Date(at(8)));
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(page.getByText(/saved display has expired/)).toBeVisible();
  await expect(page.getByText("Example report")).toHaveCount(0);
  await expect(page.getByText(/This check is out of date/)).toBeVisible();
  await expect(page.getByText(/Fire Weather Watch/)).toHaveCount(0);
  expect(state.checks()).toBe(1);
});

test("mobile and tablet stay within the viewport and expose all destinations", async ({ page, baseURL }) => {
  await setup(page, baseURL!);
  await expect(page.locator(".lc-forecast")).toBeVisible();
  for (const width of [1560, 1485, 1364, 1140, 1030, 986, 882, 801, 800, 680, 540, 390, 320]) {
    await page.setViewportSize({ width, height: 880 });
    const extent = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      document.documentElement.clientWidth,
    ]);
    expect(extent[0], "width " + width).toBeLessThanOrEqual(extent[1]);
    expect(
      await page
        .locator(".lc-histogram small")
        .evaluateAll((ticks) => ticks.every((tick) => tick.getBoundingClientRect().height <= 20)),
      "single-line hour labels at " + width,
    ).toBe(true);
    await expect(page.getByRole("navigation", { name: "Primary" }).getByText("Outlook")).toBeInViewport();
    if (width === 390) await grab(page, "local-phone");
    if (width === 986) await grab(page, "local-tablet");
  }
});

test("a monitor can be saved using coordinates without a street address", async ({ page, baseURL }) => {
  await setup(page, baseURL!);
  let body: Record<string, unknown> | undefined;
  await page.route("**/api/v1/monitors", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    body = route.request().postDataJSON();
    return route.fulfill({ json: { monitor: body, geocode_source: "manual_coordinates" } });
  });
  await page.getByRole("button", { name: "Manage monitors" }).click();
  await page.getByRole("radio", { name: "Coordinates" }).click();
  await page.getByLabel("Location Label").fill("Farm");
  await page.getByLabel("Latitude").fill("39.9");
  await page.getByLabel("Longitude").fill("-121.9");
  await page.getByRole("button", { name: "Save Coordinates" }).click();
  await expect.poll(() => body).toMatchObject({ latitude: 39.9, longitude: -121.9, label: "Farm" });
  expect(body).not.toHaveProperty("address");
  await page.getByRole("button", { name: "Local Outlook" }).click();
  await expect(page.getByLabel("Outlook location")).toHaveValue("1");
});

import { readFileSync } from "node:fs";
import { test, expect, type Page } from "@playwright/test";

const inspector = (page: Page) => page.getByRole("complementary", { name: "Selected location" });
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

test.beforeEach(async ({ page, baseURL }) => {
  // Real FastAPI responses for local analysis. Never depend on external basemaps
  // or request live data from the server during these tests.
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
  expect((await page.pageErrors()).map((error) => error.message)).toEqual([]);
});

test("the default map and Monte Carlo results load without external tiles", async ({ page }) => {
  await page.goto("/dashboard/");
  await expect(page.locator(".wx-pin")).toBeInViewport();
  const canvas = page.locator(".maplibregl-canvas");
  await expect(canvas).toBeVisible();
  await expect(page.locator(".wx-ramp")).toBeVisible();
  await expect(inspector(page)).toContainText("Malibu, CA");
  await expect(inspector(page)).toContainText("Simulation · Critical fire weather");
  await expect(page.getByText(/Red Flag Warning/i)).toHaveCount(0);
  await expect(page.getByRole("img", { name: /Burn area distribution/ })).toBeVisible();
  await expect(button(page, "Download modeled GeoJSON")).toBeEnabled();

  // A pin, legend and controls can render over a blank WebGL canvas. Capture
  // only the map pixels and check that the land stands out from the ocean.
  await expect
    .poll(async () => {
      const png = await canvas.screenshot({
        style:
          ".wx-map * { visibility: hidden !important } .wx-map canvas.maplibregl-canvas { visibility: visible !important }",
      });
      return page.evaluate(
        async (src) => {
          const image = new Image();
          image.src = src;
          await image.decode();
          const ctx = new OffscreenCanvas(100, 100).getContext("2d")!;
          ctx.drawImage(image, 0, 0, 100, 100);
          const pixels = new Uint32Array(ctx.getImageData(0, 0, 100, 100).data.buffer);
          const ocean = pixels[101];
          return pixels.filter((pixel) => pixel !== ocean).length / pixels.length;
        },
        "data:image/png;base64," + png.toString("base64"),
      );
    })
    .toBeGreaterThan(0.05);
});

test("local layers and location search work while remote tiles are still pending", async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  const tiles = /arcgisonline[.]com.*MapServer\/tile\//;
  await page.route(tiles, async (route) => {
    await pending;
    await route.abort();
  });
  const firstTile = page.waitForRequest(tiles);
  try {
    await page.goto("/dashboard/", { waitUntil: "domcontentloaded" });
    await firstTile;
    await expect(page.locator(".wx-pin")).toBeInViewport();
    await expect(page.locator(".wx-ramp")).toBeVisible();
    await page.keyboard.press("Control+k");
    const search = page.getByLabel("Search locations");
    await search.fill("Death Valley");
    await search.press("Enter");
    await expect(inspector(page)).toContainText("36.250° N");
    await expect(inspector(page)).toContainText("116.820° W");
    await expect(page.locator(".wx-pin")).toBeInViewport();
  } finally {
    release();
  }
  await expect(page.getByText("Base tiles unavailable")).toBeVisible();
});

test("compare scenarios and move the map divider with the keyboard", async ({ page }) => {
  await page.goto("/dashboard/");
  await button(page, "Compare scenarios").click();
  await expect(page.getByLabel("Comparison scenario")).toHaveValue("baseline");
  await page.getByLabel("Comparison scenario").selectOption("ssp5_85_2100");
  await expect(page.locator(".wx-labels span").last()).toHaveText("SSP5-8.5 · 2100");
  const divider = page.getByRole("slider", { name: "Scenario divider" });
  await expect(divider).toHaveAttribute("aria-valuenow", "50");
  await divider.press("ArrowRight");
  await expect(divider).toHaveAttribute("aria-valuenow", "51");
  await button(page, "Compare scenarios").click();
  await expect(divider).toHaveCount(0);
});

test("Camp Fire uses one replay clock for the weather, model and map", async ({ page }) => {
  await page.goto("/dashboard/");
  const spread = page.waitForRequest((req) => req.url().endsWith("/fire-risk/spread-2d"));
  await button(page, "Replay").click();
  await expect(page.getByLabel("Historical event")).toHaveValue("camp_fire_2018");
  await expect(page.getByRole("slider", { name: "Replay hour" })).toHaveValue("4");
  await expect(inspector(page)).toContainText("17.8°C");
  expect((await spread).postDataJSON().wind_schedule[4]).toMatchObject({ temperature: 17.8, humidity: 12 });
  await expect(inspector(page)).toContainText("4 h burned area");
  await expect(page.locator(".wx-fire")).toContainText("Modeled spread");
  await expect(page.locator(".wx-fire")).toContainText("CAL FIRE · final");
  await page.getByLabel("Show final perimeter").uncheck();
  await expect(page.locator(".wx-fire")).not.toContainText("CAL FIRE · final");
  await button(page, "Next hour").click();
  await expect(inspector(page)).toContainText("19.4°C");
  await expect(inspector(page)).toContainText("5 h burned area");
  await page.reload();
  await expect(page.getByRole("slider", { name: "Replay hour" })).toHaveValue("5");
  await expect(inspector(page)).toContainText("19.4°C");
});

test("live fire indices stay distinct and do not inherit the simulation risk badge", async ({ page }) => {
  const current = {
    hour: 0,
    timestamp: "2026-07-01T16:00:00Z",
    temperature_c: 21,
    humidity_pct: 68,
    precipitation_mm_hr: 0,
    vpd_kpa: 0.8,
    wind_speed_ms: 2.4,
    wind_direction_deg: 280,
    fwi: 15.22,
    fosberg_ffwi: 5.91,
    critical_fire_weather: false,
  };
  await page.route("**/api/v1/live/point-weather/**", (route) =>
    route.fulfill({
      json: { status: "live", source: "Open-Meteo", observed_at: current.timestamp, timeline: [current] },
    }),
  );
  await page.goto("/dashboard/");
  await expect(inspector(page)).toContainText("Risk score");
  await button(page, "Live CA").click();
  await expect(inspector(page)).toContainText("Open-Meteo · Current");
  const gauges = inspector(page).locator(".gauge");
  await expect(gauges.filter({ hasText: "Canadian FWI" }).locator("b")).toHaveText("15.2");
  await expect(gauges.filter({ hasText: "Fosberg FFWI" }).locator("b")).toHaveText("5.9");
  await expect(inspector(page)).not.toContainText("Risk score");
  await expect(inspector(page)).not.toContainText("Critical fire weather");
  await page.getByLabel("Chart metric").selectOption("fwi");
  await expect(page.getByRole("slider", { name: "Forecast hour" })).toHaveAttribute(
    "aria-valuetext",
    /15\.2$/,
  );
});

test("a live outage clears simulated readings and does not imply an all-clear", async ({ page }) => {
  await page.goto("/dashboard/");
  await expect(inspector(page)).toContainText("Canadian FWI");
  await button(page, "Live CA").click();
  await expect(page.getByRole("heading", { name: "Live weather unavailable" })).toBeVisible();
  await expect(page.getByText("NWS · Unavailable")).toBeVisible();
  await expect(page.getByText("CAL FIRE · Unavailable")).toBeVisible();
  await expect(page.getByText("Weather grid unavailable.", { exact: false })).toBeVisible();
  await expect(inspector(page)).toHaveCount(0);
  await expect(page.locator(".wx-ramp")).toHaveCount(0);
  await expect(button(page, "Download modeled GeoJSON")).toBeDisabled();
  await button(page, "Open simulation").click();
  await expect(inspector(page)).toContainText("Simulation");
});

test("county history links the year, map and climate indicators", async ({ page }) => {
  await page.goto("/dashboard/");
  await button(page, "Climate").click();
  await expect(page.getByLabel("County", { exact: true })).toHaveValue("06037");
  await page.getByLabel("County", { exact: true }).selectOption("06007");
  await page.getByLabel("Calendar year").selectOption({ label: "2018" });
  await expect(page.getByRole("heading", { name: "Butte County · 2018" })).toBeVisible();
  await page.getByRole("button", { name: /High VPD days/ }).click();
  await expect(page.getByRole("img", { name: /California, High VPD days/ })).toBeVisible();
  await expect(page.getByRole("slider", { name: "Select a year" })).toHaveAttribute("aria-valuetext", "2018");
  await button(page, "Change units").click();
  await expect(page.getByRole("button", { name: /Mean temperature/ })).toContainText("°F");
});

test("selecting Palisades in the backtest leaves the prior Camp Fire location", async ({ page }) => {
  await page.goto("/dashboard/");
  await button(page, "Replay").click();
  await expect(inspector(page)).toContainText("39.810° N");
  await button(page, "Backtest").click();
  await expect(page.getByText("14 of 30 correct")).toBeVisible();
  await expect(page.getByText("29 of 30 cases")).toBeVisible();
  await page.getByRole("button", { name: /^Palisades Fire/ }).press("Enter");
  await expect(inspector(page)).toContainText("Palisades Fire");
  await expect(inspector(page)).toContainText("34.072° N");
  await expect(inspector(page)).toContainText("118.542° W");
  await expect(page.locator(".wx-pin")).toBeInViewport();
  await expect(page).toHaveURL(/lat=34\.0720&lon=-118\.5420/);
});

test("all 32 fire records open the coordinates in the benchmark archive", async ({ page }) => {
  test.setTimeout(240_000);
  const archive = new URL("../../data/california_wildfire_benchmarks.json", import.meta.url);
  const { benchmarks } = JSON.parse(readFileSync(archive, "utf-8"));
  expect(benchmarks).toHaveLength(32);
  // Keep the real backtest and point timelines. Recomputing spread and a
  // statewide grid per navigation is unnecessary for this routing check.
  await page.route("**/fire-risk/monte-carlo", (route) => route.fulfill({ json: {} }));
  await page.route("**/fire-risk/spread-2d", (route) => route.fulfill({ json: {} }));
  await page.route("**/climate/statewide-snapshot?*", (route) => route.fulfill({ json: { points: [] } }));
  await page.goto("/dashboard/");
  for (const fire of benchmarks) {
    await test.step(fire.name, async () => {
      await button(page, "Backtest").click();
      if (fire.regime === "low_severity_control") await page.getByLabel("Include 2 controls").check();
      await button(page, fire.name).press("Enter");
      await expect(inspector(page)).toContainText(fire.latitude.toFixed(3) + "° N");
      await expect(inspector(page)).toContainText(Math.abs(fire.longitude).toFixed(3) + "° W");
    });
  }
});

test.describe("phone layout", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  test("selected point, summary and expandable inspector fit the viewport", async ({ page }) => {
    await page.goto("/dashboard/");
    await expect(page.locator(".wx-pin")).toBeInViewport();
    await expect(page.getByRole("heading", { name: "Malibu, CA" })).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    const expand = inspector(page).getByRole("button", { name: /Details/ });
    await expect(inspector(page).getByText("Canadian FWI")).toBeHidden();
    await expand.tap();
    await expect(inspector(page).getByText("Canadian FWI")).toBeVisible();
    await inspector(page).getByRole("button", { name: /Less/ }).tap();
    await expect(expand).toHaveAttribute("aria-expanded", "false");

    await button(page, "Model settings").tap();
    const action = button(page, "Download current GeoJSON");
    await expect(action).toBeEnabled();
    const [file] = await Promise.all([page.waitForEvent("download"), action.tap()]);
    const result = JSON.parse(readFileSync(await file.path(), "utf-8"));
    expect(result.type).toBe("FeatureCollection");
    expect(result.features.length).toBeGreaterThan(0);
    expect(result.features[0].properties).toMatchObject({
      source: "Modeled spread",
      scene: "simulation",
      model: "mc",
      scenario: "santa_ana",
      latitude: 34.1408,
      longitude: -118.8062,
    });
  });
});

test("an official point warning is visible during a weather outage and expires on time", async ({ page }) => {
  const start = new Date("2026-10-15T21:00:00Z");
  await page.clock.install({ time: start });
  await page.route("**/api/v1/live/alerts?*", (route) =>
    route.fulfill({
      json: {
        status: "live",
        alerts: [
          {
            event: "Red Flag Warning",
            issuer: "NWS Los Angeles",
            area_desc: "Malibu",
            expires: "2026-10-15T21:02:00Z",
            url: "https://api.weather.gov/alerts/test",
          },
        ],
      },
    }),
  );
  await page.goto("/dashboard/?live=1");
  const link = page.getByRole("link", { name: "Red Flag Warning · NWS Los Angeles" });
  await expect(link).toHaveAttribute("href", "https://api.weather.gov/alerts/test");
  await expect(page.getByRole("alert")).toContainText("Malibu");
  await expect(page.getByRole("heading", { name: "Live weather unavailable" })).toBeVisible();
  await page.clock.fastForward(125000);
  await expect(link).toHaveCount(0);
  await expect(page.getByText("NWS · 0 red flags")).toBeVisible();
});

test("mapped fuels and the 2D clock update the selected point", async ({ page }) => {
  await page.goto("/dashboard/?terrain=1");
  await expect(inspector(page)).toContainText("Nonburnable ignition cell");
  await expect(inspector(page)).toContainText("0 ha");
  await expect(button(page, "Download modeled GeoJSON")).toBeDisabled();
  await button(page, "Model settings").click();
  await page.getByLabel("USGS 3DEP").uncheck();
  await page.getByLabel("Spread model").selectOption("2d");
  const req = page.waitForRequest((r) => r.url().endsWith("/fire-risk/spread-2d"));
  await button(page, "Apply settings").click();
  expect((await req).postDataJSON().wind_schedule).toHaveLength(6);
  const slider = page.getByRole("slider", { name: "Elapsed spread" });
  await expect(slider).toHaveValue("6");
  await slider.press("ArrowLeft");
  await expect(page.locator(".wx-fire")).toContainText("1–5 h");
  await expect(inspector(page)).toContainText("5 h burned area");
});

test("hazard timeline, optional assumptions and return to map", async ({ page }) => {
  await page.goto("/dashboard/?view=hazards&scenario=heat_dome");
  await expect(page.getByRole("heading", { name: "Hourly conditions" })).toBeVisible();
  await button(page, "Dry lightning").click();
  await expect(page.locator(".hz-value")).toHaveText("No estimate");
  await button(page, "Site inputs").click();
  await button(page, "Load sample values").click();
  await button(page, "Apply inputs").click();
  await expect(page.locator(".hz-value")).toContainText("%");
  await page.getByText("Nearby observations", { exact: false }).first().click();
  await expect(page.getByText("NWS RAWS", { exact: false })).toBeVisible();
  await button(page, "View hour on map").click();
  await expect(inspector(page)).toBeVisible();
});
test("probabilities, final size and control sensitivity", async ({ page }) => {
  await page.goto("/dashboard/?view=backtest");
  await expect(page.getByText("Fire records (30)")).toBeVisible();
  await page.getByLabel("Include 2 controls").check();
  await expect(page.getByText("Fire records (32)")).toBeVisible();
  await button(page, "New reports").click();
  await expect(page.getByText(/actual reports?/)).toBeVisible();
  await page.getByRole("combobox", { name: "Station", exact: true }).selectOption("KBLU");
  await expect(page.getByText("Do predicted probabilities match report rates?")).toBeVisible();
  await button(page, "Final size").click();
  await expect(page.getByText(/training incidents within/)).toBeVisible();
  await expect(page.getByText(/21 reached 100 acres/)).toBeVisible();
});

test("ensemble links and exact settings support 1,024 members with server compute time", async ({ page }) => {
  // Exercise requests and units without running a large ensemble during the browser test.
  const endpoint = "**/fire-risk/monte-carlo";
  await page.route(endpoint, (route) => {
    const count = route.request().postDataJSON().n_members;
    return route.fulfill({
      json: {
        engine: count === 1024 ? "rust_pyo3_rayon" : "python",
        compute_time_ms: count === 1024 ? 1250 : 42.25,
        ensemble_members: count,
        burned_area_acres_stats: { p10: 10, p50_median: 20, p90: 30 },
        grid_dimension: 57,
        cell_size_m: 150,
      },
    });
  });
  await page.goto("/dashboard/");
  const result = inspector(page);
  await expect(result).toContainText("48 runs");
  await expect(result).toContainText("Python solver");
  await expect(result).toContainText("42.25 ms compute");
  await button(page, "Model settings").click();
  const slider = page.getByRole("slider", { name: "Ensemble members" });
  const exact = page.getByRole("spinbutton", { name: "Ensemble members" });
  await expect(slider).toHaveAttribute("max", "1024");
  await slider.press("End");
  await expect(exact).toHaveValue("1024");
  await exact.fill("1025");
  await button(page, "Apply settings").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await exact.fill("1024");
  const request = page.waitForRequest(endpoint);
  await button(page, "Apply settings").click();
  expect((await request).postDataJSON().n_members).toBe(1024);
  await expect(page).toHaveURL(/members=1024/);
  await expect(result).toContainText("1,024 runs");
  await expect(result).toContainText("Rust · Rayon solver");
  await expect(result).toContainText("1.25 s compute");
  await expect(result).not.toContainText("42.25 ms");
  const replay = page.waitForRequest(endpoint);
  await page.reload();
  expect((await replay).postDataJSON().n_members).toBe(1024);
  await expect(result).toContainText("Rust · Rayon solver");
});

test("mapped terrain limits and partial coverage stay distinct from solver status", async ({ page }) => {
  await page.route("**/fire-risk/spread-2d", (route) =>
    route.fulfill({
      json: {
        engine: "rust_pyo3",
        compute_time_ms: 7.83,
        burned_area_acres: 230,
        grid_dimension: 65,
        cell_size_m: 120,
        grid_status: {
          boundary_reached: true,
          first_boundary_hour: 3,
          stop_reason: "landscape_limit",
          ignitions_used: 1,
          ignitions_outside_grid: 0,
          ignitions_duplicate: 0,
          ignitions_nonburnable: 0,
          treated_cells: 0,
        },
        landscape: { status: "partial", elevation_coverage_pct: 99.8, fuel_coverage_pct: 85 },
      },
    }),
  );
  await page.goto("/dashboard/?mode=2d&terrain=1");
  const result = inspector(page);
  await expect(result).toContainText("Rust solver");
  await expect(result).toContainText("7.83 ms compute");
  await expect(result).toContainText("USGS 3DEP >99% · LANDFIRE 85%");
  await expect(result).toContainText("Estimates fill gaps");
  await expect(result).toContainText("grid edge at hour 3");
  await expect(result).toContainText("mapped terrain limit");
});

test("phone shows rejected starts and lets the user correct multi-ignition inputs", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const starts = "34.1408,-118.8062;34.145,-118.805;35,-119;34.15,-118.79";
  await page.goto(
    "/dashboard/?mode=2d&duration=1&expand=0&ignitions=" + starts + "&breaks=34.145,-118.805,250",
  );
  const result = inspector(page);
  await expect(result.getByText("Canadian FWI")).toBeHidden();
  const warning = result.getByRole("status").filter({ hasText: "starts used" });
  await expect(warning).toBeVisible();
  await expect(warning).toContainText("2 of 5 starts used");
  await expect(warning).toContainText("1 outside grid · 1 nonburnable · 1 duplicate");
  await expect(warning).toContainText("Automatic expansion is off");
  await button(page, "Review settings").click();
  const input = page.getByRole("textbox", { name: "Additional ignitions" });
  await expect(input).toHaveValue(starts.replaceAll(";", "\n"));
  await input.fill(Array(129).fill("34.15,-118.79").join("\n"));
  await expect(page.getByText("Enter up to 128 locations.")).toBeVisible();
  await expect(button(page, "Apply settings")).toBeDisabled();
  await input.fill("34.15,-118.79");
  await button(page, "Apply settings").click();
  await expect(warning).toHaveCount(0);
  await result.getByRole("button", { name: /Details/ }).click();
  await expect(result).toContainText("2 starts used");
  await expect(result).toContainText("cells treated");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("satellite observations distinguish acquisition, posting and processing time", async ({ page }) => {
  const current = {
    hour: 0,
    timestamp: "2025-01-07T22:00:00Z",
    temperature_c: 18,
    humidity_pct: 32,
    precipitation_mm_hr: 0,
    wind_speed_ms: 3.2,
    wind_direction_deg: 180,
  };
  await page.route("**/api/v1/live/point-weather/**", (route) =>
    route.fulfill({
      json: { status: "live", source: "Open-Meteo", observed_at: current.timestamp, timeline: [current] },
    }),
  );
  await page.route("**/api/v1/environment/nearby?*", (route) => {
    const q = new URL(route.request().url()).searchParams;
    const held = ["60", "300", "900"].includes(q.get("satellite_processing_seconds") ?? "");
    return route.fulfill({
      json: {
        as_of: "2025-01-07T22:05:00Z",
        environment: {},
        mode: "live",
        sources: [
          {
            id: "goes",
            name: "GOES-18 ABI",
            count: held ? 0 : 1,
            status: held ? "empty" : "available",
            url: "https://noaa-goes18.s3.amazonaws.com/",
            detail: held ? "No eligible scan" : "Single scan",
          },
        ],
        observations: held
          ? []
          : [
              {
                site: "G18 ABI",
                source: "goes",
                distance_km: 4,
                observed_at: "2025-01-07T22:03:54.500000+00:00",
                available_at: "2025-01-07T22:04:19.378000+00:00",
                values: { frp_mw: 48 },
              },
            ],
      },
    });
  });
  await page.goto("/dashboard/?view=hazards&live=1");
  const card = page.locator(".hz-evidence");
  await card.locator("summary").first().click();
  await card.getByText("GOES-18 ABI", { exact: false }).click();
  await expect(card.locator(".hz-clock")).toContainText("Scan ended 2025-01-07 22:03:54.500Z");
  await expect(card.locator(".hz-clock")).toContainText("Cloud posting 2025-01-07 22:04:19.378Z · +24.9 s");
  const reserve = card.getByLabel(/Processing time/);
  for (const seconds of ["60", "300", "900"]) {
    await reserve.selectOption(seconds);
    await expect(card).toContainText("No eligible scan");
    await expect(card.locator(".hz-clock")).toHaveCount(0);
    await reserve.selectOption("0");
    await expect(card.locator(".hz-clock")).toHaveCount(1);
  }
});

import { expect, test, type Page } from "@playwright/test";

const field = (page: Page) => page.getByRole("region", { name: "Field observations" });
const show = (page: Page) => page.getByRole("button", { name: "Field observations", exact: true }).click();

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(/^https?:\/\//, (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== baseURL) return route.abort();
    if (url.pathname.startsWith("/api/v1/live/") || url.searchParams.get("live") === "true")
      return route.fulfill({
        json: {
          mode: "live",
          latitude: 34.14,
          longitude: -118.8,
          radius_km: 75,
          as_of: new Date().toISOString(),
          sources: [
            {
              id: "raws",
              name: "NWS RAWS",
              status: "unavailable",
              url: "https://api.weather.gov/stations?state=CA",
              max_age_hours: 3,
              count: 0,
              matching: 0,
            },
          ],
          observations: [],
        },
      });
    return route.continue();
  });
});
test.afterEach(async ({ page }) => expect(await page.pageErrors()).toEqual([]));

test("field evidence separates archived RAWS and VIIRS from a live outage", async ({ page }) => {
  await page.goto("/dashboard/?view=evidence&units=metric");
  await show(page);
  await expect(field(page)).toContainText("Ages at capture time");
  const desk = field(page);
  await expect(desk.getByRole("img", { name: "Nearby station and satellite map" })).toBeVisible();
  await expect(desk.locator(".fo-detail")).toContainText("RAWS");
  const marker = desk.locator(".fo-marker").last();
  const markerName = (await marker.locator("title").textContent())!.split(" · ")[0];
  await marker.click();
  await expect(desk.locator(".fo-detail")).toContainText(markerName);
  await desk.getByRole("button", { name: /VIIRS ·/ }).click();
  await expect(desk.locator(".fo-detail")).toContainText("Fire radiative power");
  await expect(desk.locator(".fo-detail")).toContainText("confidence");
  await desk.getByText("Feed status & sources").click();
  await expect(desk.getByRole("link", { name: /FIRMS · NOAA-21/ })).toHaveAttribute(
    "href",
    /^https:\/\/firms\.modaps/,
  );
  await desk.getByRole("button", { name: "Live feeds" }).click();
  await expect(desk).toContainText("NWS RAWS · unavailable");
  await expect(desk.locator(".fo-marker")).toHaveCount(0);
  await expect(desk).not.toContainText("Historical snapshot");
  await desk.getByRole("button", { name: "Archive" }).click();
  await expect(desk.locator(".fo-detail")).toContainText("RAWS");
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  test("mountain stations support radius changes and local units", async ({ page }) => {
    await page.goto("/dashboard/?view=evidence&lat=39.2&lon=-120.2&units=us");
    await show(page);
    const desk = field(page);
    await desk.getByLabel("Observation radius").selectOption("50");
    await desk
      .getByRole("button", { name: /SNOTEL/ })
      .first()
      .tap();
    await expect(desk.locator(".fo-detail")).toContainText("NRCS");
    await expect(desk.locator(".fo-detail")).toContainText("°F");
    await expect(desk.locator(".fo-detail")).toContainText("ft");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });
});

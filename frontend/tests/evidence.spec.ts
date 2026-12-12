import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

test.beforeEach(async ({page, baseURL}) => {
  await page.route(/^https?:\/\//, route => new URL(route.request().url()).origin === baseURL ?
    route.continue() : route.abort());
});
test.afterEach(async ({page}) => expect(await page.pageErrors()).toEqual([]));

test("review paired scores and export the time-matched footprints and edge mask", async ({page}) => {
  await page.goto("/dashboard/?view=evidence");
  await button(page, "Scores for 2026-03").click();
  await expect(page.getByText("2026-03", {exact:true})).toBeVisible();
  const review = page.getByRole("table", {name:"Review status"});
  await expect(review.getByText("Hold", {exact:true})).toHaveCount(3);
  await expect(review.getByText("Independent test needed")).toBeVisible();
  await button(page,"Fire progression").click();
  await page.getByLabel("Progression fire").selectOption({index:1});
  await page.getByLabel("Comparison model").selectOption("terrain");
  await page.getByRole("slider", {name:"Perimeter update"}).fill("2");
  await expect(page.locator(".ev-numbers")).toContainText("37.1%");
  await page.getByLabel("Show edge uncertainty").check();
  await expect(page.getByText(/Excluding those cells/)).toBeVisible();
  await expect(page.locator('.ev-pair path[fill="#ffe68f"]')).toHaveCount(2);
  const pending = page.waitForEvent("download");
  await button(page, "Save GeoJSON").click();
  const file = await pending;
  expect(file.suggestedFilename()).toContain("woolsey_fire_2018");
  const saved = JSON.parse(readFileSync(await file.path(), "utf8"));
  expect(saved.type).toBe("FeatureCollection");
  expect(saved.features.filter((item: GeoJSON.Feature) => item.properties?.model === "mapping_band")).toHaveLength(3);
});

test("evidence fits a small phone and identifies archived data", async ({page}) => {
  await page.setViewportSize({width:320,height:760});
  await page.goto("/dashboard/?view=evidence");
  for (const [section, text] of [["Overview","Model review"],["Fire progression","Save GeoJSON"],
    ["Discovery","Discovery calibration"],["Weather","Wind and rain correction trial"],
    ["Field observations","Live feeds"],["Data health","Data health · 75 km"]]) {
    await button(page,section).click();
    await expect(page.getByText(text,{exact:true}).first()).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth), section).toBeLessThanOrEqual(320);
  }
  await expect(page.getByLabel("Data health source")).toHaveValue("archive");
  await expect(page.getByRole("table",{name:"Source status and observation ages"})).toBeVisible();
});

test("experimental spread settings are opt-in and survive a reload", async ({page}) => {
  await page.goto("/dashboard/?view=workstation&mode=2d&scenario=baseline&month=10&hour=2");
  const controls = ["Update live and dead fuel moisture","Adjust winds for terrain",
    "Use distance-based ember travel","Adapt cell size to the fire","Reuse unchanged portions of a run"];
  await button(page,"Edit model").click();
  await page.getByLabel("Ember spotting").check();
  for (const label of controls) {
    await expect(page.getByLabel(label)).not.toBeChecked();
    await page.getByLabel(label).check();
  }
  await button(page,"Apply settings").click();
  await expect(page).toHaveURL(/adaptive_resolution=1/);
  await page.reload();
  await button(page,"Edit model").click();
  for (const label of controls) await expect(page.getByLabel(label)).toBeChecked();
});

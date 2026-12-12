import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { getJson, postJson, type HazardField, type SnapshotPoint, type SpotFire } from "./api";

export const scenarios = {
  santa_ana: "Santa Ana winds",
  baseline: "Baseline · 1991–2020",
  diablo_wind: "Diablo winds",
  atmospheric_river: "Atmospheric river",
  heat_dome: "Heat dome",
  marine_layer: "Coastal marine layer",
  ssp2_45_2050: "SSP2-4.5 · 2050",
  ssp5_85_2050: "SSP5-8.5 · 2050",
  ssp5_85_2100: "SSP5-8.5 · 2100",
};
export const events = {
  camp_fire_2018: "2018 Camp Fire",
  woolsey_fire_2018: "2018 Woolsey Fire",
  august_complex_2020: "2020 August Complex",
  atmospheric_river_2023: "2023 Atmospheric River",
};
export const ensemble = { min: 5, max: 1024, default: 48 } as const;
export const models = { mc: "Monte Carlo", "2d": "2D terrain", elliptical: "Rothermel ellipse" };
export type Scene = "simulation" | "live" | "replay";
export type Scenario = keyof typeof scenarios;
export type EventId = keyof typeof events;
export type Model = keyof typeof models;
export type Point = { lat: number; lon: number; name?: string };
type GridPoint = { latitude: number; longitude: number };
type FuelBreak = GridPoint & { radius_m: number };
export type Settings = {
  model: Model;
  duration: number;
  members: number;
  dryDays: number;
  moisture: number;
  spotting: boolean;
  autoExpand: boolean;
  dynamic_moisture: boolean;
  terrain_wind: boolean;
  physical_spotting: boolean;
  adaptive_resolution: boolean;
  incremental: boolean;
  additionalIgnitions: GridPoint[];
  fuelBreaks: FuelBreak[];
  landscape: boolean;
  seed: number;
};
export type Hour = {
  hour: number;
  timestamp: string;
  temperature_c: number;
  humidity_pct: number;
  wind_speed_ms: number;
  wind_direction_deg: number;
  vpd_kpa: number;
  precipitation_mm_hr: number;
  uv_index?: number | null;
  days_since_rain?: number;
  ffmc?: number;
  dmc?: number;
  dc?: number;
  critical_fire_weather?: boolean;
  fwi: number;
  fosberg_ffwi: number;
  risk_level?: string;
  risk_score?: number;
  flame_length_m?: number;
};
export type Timeline = {
  timeline: Hour[];
  status?: string;
  source?: string;
  name?: string;
  date?: string;
  location?: {
    latitude: number;
    longitude: number;
    elevation_m?: number;
    climate_zone?: string;
    slope_deg?: number;
  };
  documented_outcome?: { total_acres?: number; cause?: string };
  observed_at?: string;
  fetched_at?: string;
  outlook_7d?: { date: string; temp_max_c: number; fwi: number; precip_mm: number }[];
};
export type Snapshot = {
  status: string;
  source: string;
  timestamp: string;
  points: SnapshotPoint[];
  hazard_fields?: HazardField[];
  hazard_engine?: "rust-rayon" | "python" | "unavailable";
  hazard_compute_ms?: number | null;
};
export type Perimeter = {
  status: string;
  date: string | null;
  source: string;
  source_url: string;
  geojson: GeoJSON.FeatureCollection;
};
export type Alerts = {
  status: string;
  fetched_at?: string;
  alerts: {
    event: string;
    issuer: string;
    headline: string;
    area_desc: string;
    expires: string;
    url: string;
  }[];
};
export type AQ = {
  status: string;
  observed_at?: string;
  source: string;
  us_aqi: number | null;
  category: string | null;
  pm2_5_ug_m3: number | null;
};
export type Comparisons = {
  comparisons: {
    scenario: Scenario;
    label: string;
    temperature_c: number;
    humidity_pct: number;
    fwi: number;
  }[];
};
export type Elevation = { profile: { elevation_m: number; distance_km: number }[] };
export type Spread = {
  engine?: string;
  compute_time_ms?: number;
  ensemble_members?: number;
  grid_dimension?: number;
  cell_size_m?: number;
  burned_area_acres?: number;
  spread_area_acres?: number;
  perimeter_geojson?: GeoJSON.Feature;
  isochrones?: { hour: number; geojson: GeoJSON.Feature; burned_acres: number; boundary_reached?: boolean }[];
  physics?: {
    dynamic_moisture: boolean;
    terrain_wind: boolean;
    physical_spotting: boolean;
    moisture_history: {hour: number; dead_pct: number; live_pct: number}[];
    spots_outside_grid: number;
  };
  grid_status?: {
    adaptive_resolution?: boolean;
    resolution_change?: string;
    reused_cells?: number;
    resumed_from_hour?: number | null;
    expanded: boolean;
    boundary_reached: boolean;
    final_radius_cells: number;
    first_boundary_hour: number | null;
    stop_reason: string;
    initial_radius_cells: number;
    initial_boundary_hour: number | null;
    max_radius_cells: number;
    at_cap: boolean;
    auto_expand: boolean;
    ignitions_used: number;
    ignitions_outside_grid: number;
    ignitions_nonburnable: number;
    ignitions_duplicate: number;
    treated_cells: number;
  };
  spot_fires?: SpotFire[];
  probability_contours_geojson?: Record<string, GeoJSON.Feature>;
  burned_area_acres_stats?: { p10: number; p50_median: number; p90: number };
  burned_area_acres_histogram?: { lower_acres: number; upper_acres: number; count: number }[];
  landscape?: {
    ignition_burnable?: boolean;
    status: string;
    elevation_coverage_pct: number;
    fuel_coverage_pct: number;
    elevation_source?: string;
    fuel_source?: string;
    ignition_elevation_m?: number;
    dominant_vegetation?: string;
  };
};

export function useFeed<T>(endpoint: string | null, live = false) {
  return useQuery({
    queryKey: [endpoint],
    queryFn: ({ signal }) => getJson<T>("/api/v1/" + endpoint, signal),
    enabled: !!endpoint,
    staleTime: live ? 120_000 : Infinity,
    refetchInterval: live ? 300_000 : false,
  });
}

export const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
export const round = (v: number, digits = 1) => v.toLocaleString("en-US", { maximumFractionDigits: digits });
export const temp = (v: number, us: boolean) => round(us ? v * 1.8 + 32 : v) + (us ? "°F" : "°C");
export const speed = (v: number, us: boolean) => round(us ? v * 2.23694 : v) + (us ? " mph" : " m/s");
export const rain = (v: number, us: boolean) => round(us ? v / 25.4 : v, us ? 2 : 1) + (us ? " in" : " mm");
export const elevation = (v: number, us: boolean) => round(us ? v * 3.28084 : v, 0) + (us ? " ft" : " m");
export const area = (v: number, us: boolean) =>
  round(us ? v : v * 0.404685642, v < 10 ? 1 : 0) + (us ? " ac" : " ha");
export const cardinal = (d: number) => ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(d / 45) % 8];
export function clock(stamp: string, date = false) {
  if (!stamp || !Number.isFinite(Date.parse(stamp))) return "—";
  const zoned = /(Z|[+-]\d\d:\d\d)$/.test(stamp);
  return new Date(zoned ? stamp : stamp + "Z").toLocaleString("en-US", {
    timeZone: zoned ? "America/Los_Angeles" : "UTC",
    hour: "numeric",
    minute: "2-digit",
    ...(date && { month: "short", day: "numeric" }),
  });
}

// One parser for the settings dialog and shared links. Reject a malformed list as a whole.
export function parseGridInputs(ignitions: string, breaks: string) {
  const additionalIgnitions: GridPoint[] = [];
  const fuelBreaks: FuelBreak[] = [];
  function parse(raw: string, treatment: boolean) {
    const limit = treatment ? 32 : 128;
    const lines = raw.split(/[;\n]/);
    for (const [i, line] of lines.entries()) {
      if (!line.trim()) continue;
      if ((treatment ? fuelBreaks : additionalIgnitions).length >= limit) {
        return `Enter up to ${limit} locations.`;
      }
      const fields = line.split(",").map((s) => s.trim());
      if (
        fields.length !== (treatment ? 3 : 2) ||
        fields.some((f) => !/^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?$/i.test(f))
      ) {
        return `Row ${i + 1} needs ${treatment ? "three" : "two"} comma-separated numbers.`;
      }
      const [latitude, longitude, radius_m] = fields.map(Number);
      if (latitude < 32 || latitude > 42.2 || longitude < -125 || longitude > -113.8) {
        return `Row ${i + 1} is outside the California map. Use negative longitude.`;
      }
      if (treatment) {
        if (radius_m <= 0 || radius_m > 5000) return `Row ${i + 1} needs a radius above 0 and up to 5,000 m.`;
        fuelBreaks.push({ latitude, longitude, radius_m });
      } else {
        additionalIgnitions.push({ latitude, longitude });
      }
    }
    return "";
  }
  const ignitionError = parse(ignitions, false);
  const breakError = parse(breaks, true);
  return {
    ignitionError,
    breakError,
    additionalIgnitions: ignitionError ? [] : additionalIgnitions,
    fuelBreaks: breakError ? [] : fuelBreaks,
  };
}

export function gridRows(points: (GridPoint | FuelBreak)[], separator = "\n") {
  return points
    .map((p) => [p.latitude, p.longitude, ...("radius_m" in p ? [p.radius_m] : [])].join(","))
    .join(separator);
}

export function gridUrlParams(settings: Settings) {
  const params: Record<string, string> = {};
  for (const key of ["dynamic_moisture","terrain_wind","physical_spotting","adaptive_resolution","incremental"] as const) {
    if (settings[key]) params[key] = "1";
  }
  if (!settings.autoExpand) params.expand = "0";
  if (settings.additionalIgnitions.length) params.ignitions = gridRows(settings.additionalIgnitions, ";");
  if (settings.fuelBreaks.length) params.breaks = gridRows(settings.fuelBreaks, ";");
  return params;
}

function preferredUnits() {
  try {
    return localStorage.getItem("ca-units") === "us";
  } catch {
    return false;
  }
}

export function fromUrl(search = location.search) {
  const p = new URLSearchParams(search);
  const { additionalIgnitions, fuelBreaks, ignitionError, breakError } = parseGridInputs(
    p.get("ignitions") ?? "",
    p.get("breaks") ?? "",
  );
  function num(k: string, d: number, lo: number, hi: number) {
    const n = Number(p.get(k));
    return p.has(k) && Number.isFinite(n) && n >= lo && n <= hi ? n : d;
  }
  function choice<K extends string>(k: string, allowed: Record<K, string>, fallback: K): K {
    const v = p.get(k);
    return v && Object.hasOwn(allowed, v) ? (v as K) : fallback;
  }
  const requestedMembers = Number(p.get("members"));
  const invalidMembers =
    p.has("members") &&
    (!Number.isInteger(requestedMembers) || requestedMembers < ensemble.min || requestedMembers > ensemble.max);
  const scenario = choice<Scenario>("scenario", scenarios, "santa_ana");
  const compare = choice<Scenario>("compare", scenarios, "baseline");
  const scene: Scene = p.has("replay") ? "replay" : p.get("live") === "1" ? "live" : "simulation";
  return {
    point: { lat: num("lat", 34.1408, 32, 42.2), lon: num("lon", -118.8062, -125, -113.8) } as Point,
    scene,
    event: choice<EventId>("replay", events, "camp_fire_2018"),
    scenario,
    month: Math.round(num("month", 10, 1, 12)),
    hour: Math.round(num("hour", scene === "replay" ? 4 : 0, 0, 24)),
    compare: p.has("compare") && scene === "simulation" && compare !== scenario ? compare : null,
    imperial: p.has("units") ? p.get("units") === "us" : preferredUnits(),
    linkWarning: [
      invalidMembers && "Invalid ensemble size. Using " + ensemble.default + " members.",
      ignitionError && "Additional ignitions omitted. " + ignitionError,
      breakError && "Fuel breaks omitted. " + breakError,
    ].filter(Boolean).join(" "),
    settings: {
      model: choice<Model>("mode", models, "mc"),
      duration: Math.round(num("duration", 6, 1, 24)),
      members: invalidMembers || !p.has("members") ? ensemble.default : requestedMembers,
      dryDays: Math.round(num("dry", 35, 0, 365)),
      seed: Math.round(num("seed", 42, 0, 999999)),
      moisture: num("fuel", 5.5, 2, 30),
      spotting: p.get("spot") !== "0",
      autoExpand: p.get("expand") !== "0",
      dynamic_moisture: p.get("dynamic_moisture") === "1",
      terrain_wind: p.get("terrain_wind") === "1",
      physical_spotting: p.get("physical_spotting") === "1",
      adaptive_resolution: p.get("adaptive_resolution") === "1",
      incremental: p.get("incremental") === "1",
      additionalIgnitions,
      fuelBreaks,
      landscape: p.get("terrain") === "1",
    } satisfies Settings,
  };
}

export function spreadRequest(
  point: Point,
  data: Timeline | undefined,
  scene: Scene,
  index: number,
  settings: Settings,
) {
  const replay = scene === "replay";
  const model = replay ? "2d" : settings.model;
  const at = data?.timeline[replay ? 0 : index];
  const hours = replay ? (data?.timeline.length ?? 1) - 1 : settings.duration;
  const schedule =
    model === "2d"
      ? data?.timeline.slice(replay ? 0 : index, replay ? undefined : index + hours).map((h, hour) => ({
          hour,
          temperature: h.temperature_c,
          humidity: h.humidity_pct,
          precipitation: h.precipitation_mm_hr,
          wind_speed: h.wind_speed_ms,
          wind_direction: h.wind_direction_deg,
        }))
      : undefined;
  const payload = at && {
    ignition_latitude: point.lat,
    ignition_longitude: point.lon,
    precipitation: at.precipitation_mm_hr,
    temperature: at.temperature_c,
    humidity: at.humidity_pct,
    wind_speed: at.wind_speed_ms,
    wind_direction: at.wind_direction_deg,
    time_hours: hours,
    ...(model === "elliptical"
      ? {
          ignition_elevation: data?.location?.elevation_m,
          month: Number(at.timestamp.slice(5, 7)),
          uv_index: at.uv_index ?? undefined,
          days_since_rain: at.days_since_rain ?? (scene === "simulation" ? settings.dryDays : undefined),
        }
      : { use_landscape: settings.landscape, landscape_year: replay ? 2016 : 2025 }),
    ...(model === "mc" && {
      seed: settings.seed,
      n_members: settings.members,
      cell_size_m: 150,
      grid_radius_cells: 28,
      auto_expand: settings.autoExpand,
    }),
    ...(model === "2d" && {
      cell_size_m: 120,
      grid_radius_cells: 32,
      fuel_moisture_pct: settings.moisture,
      enable_spotting: settings.spotting,
      dynamic_moisture: settings.dynamic_moisture,
      terrain_wind: settings.terrain_wind,
      physical_spotting: settings.spotting && settings.physical_spotting,
      adaptive_resolution: settings.adaptive_resolution,
      incremental: settings.incremental,
      auto_expand: settings.autoExpand,
      additional_ignitions: settings.additionalIgnitions,
      fuel_breaks: settings.fuelBreaks,
      diurnal_coupling: false,
      wind_schedule: schedule,
    }),
  };
  const endpoint = { mc: "monte-carlo", "2d": "spread-2d", elliptical: "spread-immediate" }[model];
  return { endpoint, payload };
}

export function useSpread(
  point: Point,
  data: Timeline | undefined,
  scene: Scene,
  index: number,
  settings: Settings,
  enabled: boolean,
) {
  const { endpoint, payload } = spreadRequest(point, data, scene, index, settings);
  // Start expensive requests after scrubbing settles. Always key results by the full input.
  const body = JSON.stringify(payload);
  const [settled, setSettled] = useState(body);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(body), 220);
    return () => clearTimeout(timer);
  }, [body]);
  return useQuery({
    queryKey: ["spread", endpoint, body],
    queryFn: ({ signal }) => postJson<Spread>("/api/v1/fire-risk/" + endpoint, payload!, signal),
    enabled: enabled && !!payload && payload.time_hours > 0 && body === settled,
    staleTime: Infinity,
  });
}

export function fireLayers(spread: Spread | undefined, elapsed?: number) {
  if (!spread || elapsed === 0) return [];
  const contours = spread.probability_contours_geojson;
  if (contours)
    return [
      { id: "p10", data: contours.p10_outer, fill: "#fce685", stroke: "#ffed9c", opacity: 0.2 },
      { id: "p50", data: contours.p50_median, fill: "#ff9632", stroke: "#ffa242", opacity: 0.35 },
      { id: "p90", data: contours.p90_core, fill: "#ff4736", stroke: "#ff6350", opacity: 0.64 },
    ].filter((layer) => layer.data?.geometry);
  const rings = spread.isochrones?.filter((h) => elapsed === undefined || h.hour <= elapsed);
  if (rings?.length)
    return [...rings]
      .reverse()
      .map((ring, i) => ({
        id: "2d-iso-" + ring.hour,
        data: ring.geojson,
        fill: "#ff5727",
        stroke: i ? "#ffcc86" : "#ff733b",
        opacity: i ? 0.04 : 0.43,
      }))
      .filter((layer) => layer.data?.geometry);
  if (elapsed !== undefined || !spread.perimeter_geojson?.geometry) return [];
  return [{ id: "ell", data: spread.perimeter_geojson, fill: "#ff692a", stroke: "#ffb675", opacity: 0.46 }];
}

// Parse a bounded file into fresh typed values. Never pass a file's URL, free-form
// request, GeoJSON or control objects to a renderer or to fetch.
import { events, fromUrl, models, scenarios, spreadRequest, type Hour, type Timeline } from "./observatory";

export const studyFormat = "california-observatory-study/1";
const maxFileBytes = 16 * 1024 * 1024;
type Row = Record<string, unknown>;

function requireValue(ok: unknown): asserts ok {
  if (!ok) throw new Error("Invalid study");
}

function row(value: unknown): Row {
  requireValue(value && typeof value === "object" && !Array.isArray(value));
  return value as Row;
}

function text(value: unknown, max = 160) {
  requireValue(
    typeof value === "string" &&
      value.length > 0 &&
      value.length <= max &&
      !/[\u0000-\u001f\u202a-\u202e\u2066-\u2069]/.test(value),
  );
  return value;
}

function number(value: unknown, lo = 0, hi = 1e9) {
  requireValue(typeof value === "number" && Number.isFinite(value) && value >= lo && value <= hi);
  return value;
}

function timestamp(value: unknown) {
  const stamp = text(value, 48);
  requireValue(
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/.test(stamp) &&
      Number.isFinite(Date.parse(stamp)),
  );
  return stamp;
}

// Walk only the shape produced by trusted controls, even for deeply nested JSON.
function matches(value: unknown, expected: unknown): boolean {
  if (expected === null || typeof expected !== "object") return value === expected;
  if (!value || typeof value !== "object" || Array.isArray(value) !== Array.isArray(expected)) return false;
  return (
    Object.keys(value).length === Object.keys(expected).length &&
    Object.entries(expected).every(([k, v]) => Object.hasOwn(value, k) && matches((value as Row)[k], v))
  );
}

function weatherHour(value: unknown, index: number): Hour {
  const h = row(value);
  requireValue(h.hour === index);
  return {
    hour: index,
    timestamp: timestamp(h.timestamp),
    temperature_c: number(h.temperature_c, -100, 100),
    humidity_pct: number(h.humidity_pct, 0, 100),
    wind_speed_ms: number(h.wind_speed_ms, 0, 200),
    wind_direction_deg: number(h.wind_direction_deg, 0, 360),
    precipitation_mm_hr: number(h.precipitation_mm_hr, 0, 5000),
    vpd_kpa: number(h.vpd_kpa, 0, 150),
    fwi: number(h.fwi),
    fosberg_ffwi: number(h.fosberg_ffwi),
    uv_index: h.uv_index == null ? undefined : number(h.uv_index, 0, 100),
    days_since_rain: h.days_since_rain == null ? undefined : number(h.days_since_rain, 0, 10000),
    flame_length_m: h.flame_length_m == null ? undefined : number(h.flame_length_m),
  };
}

function hazardLevels(value: unknown, hour: Hour) {
  const entry = row(value);
  requireValue(timestamp(entry.timestamp) === hour.timestamp);
  const hazards = Object.entries(row(entry.hazards));
  requireValue(hazards.length > 0 && hazards.length <= 32);
  return hazards.map(([name, indicator]) => {
    const level = text(row(indicator).level, 24);
    requireValue(
      /^[a-z_]{1,48}$/.test(name) && ["unavailable", "low", "elevated", "high", "extreme"].includes(level),
    );
    return { name, level };
  });
}

function parseStudy(input: unknown) {
  const file = row(input),
    units = row(file.units);
  requireValue(file.format === studyFormat && units.weather === "metric" && units.area === "acres");
  const run = row(file.run),
    weather = row(file.weather),
    point = row(file.point);
  const lat = number(point.lat, 32, 42.2),
    lon = number(point.lon, -125, -113.8);
  const params = new URLSearchParams(text(run.query, 24000));
  requireValue([...params.keys()].length <= 32 && new Set(params.keys()).size === params.size);
  const query = fromUrl(params.toString());
  const { settings, scene, hour: index } = query;
  const replay = scene === "replay",
    wet = replay && query.event === "atmospheric_river_2023";
  requireValue(!query.linkWarning && scene === run.scene && index === file.hour_index);
  requireValue(params.get("hour") === String(index));
  requireValue(
    Number(params.get("lat")) === query.point.lat && Number(params.get("lon")) === query.point.lon,
  );
  for (const [key, value] of Object.entries({
    seed: settings.seed,
    members: settings.members,
    duration: settings.duration,
    dry: settings.dryDays,
    fuel: settings.moisture,
  })) {
    requireValue(params.has(key) && Number(params.get(key)) === value);
  }
  requireValue(params.get("scenario") === query.scenario && Number(params.get("month")) === query.month);
  requireValue(params.get("mode") === settings.model && Number.isInteger(settings.seed));
  requireValue(!params.has("compare") || params.get("compare") === query.compare);
  requireValue(!params.has("live") || (params.get("live") === "1" && scene === "live"));
  if (scene === "simulation")
    requireValue(weather.scenario === query.scenario && weather.seed === settings.seed);
  if (replay) requireValue(query.event === params.get("replay") && weather.event_id === query.event);
  else requireValue(lat === query.point.lat && lon === query.point.lon);
  requireValue(weather.status === { simulation: "simulated", replay: "historical", live: "live" }[scene]);
  requireValue(
    Array.isArray(weather.timeline) && weather.timeline.length >= 2 && weather.timeline.length <= 25,
  );
  const hours = weather.timeline.map(weatherHour);
  requireValue(
    hours.every((h, i) => !i || Date.parse(h.timestamp) - Date.parse(hours[i - 1].timestamp) === 3600000),
  );
  const at = hours[index];
  requireValue(
    at &&
      run.valid === at.timestamp &&
      run.temp === at.temperature_c &&
      run.wind === at.wind_speed_ms &&
      run.humidity === at.humidity_pct &&
      run.rain === at.precipitation_mm_hr &&
      run.fwi === at.fwi,
  );
  const timeline: Timeline = { timeline: hours };
  if (weather.location != null) {
    const site = row(weather.location);
    requireValue(site.latitude === lat && site.longitude === lon);
    timeline.location = {
      latitude: lat,
      longitude: lon,
      elevation_m: site.elevation_m == null ? undefined : number(site.elevation_m, -500, 9000),
    };
  }
  const model = wet ? null : replay ? "2d" : settings.model;
  const supplied = row(file.settings);
  // 3.0 files predate these five optional switches. Their legacy behavior was off.
  const normalized = {
    dynamic_moisture: false,
    terrain_wind: false,
    physical_spotting: false,
    adaptive_resolution: false,
    incremental: false,
    ...supplied,
  };
  requireValue(matches(normalized, { ...settings, model }));
  const duration = replay ? hours.length - 1 : settings.duration;
  const elapsed = number(run.hours, 0, duration);
  requireValue(
    Number.isInteger(elapsed) &&
      elapsed === (replay ? index : model === "2d" ? Number(params.get("elapsed")) : duration),
  );
  const request = wet ? null : spreadRequest({ lat, lon }, timeline, scene, index, settings);
  if (file.spread_request !== undefined) {
    requireValue(matches(file.spread_request, JSON.parse(JSON.stringify(request))));
  }
  const spread = wet ? null : row(file.spread);
  const stats = spread?.burned_area_acres_stats == null ? null : row(spread.burned_area_acres_stats);
  const acres = wet ? null : number(run.area);
  requireValue(
    typeof run.clipped === "boolean" && (wet ? run.area === null && file.spread === null : !!spread),
  );
  if (spread) {
    const grid = spread.grid_status == null ? null : row(spread.grid_status);
    requireValue(run.clipped === (grid?.boundary_reached ?? false));
    if (model === "2d") {
      const rings = spread.isochrones;
      requireValue(Array.isArray(rings) && rings.length === duration);
      requireValue(rings.every((item, i) => row(item).hour === i + 1 && number(row(item).burned_acres) >= 0));
      requireValue(acres === (elapsed === 0 ? 0 : row(rings[elapsed - 1]).burned_acres));
    } else if (model === "mc") {
      requireValue(
        stats && acres === number(stats.p50_median) && spread.ensemble_members === settings.members,
      );
      requireValue(number(stats.p10) <= acres && number(stats.p90) >= acres);
    } else {
      requireValue(acres === number(spread.spread_area_acres));
    }
  }
  const hourly = row(row(file.hazards).result).hourly;
  requireValue(Array.isArray(hourly) && hourly.length === hours.length);
  const controls = new URLSearchParams();
  // Never interpret file content as a navigation target or pass unknown query keys.
  for (const key of [
    "lat",
    "lon",
    "scenario",
    "month",
    "hour",
    "mode",
    "duration",
    "members",
    "fuel",
    "dry",
    "seed",
    "terrain",
    "spot",
    "expand",
    "ignitions",
    "breaks",
    "live",
    "replay",
    "compare",
    "elapsed",
    "dynamic_moisture",
    "terrain_wind",
    "physical_spotting",
    "adaptive_resolution",
    "incremental",
  ]) {
    if (params.has(key)) controls.set(key, params.get(key)!);
  }
  return {
    controls: controls.toString(),
    settings,
    scene,
    index,
    model,
    duration,
    elapsed,
    lat,
    lon,
    captured: timestamp(run.captured),
    version: run.version == null ? undefined : text(run.version, 32),
    title: replay
      ? events[query.event]
      : scene === "live"
        ? "Archived live weather"
        : scenarios[query.scenario],
    modelName: model ? models[model] : "Weather only",
    hours,
    request,
    hazards: hourly.map((entry, i) => hazardLevels(entry, hours[i])),
    acres,
    clipped: run.clipped,
    engine: spread?.engine == null ? undefined : text(spread.engine, 64),
    bounds: stats ? [number(stats.p10), number(stats.p90)] : null,
  };
}

export type Study = ReturnType<typeof parseStudy>;
export async function readStudy(file: File) {
  if (!file.size || file.size > maxFileBytes) throw new Error("Choose a nonempty study file up to 16 MiB.");
  try {
    return parseStudy(JSON.parse(await file.text()));
  } catch {
    throw new Error(
      "Invalid study. Choose an intact Observatory study JSON file with matching weather, settings and results.",
    );
  }
}

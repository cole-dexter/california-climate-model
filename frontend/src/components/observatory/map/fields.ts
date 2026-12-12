import { MercatorCoordinate } from "maplibre-gl";
import type { HazardField } from "@/lib/api";
import type { Snapshot } from "@/lib/observatory";
import boundaries from "./california.json";

export const state = boundaries[0] as GeoJSON.MultiPolygon;
export const counties = boundaries[1] as GeoJSON.MultiLineString;
export const bounds: [[number, number], [number, number]] = [
  [-124.6, 32.4],
  [-114, 42.1],
];
const [sw, ne] = bounds.map((b) => MercatorCoordinate.fromLngLat(b));
export const corners: [[number, number], [number, number], [number, number], [number, number]] = [
  [bounds[0][0], bounds[1][1]],
  bounds[1],
  [bounds[1][0], bounds[0][1]],
  bounds[0],
];

export const metrics = {
  temperature_c: "Temperature",
  wind_speed_ms: "Wind speed",
  humidity_pct: "Humidity",
  vpd_kpa: "Vapor pressure deficit",
  precipitation_mm_hr: "Precipitation",
  fosberg_ffwi: "Fosberg FFWI",
  hdw_index: "Surface HDW",
  heat_exposure_c: "Heat exposure",
  wet_bulb_c: "Wet bulb",
  wind_chill_c: "Wind chill",
  snow_depth_m: "Snow depth",
  soil_moisture_m3_m3: "Soil moisture",
  radar: "Latest radar",
  drought: "Drought intensity",
  off: "No overlay",
};
export type Metric = keyof typeof metrics;
export type GridMetric = Exclude<Metric, "off" | "radar" | "drought">;
export const isGrid = (key: Metric): key is GridMetric =>
  key !== "off" && key !== "radar" && key !== "drought";
export const liveOnly: Metric[] = ["snow_depth_m", "soil_moisture_m3_m3", "radar", "drought"];
export const groups = (live: boolean): Record<string, Metric[]> => ({
  Weather: ["temperature_c", "wind_speed_ms", "humidity_pct", "vpd_kpa", "precipitation_mm_hr"],
  "Fire weather": ["fosberg_ffwi", "hdw_index"],
  "Heat and cold": ["heat_exposure_c", "wet_bulb_c", "wind_chill_c"],
  ...(live ? { "Live layers": liveOnly } : {}),
});

export const hazardDescriptions: Record<HazardField, (us: boolean) => string> = {
  fosberg_ffwi: () =>
    "The Fosberg Fire Weather Index combines wind, humidity and temperature. Higher values favor rapid fire spread. The scale runs from 0 to 100.",
  hdw_index: () =>
    "Surface Hot-Dry-Windy multiplies the vapor pressure deficit by wind speed. Higher values mean stronger drying conditions. This estimate uses surface weather only.",
  heat_exposure_c: (us) =>
    `Between ${us ? "80 and 122°F" : "26.7 and 50°C"}, the map uses the warmer of air temperature and the heat index in shade. Elsewhere it shows air temperature. Direct sun and exertion can add heat stress.`,
  wet_bulb_c: (us) =>
    `Higher wet-bulb temperatures limit how much sweat can cool you. The Stull estimate assumes sea level, uses at least 5% humidity and is less reliable outside ${us ? "−4 to 122°F" : "−20 to 50°C"}.`,
  wind_chill_c: (us) =>
    `Wind chill estimates how cold exposed skin feels. Above ${us ? "50°F" : "10°C"} or in winds below ${us ? "3 mph" : "4.8 km/h"}, the map uses air temperature.`,
};
export const isHazard = (metric: Metric): metric is HazardField => Object.hasOwn(hazardDescriptions, metric);
export function hasHazard(snapshot: Snapshot, metric: HazardField) {
  return (
    snapshot.hazard_engine !== "unavailable" &&
    (!snapshot.hazard_fields || snapshot.hazard_fields.includes(metric))
  );
}
export const droughtColors = ["#ffff00", "#fcd37f", "#ffaa00", "#ff0000", "#730000"];
export const radarColors = [
  "#9098b4",
  "#4568a6",
  "#43d67e",
  "#0b840e",
  "#ffe200",
  "#f80000",
  "#ffeaff",
  "#a400f7",
];

type Scale = { range: [number, number]; colors: string[]; unit: string; us?: [string, number, number] };
const dry = ["#274689", "#10a8a9", "#e1db72", "#ff9450", "#ec3650"];
const wet = ["#bb6833", "#e6c162", "#6abcb0", "#1884b3", "#2b449e"];
const snow = ["#173348", "#327bbb", "#22cde8", "#a7faf4", "#fafaff"];
const degrees = { unit: "°C", us: ["°F", 1.8, 32] } satisfies Pick<Scale, "unit" | "us">;
export const scales: Record<GridMetric, Scale> = {
  temperature_c: {
    range: [-5, 45],
    colors: ["#414cb8", "#148bc0", "#20c2a4", "#dddf73", "#fa9345", "#ea424c"],
    ...degrees,
  },
  wind_speed_ms: {
    range: [0, 24],
    colors: ["#3b597e", "#338fb4", "#58dfc6", "#f6cb56", "#ff7588"],
    unit: "m/s",
    us: ["mph", 2.23694, 0],
  },
  vpd_kpa: { range: [0, 6], colors: dry, unit: "kPa" },
  humidity_pct: { range: [0, 100], colors: wet, unit: "%" },
  precipitation_mm_hr: { range: [0, 12], colors: snow, unit: "mm/h", us: ["in/h", 1 / 25.4, 0] },
  fosberg_ffwi: { range: [0, 100], colors: dry, unit: "FFWI" },
  hdw_index: {
    range: [0, 600],
    colors: ["#244578", "#7d54b0", "#d76292", "#ff9561", "#ffe07a"],
    unit: "hPa·m/s",
  },
  heat_exposure_c: {
    range: [0, 55],
    colors: ["#1b7098", "#24baac", "#ccdf82", "#ffb348", "#ff633e", "#b3226a"],
    ...degrees,
  },
  wet_bulb_c: {
    range: [-10, 35],
    colors: ["#414da2", "#149fc8", "#32c6a7", "#ded965", "#f9874c", "#c22b62"],
    ...degrees,
  },
  wind_chill_c: {
    range: [-25, 10],
    colors: ["#55279c", "#364fbd", "#2292da", "#59cdd9", "#cbe7dc"],
    ...degrees,
  },
  snow_depth_m: { range: [0, 2], colors: snow, unit: "m", us: ["in", 39.3701, 0] },
  soil_moisture_m3_m3: { range: [0, 0.5], colors: wet, unit: "m³/m³" },
};

export function legend(metric: GridMetric, imperial: boolean) {
  const {
    range: [min, max],
    colors,
    unit,
    us,
  } = scales[metric];
  const [label, scale, offset] = imperial && us ? us : [unit, 1, 0];
  const ticks = [min, (min + max) / 2, max].map((v) => {
    const value = Number((v * scale + offset).toFixed(unit === "°C" ? 1 : max * scale < 4 ? 2 : 0));
    if (isHazard(metric) && unit === "°C" && v === min) return "≤" + value;
    if (isHazard(metric) && metric !== "fosberg_ffwi" && v === max) return "≥" + value;
    return value;
  });
  return { colors, ticks, unit: label };
}

// Keep interpolation, clipping and the swipe divider in the same Mercator frame as MapLibre.
export const W = 224,
  H = 256;
const size = W * H;
export function pixel(lon: number, lat: number) {
  const pt = MercatorCoordinate.fromLngLat([lon, lat]);
  return [((pt.x - sw.x) * W) / (ne.x - sw.x), ((pt.y - ne.y) * H) / (sw.y - ne.y)];
}
export function canvas() {
  const c = document.createElement("canvas");
  c.width = W;
  c.height = H;
  return c;
}

let mask: Uint8ClampedArray;
function stateMask() {
  if (mask) return mask;
  const ctx = canvas().getContext("2d")!;
  ctx.beginPath();
  for (const shape of state.coordinates) {
    for (const ring of shape) {
      ring.forEach(([lon, lat], i) => {
        const [x, y] = pixel(lon, lat);
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      });
      ctx.closePath();
    }
  }
  ctx.fill("evenodd");
  mask = ctx.getImageData(0, 0, W, H).data;
  return mask;
}

export type Field = { image: HTMLCanvasElement | null; u: Float32Array; v: Float32Array; hasWind: boolean };
export function field(snapshot: Snapshot | undefined, metric: Metric, coarse: boolean): Field | null {
  if (!snapshot?.points?.length || snapshot.status === "unavailable") return null;
  const { points } = snapshot;
  // A failed hazard calculation should leave the underlying wind field usable.
  if (isHazard(metric) && !hasHazard(snapshot, metric)) metric = "off";
  const scale = isGrid(metric) ? scales[metric] : null;
  const sum = new Float32Array(size),
    weights = new Float32Array(size);
  const u = new Float32Array(size),
    v = new Float32Array(size),
    windWeights = new Float32Array(size);
  // Scatter each sample only to nearby pixels. Missing values never contribute zero readings.
  const radius = coarse ? 33 : 15;
  for (const p of points) {
    const [px, py] = pixel(p.lon, p.lat);
    const value = isGrid(metric) ? p[metric] : null;
    const validWind = Number.isFinite(p.wind_direction_deg) && Number.isFinite(p.wind_speed_ms);
    const angle = ((p.wind_direction_deg ?? 0) * Math.PI) / 180;
    const east = -Math.sin(angle) * p.wind_speed_ms,
      south = Math.cos(angle) * p.wind_speed_ms;
    for (let y = Math.max(0, Math.floor(py - radius)); y <= Math.min(H - 1, py + radius); y++) {
      for (let x = Math.max(0, Math.floor(px - radius)); x <= Math.min(W - 1, px + radius); x++) {
        const d2 = (x - px) ** 2 + (y - py) ** 2;
        if (d2 >= radius ** 2) continue;
        const idx = y * W + x;
        const wt = (1 - d2 / radius ** 2) ** 2 / (d2 + radius ** 2 * 0.03);
        if (value != null && Number.isFinite(value)) {
          sum[idx] += wt * value;
          weights[idx] += wt;
        }
        if (validWind) {
          u[idx] += wt * east;
          v[idx] += wt * south;
          windWeights[idx] += wt;
        }
      }
    }
  }
  const image = canvas(),
    ctx = image.getContext("2d")!;
  const bytes = ctx.createImageData(W, H);
  const clip = stateMask();
  const ramp = scale?.colors.map((hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))) ?? [];
  let hasWind = false,
    hasData = false;
  for (let i = 0; i < size; i++) {
    const alpha = clip[4 * i + 3];
    if (!alpha) {
      u[i] = v[i] = 0;
      continue;
    }
    if (windWeights[i]) {
      u[i] /= windWeights[i];
      v[i] /= windWeights[i];
      hasWind = true;
    }
    if (!weights[i] || !scale) continue;
    hasData = true;
    const [lo, hi] = scale.range;
    const t = Math.max(0, Math.min(1, (sum[i] / weights[i] - lo) / (hi - lo))) * (ramp.length - 1);
    const k = Math.min(ramp.length - 2, Math.floor(t));
    for (let j = 0; j < 3; j++) bytes.data[4 * i + j] = ramp[k][j] + (ramp[k + 1][j] - ramp[k][j]) * (t - k);
    bytes.data[4 * i + 3] = alpha;
  }
  ctx.putImageData(bytes, 0, 0);
  return { image: hasData ? image : null, u, v, hasWind };
}

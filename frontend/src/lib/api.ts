export interface Station {
  station_id: string;
  name: string;
  latitude: number;
  longitude: number;
  elevation: number;
  climate_zone: string;
}

export type HazardField = "fosberg_ffwi" | "hdw_index" | "heat_exposure_c" | "wet_bulb_c" | "wind_chill_c";

export interface SnapshotPoint extends Record<HazardField, number | null> {
  lat: number;
  lon: number;
  elevation_m: number;
  climate_zone: string;
  temperature_c: number;
  humidity_pct: number;
  wind_speed_ms: number;
  wind_direction_deg: number;
  precipitation_mm_hr: number;
  snow_depth_m: number | null;
  soil_moisture_m3_m3: number | null;
  vpd_kpa: number;
  weather_condition: string;
}

interface AreaScores {
  total_fires_tested: number;
  median_factor_error: number;
  r2_log10_acres: number;
  under_count: number;
  mean_absolute_error_acres: number;
}
export interface BacktestFire {
  is_control: boolean;
  target_status: string;
  timing_audit?: { incident_url: string } | null;
  weather_source: string;
  weather: { station: string | null; distance_km: number | null; timing: string; url?: string };
  forecast_acres: number | null;
  profile_acres: number;
  v24_acres: number;
  latitude: number;
  longitude: number;
  id: string;
  name: string;
  date: string;
  regime: string;
  vegetation_type: string;
  run_hours: number;
  observed_acres: number;
  predicted_acres: number;
  pred_to_obs_ratio: number;
  abs_factor_error: number;
  within_factor_2: boolean;
  within_factor_3: boolean;
  crown_fire_regime: string;
  peak_haines_index: number;
  peak_erc_index: number;
  pyrocb_potential: boolean;
  peak_spread_rate_ms: number;
  peak_flame_length_m: number;
  peak_spotting_km: number;
  predicted_risk_level: string;
  expected_risk_level: string;
  predicted_red_flag: boolean;
  expected_red_flag: boolean;
  fwi: number;
}

export interface BacktestResponse {
  fire_summary: BacktestResponse["summary"] & AreaScores;
  fire_risk_confusion_matrix: BacktestResponse["risk_confusion_matrix"];
  legacy_v24: { fire_summary: AreaScores };
  profile_fire_summary: AreaScores;
  target_counts: Record<string, number>;
  weather_comparison: {
    observed: AreaScores;
    documented_start_count: number;
    forecast: AreaScores | null;
    same_cases_observed: AreaScores | null;
  };
  calibration: {
    evaluation_count: number;
    interval_count: number;
    nominal_coverage_pct: number;
    coverage_pct: number;
    median_interval_width_acres: number;
    raw: AreaScores;
    adjusted: AreaScores;
    prior_median: AreaScores;
  };
  summary: {
    total_fires_tested: number;
    r2_log10_acres: number;
    pearson_r_log10_acres: number;
    spearman_rho: number;
    log10_rmse: number;
    median_factor_error: number;
    factor_of_2_accuracy_pct: number;
    factor_of_3_accuracy_pct: number;
    risk_level_accuracy_pct: number;
    risk_level_within_one_pct: number;
    majority_baseline_accuracy_pct: number;
    majority_baseline_level: string;
    red_flag_accuracy_pct: number;
  };
  regime_breakdown: Record<
    string,
    { count: number; median_factor_error: number; factor_of_2_pct: number; factor_of_3_pct: number }
  >;
  benchmarks: BacktestFire[];
  risk_confusion_matrix: { labels: string[]; counts: number[][] };
  temporal_comparison?: {
    split_year: number;
    earlier_count: number;
    later_count: number;
    earlier_majority_level: string;
    earlier_median_acres: number;
    model_exact_pct: number;
    baseline_exact_pct: number;
    model_median_factor_error: number;
    baseline_median_factor_error: number;
  } | null;
}

export async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { signal });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${url}`);
  return res.json();
}

export async function postJson<T>(url: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${url}`);
  return res.json();
}

export interface SpotFire {
  src_lat: number;
  src_lon: number;
  lat: number;
  lon: number;
  arrival_hours: number;
  distance_m: number;
}

export interface CalFireIncident {
  name: string;
  county: string;
  acres: number | null;
  percent_contained: number | null;
  started: string;
  is_active: boolean;
  latitude: number;
  longitude: number;
  url: string;
}

export interface MonitoredAddress {
  id: number;
  label: string;
  address: string;
  latitude: number;
  longitude: number;
  wildfire_radius_miles: number;
  red_flag_radius_miles: number;
  smoke_radius_miles: number;
  heat_flood_radius_miles: number;
  aqi_threshold: number;
  min_fire_risk: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

async function patchJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${url}`);
  return res.json();
}

async function deleteJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { method: "DELETE" });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${url}`);
  return res.json();
}

export const api = {
  modelInfo: () => getJson<any>("/api/v1/fire-risk/model-info"),
  liveAlerts: () => getJson<any>("/api/v1/live/alerts"),
  liveWildfires: () => getJson<any>("/api/v1/live/wildfires"),
  alertHistory: () => getJson<any>("/api/v1/live/alerts/history"),
  alertChannels: () =>
    getJson<{ configured_count: number; channels: any[]; homekit_bridge: string }>(
      "/api/v1/live/alerts/channels",
    ),
  sendTestAlert: () => postJson<any>("/api/v1/live/alerts/test", { severity: "high" }),
  monitors: () => getJson<{ total: number; monitors: MonitoredAddress[] }>("/api/v1/monitors"),
  createMonitor: (payload: Record<string, unknown>) =>
    postJson<{ monitor: MonitoredAddress; geocode_source: string }>("/api/v1/monitors", payload),
  updateMonitor: (id: number, payload: Record<string, unknown>) =>
    patchJson<{ monitor: MonitoredAddress }>(`/api/v1/monitors/${id}`, payload),
  deleteMonitor: (id: number) => deleteJson<{ deleted: boolean }>(`/api/v1/monitors/${id}`),
  evaluateMonitor: (id: number, sendNotifications = false) =>
    postJson<any>(`/api/v1/monitors/${id}/evaluate?send_notifications=${sendNotifications}`, {}),
};

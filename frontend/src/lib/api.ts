export interface Station {
  station_id: string;
  name: string;
  latitude: number;
  longitude: number;
  elevation: number;
  climate_zone: string;
}

export interface SnapshotPoint {
  lat: number;
  lon: number;
  elevation_m: number;
  climate_zone: string;
  temperature_c: number;
  humidity_pct: number;
  wind_speed_ms: number;
  vpd_kpa: number;
  weather_condition: string;
}

export interface BacktestFire {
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
    red_flag_accuracy_pct: number;
  };
  regime_breakdown: Record<
    string,
    { count: number; median_factor_error: number; factor_of_2_pct: number; factor_of_3_pct: number }
  >;
  benchmarks: BacktestFire[];
}

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${url}`);
  return res.json();
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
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
  acres: number;
  percent_contained: number;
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
  status: () => getJson<any>("/api/v1/status"),
  stations: () => getJson<{ stations: Station[] }>("/api/v1/climate/stations"),
  statewideSnapshot: (scenario: string, month: number) =>
    getJson<{ points: SnapshotPoint[] }>(
      `/api/v1/climate/statewide-snapshot?resolution=0.4&scenario=${scenario}&month=${month}`
    ),
  currentDiagnostics: (lat: number, lon: number, scenario: string, month: number) =>
    getJson<any>(
      `/api/v1/climate/current/${lat}/${lon}?scenario=${scenario}&timestamp=2025-${String(month).padStart(2, "0")}-15T15:00:00`
    ),
  forecast: (lat: number, lon: number, scenario: string) =>
    getJson<any>(`/api/v1/climate/forecast/${lat}/${lon}?hours=24&scenario=${scenario}&seed=42`),
  compareScenarios: (lat: number, lon: number, month: number) =>
    getJson<any>(`/api/v1/climate/compare-scenarios/${lat}/${lon}?month=${month}`),
  elevationProfile: (lat: number, lon: number, bearing: number) =>
    getJson<any>(`/api/v1/climate/elevation-profile/${lat}/${lon}?bearing_deg=${bearing}&distance_km=12&steps=24`),
  fwi: (lat: number, lon: number, scenario: string, month: number) =>
    getJson<any>(
      `/api/v1/fire-risk/fwi/${lat}/${lon}?scenario=${scenario}&month=${month}&days_since_rain=35`
    ),
  spread2D: (payload: Record<string, unknown>) => postJson<any>("/api/v1/fire-risk/spread-2d", payload),
  spreadMonteCarlo: (payload: Record<string, unknown>) =>
    postJson<any>("/api/v1/fire-risk/monte-carlo", payload),
  spreadElliptical: (payload: Record<string, unknown>) =>
    postJson<any>("/api/v1/fire-risk/spread-immediate", payload),
  backtest: () => getJson<BacktestResponse>("/api/v1/fire-risk/backtest"),
  replay: (eventId: string) => getJson<any>(`/api/v1/climate/replays/${eventId}`),
  modelInfo: () => getJson<any>("/api/v1/fire-risk/model-info"),
  liveAlerts: () => getJson<any>("/api/v1/live/alerts"),
  liveWildfires: () => getJson<any>("/api/v1/live/wildfires"),
  liveObservations: () => getJson<any>("/api/v1/live/observations"),
  livePointWeather: (lat: number, lon: number) =>
    getJson<any>(`/api/v1/live/point-weather/${lat}/${lon}`),
  liveAirQuality: (lat: number, lon: number) =>
    getJson<any>(`/api/v1/live/air-quality/${lat}/${lon}`),
  liveCalfireIncidents: () => getJson<{ incidents: CalFireIncident[]; status: string }>("/api/v1/live/calfire-incidents"),
  alertHistory: () => getJson<any>("/api/v1/live/alerts/history"),
  alertChannels: () => getJson<{ configured_count: number; channels: any[]; homekit_bridge: string }>("/api/v1/live/alerts/channels"),
  sendTestAlert: () => postJson<any>("/api/v1/live/alerts/test", { severity: "high" }),
  monitors: () => getJson<{ total: number; monitors: MonitoredAddress[] }>("/api/v1/monitors"),
  createMonitor: (payload: Record<string, unknown>) =>
    postJson<{ monitor: MonitoredAddress; geocode_source: string }>("/api/v1/monitors", payload),
  updateMonitor: (id: number, payload: Record<string, unknown>) =>
    patchJson<{ monitor: MonitoredAddress }>(`/api/v1/monitors/${id}`, payload),
  deleteMonitor: (id: number) => deleteJson<{ deleted: boolean }>(`/api/v1/monitors/${id}`),
  evaluateMonitor: (id: number, sendNotifications = false) =>
    postJson<any>(`/api/v1/monitors/${id}/evaluate?send_notifications=${sendNotifications}`, {}),
  evaluateAllMonitors: (sendNotifications = false) =>
    postJson<any>(`/api/v1/monitors/evaluate-all?send_notifications=${sendNotifications}`, {}),
};

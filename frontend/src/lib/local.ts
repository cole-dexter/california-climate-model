import { useQuery } from "@tanstack/react-query";
import { postJson } from "./api";
import type { Point } from "./observatory";

export type Hour = {
  start: string;
  weather: number;
  calendar: number;
  temp_c: number;
  vpd_kpa: number;
  gust_ms: number;
  wind_ms: number;
  precip_pct: number;
  rain_mm: number;
  thunder_pct: number;
  interval_start: string;
  guidance_day: number;
};
export type Block = {
  start: string;
  end: string;
  window: "12_utc" | "rolling" | "partial";
  prior_cycle: boolean;
  weather: number;
  calendar: number;
  hours: Hour[];
  second_day_hours: number;
  nearby: { tile: number; east: number; north: number; weather: number | null; calendar: number | null }[];
};
export type Grid = {
  point: [number, number];
  percentile: number[][];
  roads: number[][];
  cover: number[][];
  covers: string[];
  height_20m: number[][];
};
export type Context = {
  tile: number;
  center: [number, number];
  station: { code: string; name: string; distance_from_center_km: number };
  map: Grid;
};
export type Outlook = {
  status: string;
  version: string;
  context: Context | null;
  forecast: Block | null;
  generated_at: string;
  source?: { cycle: string; received: string; published: string; source: string };
  notice: string;
};
export type Evidence = {
  status: string;
  checked_at: string;
  older_candidates: number;
  truncated: boolean;
  radius_km: number;
  signals: {
    latest: string;
    latitude: number;
    longitude: number;
    support: string;
    satellites: string[];
    pixels: number;
    distance_km: number;
    nearby_report: { name: string; distance_km: number } | null;
    examples: {
      code: string;
      published: string | null;
      retrieved_at: string;
      observed_at: string;
      quality: string;
    }[];
  }[];
  reports: {
    event_id: string;
    name: string;
    latitude: number;
    longitude: number;
    reported_at: string | null;
    providers: string[];
    distance_miles: number;
  }[];
  sources: Record<
    string,
    {
      status: string;
      name: string;
      latest: string | null;
      retrieved_at: string | null;
      matches: number | null;
    }
  >;
};
export type Bulletin = {
  event: string;
  expires: string;
  onset: string;
  url: string;
  issuer: string;
  headline?: string;
};
export type Conditions = {
  evaluated_at: string;
  coverage_complete: boolean;
  feeds: Record<string, { status: string; supplemental?: boolean }>;
  current_weather: { fwi?: number; humidity?: number; temperature?: number };
  air_quality: { us_aqi?: number };
  nws_current: Bulletin[];
  nws_upcoming: Bulletin[];
};
export type Origin = { row: number; column: number } | { origin_latitude: number; origin_longitude: number };
export type Scenario = {
  status: string;
  members?: number;
  distance_km?: number;
  notice: string;
  start?: string;
  station?: string;
  results: { hour: number; reached: number; unresolved: number; not_reached_in_window: number }[] | null;
};

export const short = (p: number) =>
  p > 0 && p < 0.0001 ? "<0.01%" : (p * 100).toFixed(p < 0.01 ? 2 : 1) + "%";
export const stamp = (iso: string) =>
  new Date(iso).toLocaleString("en-US", {
    timeZone: "America/Los_Angeles",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
export const hourLabel = (iso: string) =>
  new Date(iso)
    .toLocaleTimeString("en-US", {
      timeZone: "America/Los_Angeles",
      hour: "numeric",
    })
    .replace(" ", "")
    .toLowerCase();
export const distance = (km: number, us: boolean) =>
  us ? (km / 1.609344).toFixed(1) + " mi" : km.toFixed(1) + " km";

export function useLocal<T>(point: Point, path: string, args: Record<string, unknown> = {}, enabled = true) {
  const payload = { latitude: point.lat, longitude: point.lon, ...args };
  return useQuery<T>({
    queryKey: ["local", path, payload],
    queryFn: ({ signal }) => postJson<T>("/api/v1/local/" + path, payload, signal),
    enabled,
    retry: false,
    refetchOnWindowFocus: enabled,
    staleTime: 120_000,
    refetchInterval: enabled && args.fetch !== false ? 300_000 : false,
    gcTime: 0,
  });
}

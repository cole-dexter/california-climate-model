import { useMemo, useState } from "react";
import { ChevronDown, Download, RefreshCw } from "lucide-react";
import { cardinal, clock, elevation, round, speed, temp, useFeed } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";
import boundaries from "./map/california.json";
import "./field-observations.css";

type Source = {
  id: string;
  name: string;
  url: string;
  max_age_hours: number;
  status: "available" | "empty" | "unavailable" | "stale";
  count: number;
  matching: number;
  retrieved_at: string | null;
};
type Observation = {
  source: string;
  kind: "station" | "detection";
  name: string;
  lat: number;
  lon: number;
  age_minutes: number;
  observed_at: string;
  distance_km: number;
  site?: string;
  operator?: string;
  elevation_m?: number;
  temperature_c?: number;
  humidity_pct?: number;
  wind_ms?: number;
  gust_ms?: number;
  direction_deg?: number;
  confidence?: string;
  frp_mw?: number;
  scan_km?: number;
  track_km?: number;
};
type Report = {
  mode: "archive" | "live";
  latitude: number;
  longitude: number;
  radius_km: number;
  as_of: string | null;
  sources: Source[];
  observations: Observation[];
};

const pacific = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Los_Angeles",
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short",
});
const stamp = (d: string) => pacific.format(new Date(d));
const coords = (lat: number, lon: number) => lat.toFixed(4) + "° N, " + Math.abs(lon).toFixed(4) + "° W";
const distance = (km: number, us: boolean) => (us ? round(km * 0.621371) + " mi" : round(km) + " km");
const age = (minutes: number) =>
  minutes < 1
    ? "<1 min"
    : minutes < 60
      ? Math.floor(minutes) + " min"
      : Math.floor(minutes / 60) + " h " + Math.floor(minutes % 60) + " min";
const id = (r: Observation) => [r.source, r.site, r.observed_at, r.lat, r.lon].join("/");
const network = (r: Observation) => (r.kind === "detection" ? "VIIRS" : r.source.toUpperCase());
const details = (r: Observation, us: boolean) =>
  r.kind === "station"
    ? [
        r.temperature_c != null && temp(r.temperature_c, us),
        r.humidity_pct != null && r.humidity_pct + "% RH",
        r.wind_ms != null &&
          "Wind " +
            speed(r.wind_ms, us) +
            (r.direction_deg == null || r.wind_ms === 0 ? "" : " from " + cardinal(r.direction_deg)),
        r.gust_ms != null && "Gust " + speed(r.gust_ms, us),
        r.elevation_m != null && "Elevation " + elevation(r.elevation_m, us),
      ]
        .filter(Boolean)
        .join(" · ")
    : [
        "Fire radiative power " + r.frp_mw + " MW",
        r.confidence + " confidence",
        "Pixel " + r.scan_km + " × " + r.track_km + " km",
      ].join(" · ");

// Azimuthal equidistant projection around the requested point. One full search radius spans 128 SVG units.
function projection(lat: number, lon: number, radius: number) {
  const degree = Math.PI / 180;
  const origin = lat * degree;
  return (x: number, y: number) => {
    const delta = (x - lon) * degree;
    const phi = y * degree;
    const east = Math.cos(phi) * Math.sin(delta);
    const north = Math.cos(origin) * Math.sin(phi) - Math.sin(origin) * Math.cos(phi) * Math.cos(delta);
    const sine = Math.hypot(east, north);
    const factor = ((sine ? Math.asin(sine) / sine : 1) * 6371.0088 * 128) / radius;
    return [east * factor, -north * factor];
  };
}

function Plot({
  report,
  active,
  choose,
  us,
}: {
  report: Report;
  active?: Observation;
  choose: (r: Observation) => void;
  us: boolean;
}) {
  const { latitude, longitude, radius_km } = report;
  const project = useMemo(() => projection(latitude, longitude, radius_km), [latitude, longitude, radius_km]);
  const paths = useMemo(() => {
    const trace = (line: number[][]) =>
      "M" +
      line
        .map(([x, y]) =>
          project(x, y)
            .map((n) => n.toFixed(1))
            .join(","),
        )
        .join("L");
    return {
      land: (boundaries[0] as GeoJSON.MultiPolygon).coordinates
        .flat()
        .map((line) => trace(line) + "Z")
        .join(""),
      counties: (boundaries[1] as GeoJSON.MultiLineString).coordinates.map(trace).join(""),
    };
  }, [project]);
  const center = active && project(active.lon, active.lat);
  return (
    <div className="fo-plot">
      <svg viewBox="-170 -146 340 292" role="img" aria-label="Nearby station and satellite map">
        <path d={paths.land} fill="#1d3644" fillRule="evenodd" stroke="#537181" />
        <path d={paths.counties} fill="none" stroke="#395564" strokeWidth=".8" />
        <circle r="128" fill="none" stroke="#9db8c5" strokeDasharray="4 4" />
        <circle r="64" fill="none" stroke="#8fa5b2" strokeDasharray="2 5" />
        <path d="M-9,0H9 M0,-9V9" stroke="#fff" strokeWidth="2" />
        <circle r="3.5" stroke="#fff" fill="#102230" />
        {report.observations.map((r) => {
          const [x, y] = project(r.lon, r.lat);
          return (
            <g
              key={id(r)}
              transform={"translate(" + x + " " + y + ")"}
              onClick={() => choose(r)}
              className="fo-marker"
            >
              <title>
                {r.name} · {distance(r.distance_km, us)} · {stamp(r.observed_at)}
              </title>
              <circle r="7" fill="transparent" />
              {r.kind === "detection" ? (
                <path d="M0,-5L5,0L0,5L-5,0Z" fill="#ff9959" />
              ) : r.source === "raws" ? (
                <circle r="4" fill="#4be3c9" />
              ) : (
                <rect x="-4" y="-4" width="8" height="8" fill="#8bbcff" />
              )}
            </g>
          );
        })}
        {center && (
          <circle
            cx={center[0]}
            cy={center[1]}
            r="9"
            stroke="white"
            fill="none"
            strokeWidth="1.5"
            pointerEvents="none"
          />
        )}
        <g fill="#dbeaf1" fontSize="11" fontWeight="600" textAnchor="middle">
          <text x="146" y="-121">
            N
          </text>
          <path fill="#dbeaf1" d="M146,-115l-5,15l5,-4l5,4Z" />
          <text y="142">{distance(radius_km, us)} radius</text>
        </g>
      </svg>
      <div className="fo-key">
        <span>＋ Center</span>
        <span>
          <i /> RAWS
        </span>
        <span>
          <i className="fo-square" /> SNOTEL
        </span>
        <span>
          <i className="fo-diamond" /> VIIRS
        </span>
      </div>
    </div>
  );
}

function Readings({ report, us }: { report: Report; us: boolean }) {
  const [choice, select] = useState("");
  const [kind, setKind] = useState<Observation["kind"]>("station");
  const rows = report.observations.filter((r) => r.kind === kind);
  const active = rows.find((r) => id(r) === choice) ?? rows[0];
  const stations = report.observations.filter((r) => r.kind === "station").length;
  const choose = (r: Observation) => {
    setKind(r.kind);
    select(id(r));
  };
  const relevant = report.sources.filter(
    (s) => (kind === "station") === (s.id === "raws" || s.id === "snotel"),
  );
  const matching = relevant.reduce((n, s) => n + s.matching, 0);
  const missing = report.sources.filter((s) => s.status === "unavailable" || s.status === "stale");
  const unavailable = relevant.every((s) => s.status === "unavailable");
  return (
    <>
      <div className="fo-time">
        <span>
          {report.mode === "live" ? "Live query" : "Historical snapshot"} ·{" "}
          {report.as_of ? stamp(report.as_of) : "Unavailable"}
        </span>
        <span>Ages at {report.mode === "live" ? "query" : "capture"} time</span>
      </div>
      {missing.length > 0 && (
        <p className="fo-warning" role="status">
          {missing
            .map((s) => s.name + (s.status === "stale" ? " · readings expired" : " · unavailable"))
            .join(" / ")}
        </p>
      )}
      <div className="fo-grid">
        <Plot report={report} active={active} choose={choose} us={us} />
        <div className="fo-results">
          <div className="switcher" role="group" aria-label="Observation type">
            <button aria-pressed={kind === "station"} onClick={() => setKind("station")}>
              Stations · {stations}
            </button>
            <button aria-pressed={kind === "detection"} onClick={() => setKind("detection")}>
              VIIRS · {report.observations.length - stations}
            </button>
          </div>
          {active ? (
            <div className="fo-detail" aria-live="polite">
              <strong>
                {active.name} {active.site && " · " + active.site}
              </strong>
              <div>{details(active, us)}</div>
              <small>
                {active.kind === "station"
                  ? network(active) + (active.operator ? " · " + active.operator : "")
                  : "NASA FIRMS"}{" "}
                · {coords(active.lat, active.lon)}
              </small>
              <small>
                {stamp(active.observed_at)} · {distance(active.distance_km, us)} away ·{" "}
                {age(active.age_minutes)} old
              </small>
            </div>
          ) : (
            <div className="fo-empty" role="status">
              <strong>
                {unavailable ? "No feeds available" : "No qualifying records for this radius and time"}
              </strong>
              <small>
                {unavailable
                  ? "Try refreshing the live feeds or check the archive."
                  : kind === "station"
                    ? "Station coverage varies across California. Check a wider radius or another location."
                    : "Satellite coverage depends on overpass timing and cloud cover. An empty result cannot rule out fire."}
              </small>
            </div>
          )}
          {matching > rows.length && (
            <small>
              Showing {rows.length} of {matching} results, nearest first by feed.
            </small>
          )}
          <div className="fo-list" key={kind}>
            {rows.map((r) => (
              <button key={id(r)} aria-pressed={r === active} onClick={() => choose(r)}>
                <span>
                  {network(r)}
                  <small>{distance(r.distance_km, us)}</small>
                </span>
                <span>
                  {r.name}
                  <small>{r.site || r.frp_mw + " MW · " + r.confidence}</small>
                </span>
                <span>
                  {age(r.age_minutes)}
                  <small>{clock(r.observed_at)}</small>
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>
      <p className="fo-note">
        VIIRS marks heat detected in individual pixels. A pixel can include industrial heat and cannot
        establish a fire perimeter. Clouds and gaps between passes can hide fires. Station conditions can
        differ across terrain.
      </p>
      <details>
        <summary>
          Feed status & sources <ChevronDown size={15} />
        </summary>
        {report.sources.map((s) => (
          <div className="fo-source" key={s.id}>
            <a href={s.url} target="_blank" rel="noreferrer">
              {s.name} ↗
            </a>
            <span>
              {s.status === "available"
                ? s.matching + " nearby"
                : s.status === "empty"
                  ? "No matches"
                  : s.status === "stale"
                    ? "Expired"
                    : "Unavailable"}{" "}
              · {s.max_age_hours} h limit
            </span>
            <small>{s.retrieved_at && "Retrieved " + stamp(s.retrieved_at)}</small>
          </div>
        ))}
        <p className="fo-note">
          RAWS reports standard station temperature, humidity, wind and gusts where available. SNOTEL supplies
          mountain air temperature. NASA FIRMS includes nominal and high confidence detections from three
          VIIRS feeds. Links open the current source. County lines use 2010 U.S. Census boundaries.
        </p>
      </details>
    </>
  );
}

export default function FieldObservations({
  lat,
  lon,
  us = false,
}: {
  lat: number;
  lon: number;
  us?: boolean;
}) {
  const [live, setLive] = useState(false);
  const [radius, setRadius] = useState(75);
  const query =
    "field-observations?latitude=" + lat + "&longitude=" + lon + "&radius_km=" + radius + "&live=" + live;
  const report = useFeed<Report>(query, live);
  return (
    <section className="fo" aria-label="Field observations">
      <div className="fo-header">
        <div>
          <h3>Field observations</h3>
          <small>Remote weather stations and satellite heat detections</small>
        </div>
        <div className="fo-tools">
          <div className="switcher" role="group" aria-label="Observation source">
            <button aria-pressed={!live} onClick={() => setLive(false)}>
              Archive
            </button>
            <button aria-pressed={live} onClick={() => setLive(true)}>
              Live feeds
            </button>
          </div>
          <select aria-label="Observation radius" value={radius} onChange={(e) => setRadius(+e.target.value)}>
            {[25, 50, 75, 100].map((k) => (
              <option key={k} value={k}>
                {distance(k, us)}
              </option>
            ))}
          </select>
          {live && (
            <button
              className="control"
              disabled={report.isFetching}
              aria-label="Refresh field observations"
              onClick={() => report.refetch()}
            >
              <RefreshCw size={16} />
            </button>
          )}
          <button
            className="control"
            disabled={!report.data || report.isError}
            aria-label="Download field observations"
            onClick={() => downloadJson(report.data, "field-observations.json")}
          >
            <Download size={16} />
          </button>
        </div>
      </div>
      {report.isError ? (
        <p role="status">
          Unable to load observations. <button onClick={() => report.refetch()}>Retry observations</button>
        </p>
      ) : report.data ? (
        <Readings key={query} report={report.data} us={us} />
      ) : (
        <p role="status">Checking field observations…</p>
      )}
    </section>
  );
}

import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  PanelsTopLeft,
  Radar,
  Mountain,
  BookOpenCheck,
  ChartNoAxesCombined,
  ChartScatter,
  Download,
  History,
  Layers2,
  Map,
  Radio,
  Search,
  Bell,
  SlidersHorizontal,
  FlaskConical,
  RefreshCw,
  AlertTriangle,
  Activity,
} from "lucide-react";
import mark from "./mark.svg";
import { BacktestFire, BacktestResponse, CalFireIncident, MonitoredAddress, Station } from "@/lib/api";
import { downloadJson } from "@/lib/utils";
import {
  Alerts,
  AQ,
  Comparisons,
  Elevation,
  EventId,
  events,
  fireLayers,
  fromUrl,
  gridUrlParams,
  Perimeter,
  Point,
  Scenario,
  scenarios,
  Scene,
  Snapshot,
  Timeline,
  useFeed,
  useSpread,
  clock,
  area,
  round,
  temp,
  rain,
  elevation,
} from "@/lib/observatory";
import { CommandPalette, JumpTarget } from "@/components/observatory/CommandPalette";
import { HeatmapMetric, ObservatoryMap } from "@/components/observatory/ObservatoryMap";
import { ModelSettings } from "@/components/observatory/ModelSettings";
import { Inspector } from "@/components/observatory/Inspector";
import { WeatherTimeline } from "@/components/observatory/WeatherTimeline";

const TerrainScene = lazy(() => import("@/components/observatory/TerrainScene"));
const LocalOutlook = lazy(() => import("@/components/observatory/LocalOutlook"));
const Evidence = lazy(() => import("@/components/observatory/Evidence"));
const Workstation = lazy(() => import("@/components/observatory/Workstation"));
const HazardsView = lazy(() => import("@/components/observatory/HazardsView"));
const BacktestView = lazy(() =>
  import("@/components/observatory/BacktestView").then((m) => ({ default: m.BacktestView })),
);
const ClimateView = lazy(() =>
  import("@/components/observatory/ClimateView").then((m) => ({ default: m.ClimateView })),
);
const ClusterView = lazy(() =>
  import("@/components/observatory/ClusterView").then((m) => ({ default: m.ClusterView })),
);
const navigation = [
  ["map", "Map", Map],
  ["local", "Outlook", Radar],
  ["workstation", "Workstation", PanelsTopLeft],
  ["terrain", "Terrain", Mountain],
  ["hazards", "Hazards", Activity],
  ["climate", "Climate", ChartNoAxesCombined],
  ["backtest", "Backtest", ChartScatter],
  ["evidence", "Evidence", BookOpenCheck],
  ["monitors", "Monitors", Bell],
] as const;
const modes = [
  ["simulation", "Simulation", FlaskConical],
  ["live", "Live CA", Radio],
  ["replay", "Replay", History],
] as const;
const months = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];
const empty: never[] = [];
type Tab = (typeof navigation)[number][0];

export default function App() {
  const [initial] = useState(() => fromUrl());
  const [hazardHour, setHazardHour] = useState<number>();
  const [tab, setTab] = useState<Tab>(() => {
    const key = new URLSearchParams(location.search).get("view");
    return navigation.find(([id]) => id === key)?.[0] ?? "map";
  });
  const [scene, setScene] = useState(initial.scene);
  const [scenario, setScenario] = useState<Scenario>(initial.scenario);
  const [compare, setCompare] = useState<Scenario | null>(initial.compare);
  const [month, setMonth] = useState(initial.month);
  const [event, setEvent] = useState<EventId>(initial.event);
  const [point, setPoint] = useState(initial.point);
  const [watchId, setWatchId] = useState<number | null>(null);
  const [metric, setMetric] = useState<HeatmapMetric>("temperature_c");
  const [settings, setSettings] = useState(initial.settings);
  const [imperial, setImperial] = useState(initial.imperial);
  const [hour, seek] = useState(initial.hour);
  const [elapsed, setElapsed] = useState(settings.duration);
  const [playing, play] = useState(false);
  const [panel, showPanel] = useState(false);
  const [linkWarning, setLinkWarning] = useState(initial.linkWarning);
  const [palette, showPalette] = useState(false);
  const [focus, setFocus] = useState(0);
  const [observedVisible, setObserved] = useState(true);
  const [outside, setOutside] = useState(false);
  const client = useQueryClient();
  const live = scene === "live",
    replay = scene === "replay",
    sim = scene === "simulation";
  const wet = replay && event === "atmospheric_river_2023";
  const active = tab === "map";
  const desk = tab === "workstation";
  const working = active || desk;
  const loc = point.lat + "/" + point.lon;
  const params = "month=" + month + "&seed=" + settings.seed + "&days_since_rain=" + settings.dryDays;
  const series = useFeed<Timeline>(
    !working && tab !== "hazards" && tab !== "terrain" && !(replay && (tab === "climate" || tab === "evidence"))
      ? null
      : replay
        ? "climate/replays/" + event
        : live
          ? "live/point-weather/" + loc
          : "climate/timeline/" + loc + "?scenario=" + scenario + "&" + params,
    live,
  );
  const data =
    (!live || series.data?.status === "live") && series.data?.timeline?.length && !series.error
      ? series.data
      : undefined;
  const index = data ? Math.min(hour, data.timeline.length - 1) : hour;
  const current = data?.timeline[index];
  const target =
    replay && data?.location
      ? { lat: data.location.latitude, lon: data.location.longitude, name: events[event] }
      : point;
  const model = replay ? "2d" : settings.model;
  const time = replay ? index : model === "2d" ? elapsed : undefined;
  const source = live
    ? index === 0
      ? "Open-Meteo · Current"
      : "Open-Meteo · Forecast"
    : replay
      ? "Historical replay"
      : "Simulation";
  const observed = useFeed<Perimeter>(active && replay && !wet ? "landscape/perimeter/" + event : null);
  const spread = useSpread(target, data, scene, index, settings, !wet && working && (replay || !playing));
  const layers = useMemo(() => fireLayers(spread.data, time), [spread.data, time]);
  const stations = useFeed<{ stations: Station[] }>("climate/stations");
  const monitors = useFeed<{ monitors: MonitoredAddress[] }>("monitors");
  const incidents = useFeed<{ incidents: CalFireIncident[]; status: string; fetched_at?: string }>(
    working && live ? "live/calfire-incidents" : null,
    true,
  );
  const aqi = useFeed<AQ>(active && live ? "live/air-quality/" + loc : null, true);
  const alerts = useFeed<Alerts>(
    working && live ? "live/alerts?latitude=" + point.lat + "&longitude=" + point.lon : null,
    true,
  );
  const backtest = useFeed<BacktestResponse>(tab === "backtest" ? "fire-risk/backtest" : null);
  const grid =
    "climate/statewide-snapshot?hour=" +
    index +
    (live ? "&live=true" : "&resolution=0.4&month=" + month + "&seed=" + settings.seed + "&scenario=");
  const field = useFeed<Snapshot>(active && !replay ? grid + (live ? "" : scenario) : null, live);
  const skew =
    live && current && field.data?.timestamp
      ? Date.parse(field.data.timestamp) - Date.parse(current.timestamp)
      : 0;
  const corrected = useRef("");
  useEffect(() => {
    if (!skew) {
      corrected.current = "";
      return;
    }
    const id = loc + " " + field.data?.timestamp + " " + current?.timestamp;
    if (corrected.current === id) return;
    corrected.current = id;
    // A cached frame can straddle the hour boundary. Refresh the older half once.
    if (skew > 0) series.refetch();
    else field.refetch();
  }, [skew, loc, field.data?.timestamp, current?.timestamp, series.refetch, field.refetch]);
  const second = useFeed<Snapshot>(active && sim && compare ? grid + compare : null);
  const comparisons = useFeed<Comparisons>(
    active && sim
      ? "climate/compare-scenarios/" + loc + "?" + params + "&all_scenarios=true&hour=" + index
      : null,
  );
  const profile = useFeed<Elevation>(
    active && current
      ? "climate/elevation-profile/" +
          target.lat +
          "/" +
          target.lon +
          "?distance_km=12&steps=48&bearing_deg=" +
          ((current.wind_direction_deg + 180) % 360).toFixed(1)
      : null,
  );
  const heights = profile.data?.profile.map((p) => p.elevation_m) ?? empty;
  const min = Math.min(...heights),
    max = Math.max(...heights);

  const sceneQuery = useMemo(() => {
    // Local outlook locations are kept out of share links and the browser history.
    if (tab === "local") return new URLSearchParams({ view: tab, units: imperial ? "us" : "metric" }).toString();
    const p = new URLSearchParams({
      lat: point.lat.toFixed(4),
      lon: point.lon.toFixed(4),
      scenario,
      month: String(month),
      mode: settings.model,
      hour: String(index),
      units: imperial ? "us" : "metric",
      duration: String(settings.duration),
      members: String(settings.members),
      fuel: String(settings.moisture),
      dry: String(settings.dryDays),
      seed: String(settings.seed),
      terrain: settings.landscape ? "1" : "0",
      spot: settings.spotting ? "1" : "0",
      ...gridUrlParams(settings),
    });
    if (tab !== "map") p.set("view", tab);
    if (live) p.set("live", "1");
    if (replay) p.set("replay", event);
    if (compare && sim) p.set("compare", compare);
    return p.toString();
  }, [scene, scenario, point, settings, index, imperial, month, compare, event, tab]);
  useEffect(() => {
    window.history.replaceState(null, "", "?" + sceneQuery);
    try {
      localStorage.setItem("ca-units", imperial ? "us" : "metric");
    } catch {
      // Private browsing can block storage. The URL still carries the chosen units.
    }
  }, [sceneQuery, imperial]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && !panel) {
        e.preventDefault();
        showPalette((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [panel]);
  useEffect(() => {
    if (!playing || !data || field.isFetching || second.isFetching) return;
    const t = setTimeout(() => seek((index + 1) % data.timeline.length), 1200);
    return () => clearTimeout(t);
  }, [playing, data, index, field.isFetching, second.isFetching]);
  const go = (newTab: Tab) => {
    play(false);
    setHazardHour(newTab === "hazards" && desk ? index : undefined);
    setTab(newTab);
    window.scrollTo(0, 0);
  };
  function changeScene(s: Scene) {
    setScene(s);
    seek(s === "replay" ? 4 : 0);
    play(false);
    setCompare(null);
    setOutside(false);
    setObserved(true);
    setMetric("temperature_c");
    setFocus(0);
  }
  function chooseEvent(id: EventId) {
    setEvent(id);
    changeScene("replay");
    if (!desk) go("map");
  }
  function locate(next: Point, mode: Scene = live ? "live" : "simulation") {
    const { lat, lon } = next;
    if (lat < 32 || lat > 42.2 || lon < -125 || lon > -113.8) {
      setOutside(true);
      return;
    }
    if (mode !== scene) changeScene(mode);
    setOutside(false);
    setPoint(next);
    setWatchId(null);
    setFocus((n) => n + 1);
    play(false);
    if (!working && tab !== "terrain" && tab !== "evidence" && tab !== "local") go("map");
  }
  function inspect(fire: BacktestFire) {
    if (Object.hasOwn(events, fire.id)) return chooseEvent(fire.id as EventId);
    locate({ lat: fire.latitude, lon: fire.longitude, name: fire.name.split(" (")[0] }, "simulation");
    setMonth(Number(fire.date.slice(5, 7)));
    setScenario("baseline");
    setCompare(null);
    seek(0);
  }
  const jump = (t: JumpTarget) =>
    t.replayId ? chooseEvent(t.replayId as EventId) : locate({ lat: t.lat, lon: t.lon, name: t.label });
  function chooseScenario(next: Scenario) {
    if (next === compare) setCompare(scenario);
    setScenario(next);
    play(false);
  }
  function flipCompare() {
    if (metric === "off") setMetric("temperature_c");
    setCompare(compare ? null : scenario === "baseline" ? "ssp5_85_2100" : "baseline");
  }
  function openSettings() {
    play(false);
    showPanel(true);
  }
  function restoreRun(query: string) {
    // Parse only the scene controls we support. A stored run cannot navigate to another site.
    const run = fromUrl(query);
    changeScene(run.scene);
    setPoint(run.point);
    setScenario(run.scenario);
    setCompare(run.compare);
    setMonth(run.month);
    setEvent(run.event);
    setSettings(run.settings);
    setLinkWarning(run.linkWarning);
    const elapsedParam = new URLSearchParams(query).get("elapsed");
    const n = elapsedParam == null ? run.settings.duration : Number(elapsedParam);
    setElapsed(Number.isInteger(n) && n >= 0 && n <= run.settings.duration ? n : run.settings.duration);
    seek(run.hour);
    if (run.scene === "live") {
      client.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("live/") });
    }
  }
  function exportFire() {
    const features = layers.map(({ data: feature }) => ({
      ...feature,
      properties: {
        ...feature.properties,
        source: "Modeled spread",
        scene,
        scenario: sim ? scenario : undefined,
        event: replay ? event : undefined,
        valid_time: current?.timestamp,
        model,
        latitude: target.lat,
        longitude: target.lon,
        elapsed_hours: feature.properties?.time_hours ?? time ?? settings.duration,
        weather_source: data?.source,
        grid_status: spread.data?.grid_status,
        engine: spread.data?.engine,
        compute_time_ms: spread.data?.compute_time_ms,
        ensemble_members: spread.data?.ensemble_members,
        cell_size_m: spread.data?.cell_size_m,
        settings: { ...settings, model },
      },
    }));
    downloadJson(
      { type: "FeatureCollection", features },
      "california-modeled-" + (live ? "live" : replay ? event : scenario) + "-" + index + "h.geojson",
    );
  }
  const liveFires =
    live && incidents.data?.status === "live" && !incidents.error ? incidents.data.incidents : undefined;
  // Remove expired official warnings even if the next network poll is still pending.
  const [checkedAt, setCheckedAt] = useState(Date.now);
  const now = Math.max(checkedAt, Date.now());
  const warnings =
    live && alerts.data?.status === "live" && !alerts.error
      ? alerts.data.alerts.filter((a) => a.event === "Red Flag Warning" && Date.parse(a.expires) > now)
      : undefined;
  const nextExpiry = Math.min(...(warnings ?? []).map((a) => Date.parse(a.expires)));
  useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return;
    const timer = window.setTimeout(
      () => {
        setCheckedAt(Date.now());
        alerts.refetch();
      },
      Math.max(0, nextExpiry - Date.now() + 1),
    );
    return () => clearTimeout(timer);
  }, [nextExpiry, alerts.refetch, checkedAt]);
  const choices = Object.entries(scenarios).map(([id, name]) => (
    <option key={id} value={id}>
      {name}
    </option>
  ));
  return (
    <div className="shell">
      <header className="mast">
        <button className="brand" onClick={() => go("map")} aria-label="California Climate Observatory home">
          <img src={mark} width={40} height={40} alt="" />
          <span>
            California <span>Climate</span>
            <small>Observatory</small>
          </span>
        </button>
        <nav aria-label="Primary">
          {navigation.map(([id, title, Icon]) => (
            <button
              key={id}
              aria-label={id === "local" ? "Local fire outlook" : undefined}
              aria-current={tab === id ? "page" : undefined}
              onClick={() => go(id)}
            >
              <Icon />
              {title}
            </button>
          ))}
        </nav>
        <div className="tools">
          <button className="search" aria-label="Find location" onClick={() => showPalette(true)}>
            <Search />
            <span>Find location</span>
            <kbd>{/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘ K" : "Ctrl K"}</kbd>
          </button>
          <button
            className="units"
            title="Switch between metric and US units"
            aria-label="Change units"
            onClick={() => setImperial((v) => !v)}
          >
            <span className={!imperial ? "chosen" : ""}>°C</span>
            <span className={imperial ? "chosen" : ""}>°F</span>
          </button>
        </div>
      </header>
      <main>
        {working && (
          <>
            <div className="modebar">
              <div className="switcher" role="group" aria-label="Weather mode">
                {modes.map(([id, title, Icon]) => (
                  <button
                    key={id}
                    aria-pressed={scene === id}
                    onClick={() => {
                      if (scene !== id) changeScene(id);
                    }}
                  >
                    <Icon />
                    {title}
                  </button>
                ))}
              </div>
              {sim && (
                <div className="conditions">
                  <select
                    aria-label="Scenario"
                    value={scenario}
                    onChange={(e) => chooseScenario(e.target.value as Scenario)}
                  >
                    {choices}
                  </select>
                  <select aria-label="Month" value={month} onChange={(e) => setMonth(+e.target.value)}>
                    {months.map((m, i) => (
                      <option key={m} value={i + 1}>
                        {m}
                      </option>
                    ))}
                  </select>
                  {active && <button
                    className="control"
                    aria-label="Compare scenarios"
                    aria-pressed={!!compare}
                    onClick={flipCompare}
                  >
                    <Layers2 />
                    <span>Compare</span>
                  </button>}
                  {active && compare && (
                    <select
                      aria-label="Comparison scenario"
                      value={compare}
                      onChange={(e) => setCompare(e.target.value as Scenario)}
                    >
                      {choices.filter((o) => o.key !== scenario)}
                    </select>
                  )}
                </div>
              )}
              {replay && (
                <select
                  aria-label="Historical event"
                  value={event}
                  onChange={(e) => chooseEvent(e.target.value as EventId)}
                >
                  {Object.entries(events).map(([id, n]) => (
                    <option key={id} value={id}>
                      {n}
                    </option>
                  ))}
                </select>
              )}
              {live && (
                <div className="feed-line">
                  <button
                    aria-label="Refresh live data"
                    className="control"
                    onClick={() =>
                      client.invalidateQueries({
                        predicate: (q) => /^(live\/|climate\/statewide)/.test(String(q.queryKey[0])),
                      })
                    }
                  >
                    <RefreshCw />
                  </button>
                  <span>
                    NWS ·{" "}
                    {alerts.isLoading ? "Loading" : warnings ? warnings.length + " red flags" : "Unavailable"}
                  </span>
                  <span>
                    CAL FIRE ·{" "}
                    {incidents.isLoading
                      ? "Loading"
                      : liveFires
                        ? liveFires.length + " incidents"
                        : "Unavailable"}
                  </span>
                </div>
              )}
              {!wet && (
                <div className="model-tools">
                  <button
                    className="control"
                    onClick={openSettings}
                    aria-label="Model settings"
                  >
                    <SlidersHorizontal />
                    <span>Model settings</span>
                  </button>
                  <button
                    className="control export"
                    disabled={!layers.length}
                    onClick={exportFire}
                    aria-label="Download modeled GeoJSON"
                    title="Download modeled GeoJSON"
                  >
                    <Download />
                  </button>
                </div>
              )}
            </div>
            {warnings?.map((a) => (
              <div className="official" role="alert" key={a.url}>
                <AlertTriangle />{" "}
                <a href={a.url} target="_blank" rel="noreferrer">
                  Red Flag Warning · {a.issuer}
                </a>{" "}
                {a.area_desc} · Expires {clock(a.expires, true)} PT
              </div>
            ))}
            {linkWarning && (
              <div className="notice" role="status">
                {linkWarning}
                <button onClick={() => setLinkWarning("")}>Dismiss</button>
              </div>
            )}
            {outside && (
              <div role="status" className="notice">
                Choose an ignition within the California map.{" "}
                <button onClick={() => setOutside(false)}>Dismiss</button>
              </div>
            )}
          </>
        )}
        {active && (
          <>
            <div className="workspace">
              <div className="map-column">
                <div className="map-frame">
                  <ObservatoryMap
                    mode={scene}
                    lat={target.lat}
                    lon={target.lon}
                    focusKey={focus}
                    zoom={replay ? (data ? (wet ? 10 : 9) : undefined) : focus ? 10.5 : undefined}
                    autoFit={replay ? !!data && !wet && !observed.isLoading : !!focus && !compare}
                    imperial={imperial}
                    stations={stations.data?.stations ?? empty}
                    monitoredAddresses={monitors.data?.monitors ?? empty}
                    calfireIncidents={liveFires ?? empty}
                    snapshot={skew || field.error ? undefined : field.data}
                    comparison={second.error ? undefined : second.data}
                    compareLabels={sim && compare ? [scenarios[scenario], scenarios[compare]] : undefined}
                    heatmapMetric={metric}
                    onHeatmapChange={(m) => {
                      setMetric(m);
                      if (m === "off") setCompare(null);
                    }}
                    fireGeoJsonLayers={layers}
                    spotFires={spread.data?.spot_fires?.filter(
                      (s) => time === undefined || s.arrival_hours <= time,
                    )}
                    observed={observedVisible && observed.data?.status === "available" ? observed.data : null}
                    windSpeedMs={current?.wind_speed_ms ?? null}
                    windDirDeg={current?.wind_direction_deg ?? null}
                    onMapClick={(lat, lon) => locate({ lat, lon })}
                  />
                </div>
                {skew ||
                field.error ||
                second.error ||
                field.data?.status === "unavailable" ||
                field.data?.status === "partial" ? (
                  <div className="notice" role="status">
                    Weather grid{" "}
                    {skew
                      ? "time differs from the point forecast"
                      : field.data?.status === "partial"
                        ? "partially available"
                        : "unavailable"}
                    .{" "}
                    <button
                      onClick={() => {
                        field.refetch();
                        if (skew) series.refetch();
                        if (compare) second.refetch();
                      }}
                    >
                      Retry
                    </button>
                  </div>
                ) : null}
                {data && (
                  <WeatherTimeline
                    key={replay ? event : scene}
                    fireReplay={replay && !wet}
                    rows={data.timeline}
                    index={index}
                    replay={replay}
                    imperial={imperial}
                    playing={playing}
                    setPlaying={play}
                    onSeek={seek}
                  />
                )}
              </div>
              {data && current ? (
                <Inspector
                  key={scene}
                  playing={playing}
                  data={data}
                  point={target}
                  us={imperial}
                  hour={current}
                  index={index}
                  settings={settings}
                  spread={spread.data}
                  elapsed={time}
                  setElapsed={setElapsed}
                  scene={scene}
                  source={source}
                  failed={!!spread.error}
                  review={openSettings}
                  aq={aqi.error ? undefined : aqi.data}
                  observed={observed.data}
                  showObserved={observedVisible}
                  toggleObserved={() => setObserved((v) => !v)}
                  wet={wet}
                />
              ) : (
                <section className="unavailable" role="status">
                  {series.isLoading ? (
                    "Loading point weather…"
                  ) : (
                    <>
                      <h2>{live ? "Live weather unavailable" : "Point weather unavailable"}</h2>
                      <p>
                        {live
                          ? "No current Open-Meteo reading for this point."
                          : "Choose another location or retry."}
                      </p>
                      <button className="control" onClick={() => series.refetch()}>
                        Retry
                      </button>
                      {live && (
                        <button className="control" onClick={() => changeScene("simulation")}>
                          Open simulation
                        </button>
                      )}
                    </>
                  )}
                </section>
              )}
            </div>
            <div className="details-grid">
              <section>
                <div className="section-line">
                  <h3>Downwind terrain</h3>
                  <span className="sub">Analytical elevation · {imperial ? "7.5 mi" : "12 km"}</span>
                </div>
                {heights.length > 1 && (
                  <>
                    <svg
                      className="profile"
                      viewBox="0 0 600 105"
                      preserveAspectRatio="none"
                      role="img"
                      aria-label={
                        "Elevation from " +
                        elevation(heights[0], imperial) +
                        " to " +
                        elevation(heights.at(-1)!, imperial)
                      }
                    >
                      <defs>
                        <linearGradient id="slope" x2="0" y2="1">
                          <stop stopColor="#55d4bb" stopOpacity=".34" />
                          <stop offset="1" stopColor="#55d4bb" stopOpacity=".02" />
                        </linearGradient>
                      </defs>
                      <path
                        fill="url(#slope)"
                        stroke="#54d9c0"
                        strokeWidth="2"
                        d={
                          "M0 110 " +
                          heights
                            .map(
                              (v, i) =>
                                "L" +
                                (i * 600) / (heights.length - 1) +
                                " " +
                                (94 - (84 * (v - min)) / Math.max(1, max - min)),
                            )
                            .join(" ") +
                          " L600 110Z"
                        }
                      />
                    </svg>
                    <div className="section-line sub">
                      <span>Min {elevation(min, imperial)}</span>
                      <span>Max {elevation(max, imperial)}</span>
                    </div>
                  </>
                )}
                {profile.error && <p>Terrain profile unavailable.</p>}
                <p className="sub">
                  {replay
                    ? "Event reconstruction"
                    : live
                      ? "Current and forecast weather from Open-Meteo"
                      : "Idealized weather on a 2025 reference calendar · Seed " + settings.seed}
                  {spread.data &&
                    " · " + (spread.data.engine?.startsWith("rust") ? "Rust" : "Python") + " spread model"}
                  . For research and exploration only.
                </p>
              </section>
              {sim && (
                <section>
                  <h3>Scenario comparison</h3>
                  <table>
                    <thead>
                      <tr>
                        <th>Scenario</th>
                        <th>Temp</th>
                        <th>RH</th>
                        <th>FWI</th>
                      </tr>
                    </thead>
                    <tbody>
                      {comparisons.data?.comparisons.map((c) => (
                        <tr
                          className={
                            c.scenario === scenario ? "highlight" : c.scenario === compare ? "alt" : ""
                          }
                          key={c.scenario}
                        >
                          <td>
                            <button onClick={() => chooseScenario(c.scenario)}>
                              {scenarios[c.scenario]}
                            </button>
                          </td>
                          <td>{temp(c.temperature_c, imperial)}</td>
                          <td>{round(c.humidity_pct)}%</td>
                          <td>{round(c.fwi)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {comparisons.error && <p>Scenario comparison unavailable.</p>}
                </section>
              )}
              {live && !!data?.outlook_7d?.length && (
                <section>
                  <h3>Seven-day fire outlook</h3>
                  <table>
                    <thead>
                      <tr>
                        <th>Day</th>
                        <th>High</th>
                        <th>Rain</th>
                        <th>FWI</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.outlook_7d.map((d) => (
                        <tr key={d.date}>
                          <td>{d.date}</td>
                          <td>{temp(d.temp_max_c, imperial)}</td>
                          <td>{rain(d.precip_mm, imperial)}</td>
                          <td>{round(d.fwi)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="sub">Open-Meteo · Daily extremes with rolling fuel moisture estimates.</p>
                </section>
              )}
              {replay && data && (
                <section>
                  <h3>{data.name}</h3>
                  <p>
                    {data.date} · {data.documented_outcome?.cause}
                  </p>
                  {!!data.documented_outcome?.total_acres && (
                    <p>Reported final area · {area(data.documented_outcome.total_acres, imperial)}</p>
                  )}
                  <p className="sub">
                    The replay reconstructs weather during the first {data.timeline.length} hourly samples.
                    {!wet &&
                      " The modeled spread covers a limited grid. The recorded boundary represents the final fire."}
                  </p>
                </section>
              )}
            </div>
          </>
        )}
        <Suspense fallback={<div role="status">Loading…</div>}>
          {tab === "terrain" && (replay && !data ? <div role="status">{series.isLoading ? "Finding replay location…" : "Replay unavailable"}</div> :
            <TerrainScene lat={target.lat} lon={target.lon} timeline={data ?? null} index={index} seek={seek} us={imperial} />)}
          {tab === "evidence" && (replay && !data ? <div role="status">{series.isLoading ? "Finding replay location…" : "Replay unavailable"}</div> :
            <Evidence lat={target.lat} lon={target.lon} us={imperial} />)}
          {desk && (
            <Workstation
              query={sceneQuery}
              point={target}
              scene={scene}
              source={sim ? scenarios[scenario] : replay ? events[event] : "Open-Meteo forecast"}
              settings={settings}
              timeline={data}
              index={index}
              elapsed={time}
              wet={wet}
              spread={wet || spread.error || !data ? undefined : spread.data}
              spreadFailed={!!spread.error}
              loading={series.isLoading}
              us={imperial}
              go={go}
              seek={seek}
              playing={playing}
              play={play}
              restore={restoreRun}
              retry={() => series.refetch()}
              openSettings={openSettings}
              choosePoint={() => showPalette(true)}
            />
          )}
          {tab === "hazards" &&
            (data ? (
              <HazardsView
                key={scene + target.lat + ":" + target.lon}
                initialHour={hazardHour}
                point={target}
                timeline={data}
                scene={scene}
                source={sim ? scenarios[scenario] : replay ? events[event] : "Open-Meteo forecast"}
                us={imperial}
                onMap={(n) => {
                  seek(n);
                  go("map");
                }}
              />
            ) : (
              <section className="unavailable" role="status">
                {series.isLoading ? (
                  "Loading weather…"
                ) : (
                  <>
                    <h2>Weather unavailable</h2>
                    <button className="control" onClick={() => series.refetch()}>
                      Retry
                    </button>
                    <button className="control" onClick={() => go("map")}>
                      Choose a different weather source
                    </button>
                  </>
                )}
              </section>
            ))}
          {tab === "climate" && (replay && !data ? <div role="status">Replay location unavailable</div> :
            <ClimateView imperial={imperial} lat={target.lat} lon={target.lon} />)}
          {tab === "backtest" &&
            (backtest.error ? (
              <button className="control" onClick={() => backtest.refetch()}>
                Retry backtest
              </button>
            ) : (
              <BacktestView
                data={backtest.data ?? null}
                loading={backtest.isLoading}
                onSelectFire={inspect}
                imperial={imperial}
              />
            ))}
          {tab === "local" && (
            <LocalOutlook
              point={point}
              monitors={monitors.data?.monitors ?? empty}
              watchId={watchId}
              onSelect={setWatchId}
              onManage={() => go("monitors")}
              onFind={() => showPalette(true)}
              imperial={imperial}
            />
          )}
          {tab === "monitors" && (
            <ClusterView
              onOutlook={(m) => { setWatchId(m.id); go("local"); }}
              point={point}
              onMonitorsChanged={(list) => client.setQueryData(["monitors"], { monitors: list })}
              onJumpToMonitor={(m) => locate({ lat: m.latitude, lon: m.longitude, name: m.label }, "live")}
            />
          )}
        </Suspense>
      </main>
      <CommandPalette
        imperial={imperial}
        open={palette}
        stations={stations.data?.stations ?? empty}
        onSelect={jump}
        onClose={() => showPalette(false)}
      />
      {panel && (
        <ModelSettings
          download={layers.length ? exportFire : undefined}
          scene={scene}
          point={target}
          initial={settings}
          close={() => showPanel(false)}
          apply={(s) => {
            setLinkWarning("");
            setSettings(s);
            setElapsed(s.duration);
          }}
        />
      )}
    </div>
  );
}

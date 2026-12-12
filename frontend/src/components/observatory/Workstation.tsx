import { useState, type ReactNode } from "react";
import { ArrowUpRight, BookmarkPlus, Download, MapPin, RotateCcw, Trash2 } from "lucide-react";
import { area, clock, models, rain, round, speed, temp, useFeed, spreadRequest } from "@/lib/observatory";
import type { Point, Scene, Settings, Spread, Timeline } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";
import { CountyContext, useCountyContext } from "./CountyContext";
import { hazardNames, useHazardOutlook } from "./HazardsView";
import { WeatherTimeline } from "./WeatherTimeline";
import { SpreadLimits, SpreadStatus } from "./SpreadStatus";
import { studyFormat } from "@/lib/study";
import { useStudyReader } from "./StudyReader";
import "./workstation.css";

type Props = {
  query: string;
  point: Point;
  scene: Scene;
  source: string;
  settings: Settings;
  timeline?: Timeline;
  index: number;
  elapsed?: number;
  wet: boolean;
  spread?: Spread;
  spreadFailed: boolean;
  loading: boolean;
  us: boolean;
  go: (tab: "map" | "hazards" | "backtest" | "climate") => void;
  seek: (hour: number) => void;
  play: (enabled: boolean) => void;
  playing: boolean;
  restore: (query: string) => void;
  retry: () => void;
  openSettings: () => void;
  choosePoint: () => void;
};
type Snapshot = {
  label: string;
  captured: string;
  query: string;
  location: string;
  source: string;
  valid: string;
  scene: Scene;
  model: string;
  hours: number;
  area: number | null;
  clipped: boolean;
  temp: number;
  wind: number;
  humidity: number;
  rain: number;
  fwi: number;
  hazards: Record<string, string>;
  county?: string;
  version?: string;
};

const storageKey = "ca-observatory-runs-v1";
const maxRuns = 12;
function loadSaved(): Snapshot[] {
  try {
    const rows = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
    return Array.isArray(rows) ? rows.filter((r) =>
      r && ["label", "query", "location", "source", "scene", "valid", "captured", "model"].every(
        (s) => typeof r[s] === "string"
      ) && ["temp", "wind", "humidity", "rain", "fwi", "hours"].every((s) => Number.isFinite(r[s]))
        && (r.area === null || Number.isFinite(r.area)) && Number.isFinite(Date.parse(r.valid))
    ).slice(0, maxRuns) : [];
  } catch {
    return [];
  }
}

function Comparison({ current, saved, us }: { current: Snapshot; saved: Snapshot; us: boolean }) {
  const values = (r: Snapshot) => [
    temp(r.temp, us), round(r.humidity, 0) + "%", speed(r.wind, us), rain(r.rain, us) + "/h", round(r.fwi),
    r.area == null ? "—" : area(r.area, us) + (r.clipped ? "*" : ""),
  ];
  const first = values(saved);
  const second = values(current);
  return (
    <div className="ws-comparison">
      <table aria-label="Saved and current results">
        <thead><tr><th>Measure</th><th>Saved</th><th>Current</th></tr></thead>
        <tbody>
          {["Temperature", "Humidity", "Wind", "Rain", "Canadian FWI", "Modeled area"].map((key, i) =>
            <tr key={key}><th>{key}</th><td>{first[i]}</td><td>{second[i]}</td></tr>
          )}
        </tbody>
      </table>
      {(current.clipped || saved.clipped) && <p className="hz-warn">* Area may be clipped by the grid edge.</p>}
      {(current.model !== saved.model || current.hours !== saved.hours || current.location !== saved.location) &&
        <p className="hz-note">Locations, models or durations differ. Check the settings before comparing areas.</p>}
    </div>
  );
}

function useNotebook() {
  const [records, setRecords] = useState(loadSaved);
  const [chosen, select] = useState(0);
  const [label, name] = useState("");
  const [status, setStatus] = useState("");
  const [confirm, request] = useState(false);
  return { records, setRecords, chosen, select, label, name, status, setStatus, confirm, request };
}

type Book = ReturnType<typeof useNotebook>;

function Notebook({ book, current, restore, us, ready }: {
  book: Book; current?: Snapshot; restore: Props["restore"]; us: boolean; ready: boolean;
}) {
  const { records, setRecords, chosen, select, label, name, status, setStatus, confirm, request } = book;
  const selected = records[chosen];
  function persist(next: Snapshot[], message: string) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
      setRecords(next);
      select(0);
      request(false);
      name("");
      setStatus(message);
    } catch {
      setStatus("Could not save changes in this browser. Check site storage or export the current run.");
    }
  }
  function save() {
    if (!current || !ready || records.length >= maxRuns) return;
    const run = { ...current, captured: new Date().toISOString(), label: label.trim() || current.source };
    persist([run, ...records], "Saved “" + run.label + "” in this browser.");
  }
  return (
    <section className="hz-panel ws-book">
      <div className="hz-head">
        <h3>Saved runs</h3><span className="hz-note">{records.length} / {maxRuns} · This browser</span>
      </div>
      <form onSubmit={(e) => { e.preventDefault(); save(); }}>
        <input aria-label="Run name" maxLength={64} placeholder={current?.source || "Run name"} value={label}
          onChange={(e) => name(e.target.value)} />
        <button type="submit" className="primary" disabled={!ready || !current || records.length >= maxRuns}>
          <BookmarkPlus size={15}/> Save run
        </button>
      </form>
      <div role="status" className="hz-note">{records.length >= maxRuns ? "Remove a run to make space." : status}</div>
      {selected ? (
        <>
          <label className="ws-label">Compare with
            <select value={chosen} onChange={(e) => { select(+e.target.value); request(false); setStatus(""); }}>
              {records.map((run, i) => <option key={run.captured} value={i}>{run.label} · {clock(run.valid, true)} PT</option>)}
            </select>
          </label>
          <p className="hz-note">{selected.source} · {selected.location}<br />
            {selected.model} · {selected.hours} h · {clock(selected.valid, true)} PT</p>
          {current && <Comparison current={current} saved={selected} us={us} />}
          <div className="hz-tools">
            <button className="control" onClick={() => {
              restore(selected.query);
              setStatus(selected.scene === "live" ? "Refreshing live weather for the saved location." : "Restored saved inputs.");
              request(false);
            }}><RotateCcw size={14}/> Reopen</button>
            {!confirm ? (
              <button className="control" onClick={() => request(true)}><Trash2 size={14}/> Remove</button>
            ) : <>
              <button className="control" onClick={() =>
                persist(records.filter((_, i) => i !== chosen), "Removed “" + selected.label + "”.")
              }>Confirm removal</button>
              <button onClick={() => request(false)}>Cancel</button>
            </>}
          </div>
          <p className="hz-note">Reopening recalculates the saved inputs. Live weather and mapped data can change.</p>
        </>
      ) : <p className="hz-note">Save this location and its model settings. Change a scenario, hour or fuel assumption to compare results here.</p>}
    </section>
  );
}

export default function Workstation(props: Props) {
  const book = useNotebook();
  const reader = useStudyReader(props.restore, props.us, props.play);
  return <>
    {reader.content}
    {props.timeline ? <Analysis {...props} book={book} timeline={props.timeline} importer={reader.button} /> :
    <div className="ws-layout">
      <div className="unavailable" role="status">
        {props.loading ? "Loading weather…" : <>
          <h3>Weather unavailable</h3>
          <p>No run can be saved until weather is available.</p>
          <button className="control" onClick={props.retry}>Retry weather</button>
        </>}
        {reader.button}
      </div>
      <Notebook book={book} restore={props.restore} us={props.us} ready={false} />
    </div>}
  </>;
}

function Analysis(props: Props & { timeline: Timeline; book: Book; importer: ReactNode }) {
  const { point, scene, source, settings, timeline, index, wet, spread, us, go, playing } = props;
  const { q, extra, thunder, payload } = useHazardOutlook(point, timeline, source, scene);
  const context = useCountyContext(point.lat, point.lon);
  const status = useFeed<{ version: string }>("status");
  const forecast = q.error ? undefined : q.data;
  const hazards = forecast?.hourly[index]?.hazards;
  const replay = scene === "replay";
  const model = replay ? "2d" : settings.model;
  const hours = props.elapsed ?? settings.duration;
  const stats = spread?.burned_area_acres_stats;
  const acres = hours === 0 && spread ? 0 : spread?.isochrones?.find((r) => r.hour === hours)?.burned_acres ??
    stats?.p50_median ?? spread?.spread_area_acres ?? spread?.burned_area_acres;
  const current = timeline.timeline[index];
  const place = point.name || (point.lat === 34.1408 && point.lon === -118.8062 ? "Malibu, CA" : context.county ? context.county.name + " County, CA" : "Selected point");
  const coordinates = point.lat.toFixed(4) + "° N, " + Math.abs(point.lon).toFixed(4) + "° W";
  const query = new URLSearchParams(props.query);
  if (!replay) {
    query.set("lat", String(point.lat));
    query.set("lon", String(point.lon));
  }
  if (!replay && model === "2d") query.set("elapsed", String(hours));
  const record: Snapshot = {
    label: source, captured: "", query: query.toString(), location: coordinates,
    scene, source, valid: current.timestamp, temp: current.temperature_c,
    wind: current.wind_speed_ms, humidity: current.humidity_pct, rain: current.precipitation_mm_hr,
    fwi: current.fwi, model: wet ? "Weather only" : models[model], hours,
    area: acres ?? null, clipped: !!spread?.grid_status?.boundary_reached,
    hazards: Object.fromEntries(Object.entries(hazards ?? {}).map(([k,v]) => [k, v.level])),
    county: context.county?.name, version: status.data?.version,
  };
  const ready = !playing && !status.isFetching && (wet || acres != null) && !context.loading && !q.isFetching &&
    !extra.isFetching && !thunder.isFetching && !!hazards;
  function exportStudy() {
    downloadJson({
      format: studyFormat,
      spread_request: wet ? null : spreadRequest(point, timeline, scene, index, settings),
      run: { ...record, captured: new Date().toISOString() },
      point, hour_index: index, settings: { ...settings, model: wet ? null : model },
      weather: timeline, spread: spread ?? null, hazards: { request: payload, result: forecast },
      county: context.county ?? null,
      units: { weather: "metric", area: "acres" },
      limitations: "Research scenarios only. County assignment is approximate. Use official alerts for safety decisions.",
    }, "california-study-" + scene + "-" + current.timestamp.slice(0, 10) + ".json");
  }
  return (
    <div className="hz ws">
      <header className="hz-head">
        <div>
          <span className="eyebrow">Modeling workstation</span>
          <h2>{place}</h2>
          <p>{coordinates} · {source} · {clock(current.timestamp, true)} PT</p>
        </div>
        <div className="hz-tools">
          <button className="control" onClick={props.choosePoint}><MapPin size={15} /> Change location</button>
          <button className="control" onClick={() => go("map")}>View map <ArrowUpRight size={14}/></button>
          {props.importer}
          <button className="control" disabled={!ready} onClick={exportStudy}>
            <Download size={15}/> Export study
          </button>
        </div>
      </header>
      <div className="ws-layout">
        <div className="ws-main">
          <div className="ws-weather">
            {[
              ["Temperature", temp(record.temp, us)], ["Humidity", round(record.humidity) + "%"],
              ["Wind", speed(record.wind, us)], ["Rain", rain(record.rain, us) + "/h"],
              ["Canadian FWI", round(record.fwi)], ["Fosberg FFWI", round(current.fosberg_ffwi)],
            ].map(([key, value]) => <div key={key}>{key}<strong>{value}</strong></div>)}
          </div>
          <WeatherTimeline rows={timeline.timeline} index={index} imperial={us}
            playing={playing} setPlaying={props.play} onSeek={props.seek} replay={replay} fireReplay={replay && !wet}/>
          <div className="ws-pair">
            <section className="hz-panel">
              <div className="hz-head">
                <h3>{wet ? "Weather replay" : "Modeled spread"}</h3>
                {!wet && <button className="ws-link" onClick={props.openSettings}>Edit model <ArrowUpRight size={14}/></button>}
              </div>
              {wet ? <p>This atmospheric river replay covers weather and hazards only.</p> :
                !spread ? <p role="status">{props.spreadFailed ? "Spread calculation failed. Check inputs or retry from Map." : "Computing spread…"}</p> : <>
                  <p>{record.model} · {hours} h {stats ? "median area" : "burned area"}</p>
                  <div className="ws-area">{acres == null ? "—" : area(acres, us)}</div>
                  {stats && <div className="hz-note">P10 – P90 · {area(stats.p10, us)} – {area(stats.p90, us)} · {spread.ensemble_members} runs</div>}
                  <SpreadStatus spread={spread} us={us} />
                  <SpreadLimits spread={spread} hasBreaks={model === "2d" && !!settings.fuelBreaks.length} review={props.openSettings}/>
                </>}
              <button className="ws-link" onClick={() => go("backtest")}>Review historical tests <ArrowUpRight size={14}/></button>
            </section>
            {context.loading ? <div role="status">Checking county history…</div> :
              <CountyContext county={context.county} us={us} open={() => go("climate")}/>}
          </div>
          <section className="hz-panel">
            <div className="hz-head">
              <h3>Hazards at {clock(record.valid)} PT</h3>
              <button className="ws-link" onClick={() => go("hazards")}>Open outlook <ArrowUpRight size={14}/></button>
            </div>
            {hazards ? (
              <div className="ws-levels">
                {Object.entries(hazards).map(([key, v]) => (
                  <div key={key} title={v.detail}>
                    <i data-level={v.level}/>{hazardNames[key] || v.label}
                    <span>{v.level === "unavailable" ? "No estimate" : v.level}</span>
                  </div>
                ))}
              </div>
            ) : q.error ? <button className="control" onClick={() => q.refetch()}>Retry hazards</button> : "Loading indicators…"}
            <small className="hz-note">Uses available inputs for this hour. Site overrides in Hazards apply only in that view.</small>
          </section>
        </div>
        <Notebook book={props.book} current={record} restore={props.restore} us={us} ready={ready} />
      </div>
      <small className="hz-note">Research use only. Use official alerts for safety decisions.</small>
    </div>
  );
}

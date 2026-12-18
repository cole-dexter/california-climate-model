import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  ArrowUpRight,
  Bell,
  ChevronRight,
  CircleAlert,
  ExternalLink,
  Flame,
  LocateFixed,
  MapPin,
  Radar,
  RefreshCw,
  Satellite,
  Search,
  ShieldAlert,
  Wind,
} from "lucide-react";
import { MonitoredAddress, postJson } from "@/lib/api";
import { Point, temp } from "@/lib/observatory";
import { Conditions, Evidence, distance, Origin, Outlook, Scenario, stamp, useLocal } from "@/lib/local";
import { Forecast } from "./LocalForecast";
import { LocalMap } from "./LocalMap";
import "./local.css";

type Props = {
  point: Point;
  monitors: MonitoredAddress[];
  watchId: number | null;
  onSelect: (id: number | null) => void;
  onManage: () => void;
  onFind: () => void;
  imperial: boolean;
};
type Pick = (title: string, p: Origin) => void;

const reason: Record<string, string> = {
  source_unavailable:
    "No verified NOAA bulletin is available. Check the connection or try after the next issue.",
  missing_station: "The latest bulletin has no complete data for the assigned station.",
  distant_station: "The nearest eligible weather station is more than 60 km from the square’s center.",
  outside_mask: "This location is outside the mapped part of California.",
  outside_domain: "Choose a start within 10 km on continuous mapped terrain.",
  overlapping_origin: "The origin overlaps the neighborhood. Choose a starting point at least 1.2 km away.",
  nonburnable_origin:
    "The start falls on a mapped nonburnable cell. The model cannot represent structure fires.",
  unknown_fuel: "The selected start lacks a usable fuel classification.",
  missing_surface: "The surrounding terrain or fuel coverage is incomplete.",
  inputs_unavailable: "A verified forecast or mapped input is missing.",
  weather_window: "This bulletin ends too early for a full six-hour run.",
  busy: "A scenario is already running. Try again shortly.",
};
const body = (p: Point) => ({ latitude: p.lat, longitude: p.lon });
const noData = "No verified result is available. Check the local service.";

function useDisplayTime() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const update = () => setNow(Date.now());
    const timer = window.setInterval(update, 15_000);
    document.addEventListener("visibilitychange", update);
    window.addEventListener("focus", update);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
      window.removeEventListener("focus", update);
    };
  }, []);
  return now;
}

// Two polling periods plus a short grace interval. A laptop may have been asleep.
function recent(iso: string, now: number) {
  const age = now - Date.parse(iso);
  return age >= -120_000 && age <= 720_000;
}

function PointConditions({ point, imperial, now }: { point: Point; imperial: boolean; now: number }) {
  const check = useMutation({
    mutationFn: () => postJson<Conditions>("/api/v1/local/conditions", body(point)),
  });
  const details = check.data;
  const current = details && recent(details.evaluated_at, now);
  const remaining = details
    ? [...details.nws_current, ...details.nws_upcoming].filter((b) => Date.parse(b.expires) > now)
    : [];
  const forecast = current && details.current_weather;
  return (
    <section className="lc-panel lc-official">
      <div className="lc-line">
        <h2>
          <ShieldAlert /> Official weather alerts
        </h2>
        <button className="lc-plain" disabled={check.isPending} onClick={() => check.mutate()}>
          <LocateFixed />
          {check.isPending ? "Checking…" : "Check this point"}
        </button>
      </div>
      <p>This optional check shares coordinates with NOAA and Open-Meteo. It sends no notifications.</p>
      {check.isError && (
        <p role="alert" className="lc-warn">
          {noData}
        </p>
      )}
      {details && (
        <div className="lc-check" aria-live="polite">
          <p>
            Checked {stamp(details.evaluated_at)} ·{" "}
            {details.feeds.nws?.supplemental ? "NOAA backup map" : "NWS"}
          </p>
          {!current && (
            <p className="lc-warn">
              This check is out of date. Check this point again for current bulletins and conditions.
            </p>
          )}
          {!details.coverage_complete && (
            <p className="lc-warn">Partial feed coverage. Verify current bulletins directly.</p>
          )}
          {details.feeds.nws?.status !== "live" ? (
            <p>NWS point check unavailable.</p>
          ) : (
            current && !remaining.length && <p>No unexpired bulletins in the last check.</p>
          )}
          {remaining.map((b, i) => (
            <div key={i}>
              <b>
                {!current ? "At last check · " : Date.parse(b.onset) > now ? "Upcoming · " : ""}
                {b.event}
              </b>
              <p>
                {b.onset ? stamp(b.onset) + " – " : "Through "}
                {stamp(b.expires)}
              </p>
              <a target="_blank" rel="noreferrer" href={b.url}>
                {b.issuer} <ExternalLink />
              </a>
            </div>
          ))}
          {forecast && (
            <p>
              Temperature {forecast?.temperature != null ? temp(forecast.temperature, imperial) : "—"} ·
              Humidity {forecast?.humidity != null ? forecast.humidity + "%" : "—"} · Fire weather index{" "}
              {forecast?.fwi ?? "—"} · US AQI {details.air_quality?.us_aqi ?? "—"}
            </p>
          )}
        </div>
      )}
      <div className="lc-links">
        <a href="https://www.fire.ca.gov/incidents" target="_blank" rel="noreferrer">
          CAL FIRE incidents <ExternalLink />
        </a>
        <a href="https://www.weather.gov/" target="_blank" rel="noreferrer">
          Weather.gov <ExternalLink />
        </a>
        <a
          href="https://www.caloes.ca.gov/office-of-the-director/operations/warning-center/california-public-alert-warning-system/"
          target="_blank"
          rel="noreferrer"
        >
          Cal OES <ExternalLink />
        </a>
      </div>
    </section>
  );
}

const support: Record<string, string> = {
  multiple_satellites: "Multiple satellites",
  repeated: "Repeated scans",
  single_scan: "One scan",
};
const sourceLabels: Record<string, string> = {
  unavailable: "Unavailable",
  no_recent_sample: "No recent sample",
  limited: "Limited",
  received: "Received",
};
function Signals({ data, imperial, pick }: { data: Evidence; imperial: boolean; pick: Pick }) {
  const [more, showMore] = useState(false);
  const limit = more ? 60 : 3;
  const count = data.reports.length + data.signals.length;
  return (
    <>
      <div className="lc-line">
        <h2>
          <Radar /> Nearby activity
        </h2>
        <span className={data.status === "received" ? "lc-stamp" : "lc-warn"}>
          {data.status === "received"
            ? "Feeds received"
            : data.status === "partial"
              ? "Partial coverage"
              : "Feeds unavailable"}
        </span>
      </div>
      <p>
        Within {distance(data.radius_km, imperial)} · checked {stamp(data.checked_at)}
      </p>
      <div className="lc-stream">
        <h3>
          <Flame /> Agency reports
        </h3>
        {!data.reports.length && (
          <p>{data.status === "unavailable" ? "No current data." : "No qualifying reports returned."}</p>
        )}
        {data.reports.slice(0, limit).map((r, i) => (
          <div className="lc-event" key={r.event_id + i}>
            <div>
              <b>{r.name}</b>
              <p>
                {r.providers.map((v) => (v === "nifc" ? "NIFC candidate" : "CAL FIRE")).join(" · ")} ·{" "}
                {distance(r.distance_miles * 1.609344, imperial)}
              </p>
            </div>
            {r.distance_miles * 1.609344 <= 10 && (
              <button
                className="lc-link"
                onClick={() =>
                  pick("Report point · " + r.name, {
                    origin_latitude: r.latitude,
                    origin_longitude: r.longitude,
                  })
                }
              >
                Test point <ChevronRight />
              </button>
            )}
          </div>
        ))}
        {data.older_candidates > 0 && (
          <p className="lc-warn">{data.older_candidates} older or undated candidate reports excluded.</p>
        )}
        <h3>
          <Satellite /> Unconfirmed heat
        </h3>
        {!data.signals.length && (
          <p>{data.status === "unavailable" ? "No current data." : "No nearby heat clusters returned."}</p>
        )}
        {data.signals.slice(0, limit).map((s, i) => (
          <div className="lc-event" key={s.latest + i}>
            <details>
              <summary>
                {support[s.support]} · {distance(s.distance_km, imperial)} · {stamp(s.latest)}
              </summary>
              <p>
                {s.latitude.toFixed(3)}, {s.longitude.toFixed(3)} · {s.pixels} pixels
              </p>
              {s.examples.map((p) => (
                <p key={p.code}>
                  {data.sources[p.code].name} · {p.quality} · observed {stamp(p.observed_at)}
                  {p.published && " · posted " + stamp(p.published)} · received {stamp(p.retrieved_at)}
                </p>
              ))}
              {s.nearby_report && <p>Near {s.nearby_report.name}. The report could be unrelated.</p>}
            </details>
            {s.distance_km <= 10 && (
              <button
                className="lc-link"
                onClick={() =>
                  pick("Thermal point · " + stamp(s.latest), {
                    origin_latitude: s.latitude,
                    origin_longitude: s.longitude,
                  })
                }
              >
                Test point <ChevronRight />
              </button>
            )}
          </div>
        ))}
      </div>
      {count > 0 && (data.reports.length > 3 || data.signals.length > 3) && (
        <button className="lc-link" onClick={() => showMore(!more)}>
          {more ? "Show fewer" : "Show all returned"}
        </button>
      )}
      {data.truncated && (
        <p className="lc-warn">The results reached the display limit. Other sources may be present.</p>
      )}
      <p className="lc-caption">
        Heat can have other causes. Clouds, gaps between overpasses and reporting delays can hide a fire.
        Empty results cannot rule one out.
      </p>
      <details>
        <summary>Source status and timing</summary>
        {Object.entries(data.sources).map(([key, s]) => (
          <div className="lc-feed" key={key}>
            <b>{s.name}</b> · {sourceLabels[s.status]}
            {s.matches !== null && " · " + s.matches + " nearby"}
            <p>
              {s.retrieved_at && "Received " + stamp(s.retrieved_at)}
              {s.latest && " · latest sample " + stamp(s.latest)}
            </p>
          </div>
        ))}
        <p>
          GOES scans cover up to 30 minutes, VIIRS detections up to 12 hours. Clusters group pixels within 2
          km and 90 minutes of their newest member. Selected incident points can differ from the fire front.
        </p>
      </details>
    </>
  );
}

function WhatIf({
  point,
  chosen,
  imperial,
}: {
  point: Point;
  chosen: { name: string; origin: Origin } | null;
  imperial: boolean;
}) {
  const run = useMutation({
    mutationFn: () => postJson<Scenario>("/api/v1/local/scenario", { ...body(point), ...chosen?.origin }),
  });
  const result = run.data;
  return (
    <section className="lc-panel lc-whatif">
      <div className="lc-line">
        <h2>
          <Wind /> Hypothetical spread
        </h2>
        <span className="lc-tag">Scenario only</span>
      </div>
      <p>
        Would a new start reach within {distance(1, imperial)} of this location under different winds and fuel
        moisture? A point scenario cannot reconstruct a fire already in progress.
      </p>
      <div className="lc-line lc-run">
        <span>
          {chosen?.name ??
            "Choose a start within " + distance(10, imperial) + " on the grid or in nearby activity."}
        </span>
        <button className="lc-plain" disabled={!chosen || run.isPending} onClick={() => run.mutate()}>
          {run.isPending ? "Running…" : "Run 12 scenarios"} <ArrowUpRight />
        </button>
      </div>
      {run.isError && (
        <p role="alert" className="lc-warn">
          {noData}
        </p>
      )}
      {result && (
        <div aria-live="polite">
          {!result.results ? (
            <p className="lc-warn">{reason[result.status] ?? noData}</p>
          ) : (
            <>
              <p>
                Start {stamp(result.start!)} · {result.station} · {distance(result.distance_km!, imperial)}{" "}
                away
              </p>
              <table>
                <caption>Scenarios by time from hypothetical start</caption>
                <thead>
                  <tr>
                    <th>By</th>
                    <th>Reached</th>
                    <th>Unresolved</th>
                    <th>Didn’t reach</th>
                  </tr>
                </thead>
                <tbody>
                  {result.results.map((r) => (
                    <tr key={r.hour}>
                      <td>{r.hour} h</td>
                      <td>{r.reached}</td>
                      <td>{r.unresolved}</td>
                      <td>{r.not_reached_in_window}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p>
                Unresolved scenarios left the terrain grid. These counts cannot establish a probability of
                arrival or a safe distance.
              </p>
            </>
          )}
        </div>
      )}
      <p className="lc-caption">
        2016 fuel map · 250 m spacing · no suppression or structure spread. Never use these runs for
        evacuation timing.
      </p>
    </section>
  );
}

function Dashboard({ point, imperial, radius }: { point: Point; imperial: boolean; radius: number }) {
  const now = useDisplayTime();
  const [chosen, choose] = useState<{ name: string; origin: Origin } | null>(null);
  const scenario = useRef<HTMLDivElement>(null);
  const grid = useLocal<Outlook>(point, "outlook", { fetch: false });
  const outlook = useLocal<Outlook>(point, "outlook");
  const signals = useLocal<Evidence>(point, "signals", { radius_km: radius });
  const tooOld =
    outlook.data?.forecast &&
    (!recent(outlook.data.generated_at, now) || Date.parse(outlook.data.forecast.end) <= now);
  const d = outlook.isError || tooOld ? undefined : outlook.data;
  const context = outlook.data?.context ?? grid.data?.context;
  const observations =
    signals.data && !signals.isError && recent(signals.data.checked_at, now) ? signals.data : null;
  const activity = useRef<HTMLElement>(null);
  const official = useRef<HTMLDivElement>(null);
  const pending = outlook.isFetching || signals.isFetching;
  const pick: Pick = (name, origin) => {
    choose({ name, origin });
    requestAnimationFrame(() => {
      scenario.current?.focus({ preventScroll: true });
      scenario.current?.scrollIntoView({ block: "center" });
    });
  };
  return (
    <>
      <div className="lc-line lc-strip">
        <p>
          <CircleAlert /> Use local authorities for emergency instructions. No notifications are sent from
          this view.
        </p>
        <button
          className="lc-link"
          disabled={pending}
          onClick={() => {
            outlook.refetch();
            signals.refetch();
            grid.refetch();
          }}
        >
          <RefreshCw className={pending ? "animate-spin" : ""} />
          {pending ? "Checking sources…" : "Refresh sources"}
        </button>
      </div>
      <div className="lc-jumps">
        <button onClick={() => activity.current?.focus()}>
          <Radar />
          <span>Nearby activity</span>
          {observations && observations.status !== "unavailable" ? (
            <span>
              {observations.reports.length} agency {observations.reports.length === 1 ? "point" : "points"} ·{" "}
              {observations.signals.length} heat {observations.signals.length === 1 ? "signal" : "signals"}
              {observations.status === "partial" ? " · partial data" : ""}
            </span>
          ) : (
            <span>{signals.isPending ? "Checking…" : "No current data"}</span>
          )}
          <ChevronRight />
        </button>
        <button onClick={() => official.current?.focus()}>
          <ShieldAlert /> Official weather alerts <ChevronRight />
        </button>
      </div>
      <div className="lc-layout">
        {d?.forecast && context ? (
          <Forecast
            key={d.forecast.start + d.forecast.end}
            data={d}
            forecast={d.forecast}
            context={context}
            imperial={imperial}
          />
        ) : (
          <section className="lc-panel lc-standby">
            <div className="lc-eyebrow">Wildfire discovery · 24 h</div>
            <h2>{outlook.isPending ? "Checking NOAA guidance…" : "Forecast unavailable"}</h2>
            <p role="status">
              {outlook.isPending
                ? "Looking for a complete, time-stamped bulletin."
                : tooOld
                  ? "The saved display has expired. Refresh sources and check your server clock."
                  : (reason[d?.status ?? ""] ?? noData)}
            </p>
            {!outlook.isPending && <p>Missing data is never counted as low risk.</p>}
            {context && (
              <p>
                {context.station.name} · {distance(context.station.distance_from_center_km, imperial)} from
                the center of this 20 km square
              </p>
            )}
          </section>
        )}
        {context ? (
          <LocalMap context={context} imperial={imperial} onPick={pick} />
        ) : (
          <section className="lc-panel lc-standby">
            <h2>Local map</h2>
            <p>{grid.isPending ? "Reading local terrain…" : "No mapped coverage available here."}</p>
          </section>
        )}
      </div>
      <div className="lc-layout lc-bottom">
        <section className="lc-panel" ref={activity} tabIndex={-1} aria-label="Nearby observations">
          {observations ? (
            <Signals data={observations} pick={pick} imperial={imperial} />
          ) : (
            <p role="status">
              {signals.isPending
                ? "Checking satellites and agency reports…"
                : "Live observations unavailable. Check official sources."}
            </p>
          )}
        </section>
        <div className="lc-stack">
          <div tabIndex={-1} ref={official} aria-label="Point weather and official sources">
            <PointConditions point={point} imperial={imperial} now={now} />
          </div>
          <div tabIndex={-1} ref={scenario} aria-label="Scenario setup">
            <WhatIf key={JSON.stringify(chosen)} chosen={chosen} point={point} imperial={imperial} />
          </div>
        </div>
      </div>
    </>
  );
}

export default function LocalOutlook({
  point,
  monitors,
  watchId,
  onSelect,
  onManage,
  onFind,
  imperial,
}: Props) {
  const monitor = monitors.find((m) => m.id === watchId);
  const here = monitor ? { lat: monitor.latitude, lon: monitor.longitude, name: monitor.label } : point;
  const radius = monitor ? Math.min(150, monitor.wildfire_radius_miles * 1.609344) : 40;
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [here.lat, here.lon]);
  return (
    <div className="local-view">
      <header className="lc-line lc-heading">
        <div>
          <div className="lc-eyebrow">California · Pacific time</div>
          <h1>Local fire outlook</h1>
        </div>
        <div className="lc-actions">
          <label>
            <MapPin />
            <select
              aria-label="Outlook location"
              value={monitor?.id ?? ""}
              onChange={(e) => onSelect(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">
                Map · {point.name ?? `${point.lat.toFixed(3)}, ${point.lon.toFixed(3)}`}
              </option>
              {monitors.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
          </label>
          <button className="lc-plain" onClick={onFind}>
            <Search /> Find
          </button>
          <button className="lc-plain" onClick={onManage}>
            <Bell /> Manage monitors
          </button>
        </div>
      </header>
      {monitor && monitor.wildfire_radius_miles * 1.609344 > 150 && (
        <p className="lc-warn">
          This view covers up to 150 km. The saved incident radius still applies to monitor checks.
        </p>
      )}
      <Dashboard key={`${here.lat}/${here.lon}/${radius}`} point={here} radius={radius} imperial={imperial} />
    </div>
  );
}

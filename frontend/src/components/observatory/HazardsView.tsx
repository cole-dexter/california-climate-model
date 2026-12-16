import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Download, SlidersHorizontal, MapPin, Radio, ChevronDown } from "lucide-react";
import { clock, Point, round, Scene, temp, Timeline, useFeed } from "@/lib/observatory";
import { postJson } from "@/lib/api";
import { downloadJson } from "@/lib/utils";
import { HazardValidation } from "./HazardValidation";
import "./hazards.css";

type Level = "unavailable" | "low" | "elevated" | "high" | "extreme";
export type Indicator = {
  level: Level;
  label: string;
  value: number | null;
  unit: string;
  detail: string;
  metrics: Record<string, number | null>;
  missing: string[];
};
type Result = {
  hourly: { timestamp: string; hazards: Record<string, Indicator> }[];
  summary: Record<string, Indicator & { timestamp: string; available_hours: number }>;
  limitations: string[];
};
type Observations = {
  environment: Record<string, number>;
  as_of: string;
  mode: string;
  sources: {
    name: string;
    id: string;
    count: number;
    url: string;
    detail: string;
    status: string;
  }[];
  observations: {
    source: string;
    site: string;
    observed_at: string;
    available_at?: string;
    time_basis?: string;
    distance_km: number;
    values: Record<string, number>;
  }[];
};
type Extras = {
  status: string;
  source: string;
  timeline: {
    timestamp: string;
    ivt_kg_m_s?: number;
    mixing_height_m?: number;
    pm25_ug_m3?: number;
    precipitation_probability_pct?: number;
  }[];
};
type Props = {
  point: Point;
  timeline: Timeline;
  source: string;
  scene: Scene;
  us: boolean;
  initialHour?: number;
  onMap: (n: number) => void;
};
export const hazardNames: Record<string, string> = {
  flash_flood: "Flash flooding",
  atmospheric_river: "Atmospheric river",
  debris_flow: "Postfire debris flow",
  heat: "Extreme heat",
  overnight_heat: "Overnight heat",
  dry_lightning: "Dry lightning",
  smoke: "Smoke & particles",
  compound: "Heat, wind & drought",
};
const levels: Level[] = ["low", "elevated", "high", "extreme", "unavailable"];
const inputs: [string, string, number, number][] = [
  ["soil_saturation_pct", "Soil saturation (%)", 0, 100],
  ["snow_water_equivalent_mm", "Snow water (mm)", 0, 15000],
  ["streamflow_cms", "Flow (m³/s)", 0, 1000000],
  ["bankfull_cms", "Bankfull flow (m³/s)", 0.001, 1000000],
  ["antecedent_rain_24h_mm", "Prior rainfall (mm / 24 h)", 0, 5000],
  ["ivt_kg_m_s", "Vapor transport (kg/m/s)", 0, 10000],
  ["burn_age_months", "Burn age (months)", 0, 2400],
  ["burn_severity_pct", "Moderate or high burn (%)", 0, 100],
  ["slope_deg", "Slope (°)", 0, 90],
  ["drought_category", "Drought category (0–4)", 0, 4],
  ["lightning_probability_pct", "Lightning chance (%)", 0, 100],
  ["smoke_emission_g_s", "PM2.5 emissions (g/s)", 0, 10000000],
  ["mixing_height_m", "Mixing depth (m)", 1, 20000],
  ["background_pm25_ug_m3", "Background PM2.5 (µg/m³)", 0, 100000],
];
const label = (key: string) =>
  key
    .replace(/_ug_m3$/, " (µg/m³)")
    .replace(/_kg_m_s$/, " (kg/m/s)")
    .replace(/_cms$/, " (m³/s)")
    .replace(/_ms$/, " (m/s)")
    .replace(/_pct$/, " (%)")
    .replace(/_c$/, " (°C)")
    .replace(/_deg$/, " (°)")
    .replace(/_(km|m|mm|mw|j)$/, " ($1)")
    .replaceAll("_", " ");
const format = (v: Indicator, us: boolean) =>
  v.value === null ? "No estimate" : v.unit === "°C" ? temp(v.value, us) : round(v.value, 2) + " " + v.unit;
const example: Record<string, number> = {
  soil_saturation_pct: 65,
  snow_water_equivalent_mm: 0,
  streamflow_cms: 12,
  bankfull_cms: 40,
  ivt_kg_m_s: 350,
  burn_age_months: 12,
  burn_severity_pct: 45,
  slope_deg: 27,
  drought_category: 2,
  lightning_probability_pct: 15,
  smoke_emission_g_s: 28,
  mixing_height_m: 650,
  background_pm25_ug_m3: 8,
};
function ObservationTimes({ item }: { item: Observations["observations"][number] }) {
  const satellite = item.source === "goes" || item.source === "glm";
  const posted = item.available_at;
  const delay = posted ? (Date.parse(posted) - Date.parse(item.observed_at)) / 1000 : NaN;
  const utc = (t: string) =>
    Number.isFinite(Date.parse(t)) ? new Date(t).toISOString().replace("T", " ").replace(".000Z", "Z") : t;
  return (
    <div className="hz-clock">
      <span>
        {satellite ? "Scan ended" : "Observed"}{" "}
        <time dateTime={item.observed_at}>{utc(item.observed_at)}</time>
      </span>
      {posted && (
        <span>
          {satellite ? "Cloud posting" : (item.time_basis ?? "Record updated")}{" "}
          <time dateTime={posted}>{utc(posted)}</time>
          {satellite && Number.isFinite(delay) && delay >= 0 && <strong> · +{round(delay, 1)} s</strong>}
        </span>
      )}
    </div>
  );
}

function Evidence({
  data,
  loading,
  refresh,
  live,
  reserve,
  setReserve,
}: {
  data?: Observations;
  loading: boolean;
  refresh: () => void;
  live: boolean;
  reserve: number;
  setReserve: (seconds: number) => void;
}) {
  return (
    <details className="hz-panel hz-evidence">
      <summary>
        <Radio size={17} /> Nearby observations{" "}
        <span>
          {loading
            ? "Checking sources…"
            : data
              ? data.observations.length + " records · " + data.mode
              : "No response"}
        </span>
        <ChevronDown size={16} />
      </summary>
      {live && (
        <label className="hz-reserve">
          Processing time after GOES or GLM posting
          <select value={reserve} onChange={(event) => setReserve(Number(event.target.value))}>
            <option value="0">Use latest available scan</option>
            <option value="60">Allow 1 minute</option>
            <option value="300">Allow 5 minutes</option>
            <option value="900">Allow 15 minutes</option>
          </select>
        </label>
      )}
      {!data && !loading && (
        <button className="control" onClick={refresh}>
          Retry sources
        </button>
      )}
      {data && (
        <>
          <p className="hz-note">
            Within 50 km · {data.as_of} ·{" "}
            {data.mode === "live"
              ? "Station readings may differ from the selected point."
              : "Archived observations are for inspection only. The timeline uses its own weather."}
          </p>
          <div className="hz-sources">
            {data.sources.map((s) => (
              <details key={s.id}>
                <summary>
                  {s.name} <span>{s.count ? s.count + " records" : label(s.status)}</span>
                </summary>
                <p>
                  {s.detail}{" "}
                  <a href={s.url} target="_blank" rel="noreferrer">
                    Source ↗
                  </a>
                </p>
                {data.observations
                  .filter((o) => o.source === s.id)
                  .map((o, i) => (
                    <div key={i} className="hz-observation">
                      <b>
                        {o.site} · {round(o.distance_km)} km
                      </b>{" "}
                      <ObservationTimes item={o} />
                      {Object.entries(o.values)
                        .map(
                          ([k, v]) =>
                            label(k) +
                            " " +
                            (typeof v === "number"
                              ? Math.abs(v) > 0 && Math.abs(v) < 0.001
                                ? v.toExponential(3)
                                : round(v, 3)
                              : v),
                        )
                        .join(" · ")}
                    </div>
                  ))}
              </details>
            ))}
          </div>
          <button className="control" onClick={() => downloadJson(data, "nearby-observations.json")}>
            <Download size={15} /> Export evidence
          </button>
        </>
      )}
    </details>
  );
}

export function useHazardOutlook(
  point: Point,
  timeline: Timeline,
  source: string,
  scene: Scene,
  overrides: Record<string, number> = {},
) {
  const live = scene === "live";
  const coords = "latitude=" + point.lat + "&longitude=" + point.lon;
  const extra = useFeed<Extras>(live ? "hazards/weather?" + coords : null, true);
  const thunder = useFeed<{
    periods: { start: string; end: string; thunder_pct: number }[];
    url?: string;
    updated?: string;
  }>(live ? "hazards/thunder?" + coords : null, true);
  const enriched = new Map(extra.data?.timeline?.map((h) => [Date.parse(h.timestamp), h]));
  const payload = {
    latitude: point.lat,
    longitude: point.lon,
    source,
    timeline: timeline.timeline.map((h) => {
      const end = Date.parse(h.timestamp);
      const e = enriched.get(end);
      const period = thunder.data?.periods?.find(
        (p) => Date.parse(p.start) <= end - 3600000 && end <= Date.parse(p.end),
      );
      return {
        ...h,
        ivt_kg_m_s: overrides.ivt_kg_m_s ?? e?.ivt_kg_m_s,
        mixing_height_m: overrides.mixing_height_m ?? e?.mixing_height_m,
        pm25_ug_m3: overrides.smoke_emission_g_s != null ? undefined : e?.pm25_ug_m3,
        precipitation_probability_pct: e?.precipitation_probability_pct,
        thunder_period_pct: period?.thunder_pct,
      };
    }),
    environment: overrides,
  };
  const q = useQuery({
    queryKey: ["hazards", payload],
    queryFn: ({ signal }) => postJson<Result>("/api/v1/hazards/outlook", payload, signal),
    staleTime: 120000,
  });
  return { q, extra, thunder, payload, coords };
}

export default function HazardsView({ point, timeline, source, scene, us, initialHour, onMap }: Props) {
  const live = scene === "live";
  const [validation, setValidation] = useState(false);
  const [active, select] = useState("compound");
  const [hour, seek] = useState<number | null>(initialHour ?? null);
  const [overrides, setOverrides] = useState<Record<string, number>>({});
  const [draft, setDraft] = useState<Record<string, number>>({});
  const [showForm, setShowForm] = useState(false);
  const { q, extra, thunder, payload, coords } = useHazardOutlook(point, timeline, source, scene, overrides);
  const [reserve, setReserve] = useState(0);
  const nearby = useFeed<Observations>(
    "environment/nearby?" +
      coords +
      "&radius_km=50&live=" +
      live +
      (live && reserve ? "&satellite_processing_seconds=" + reserve : ""),
    live,
  );
  const result = q.data;
  const peak = result?.summary[active];
  const n =
    hour != null && result?.hourly[hour]
      ? hour
      : Math.max(0, result?.hourly.findIndex((h) => h.timestamp === peak?.timestamp) ?? 0);
  const frame = result?.hourly[n];
  const item = frame?.hazards[active];
  const manual = Object.keys(overrides).length > 0;
  const suggestions = nearby.data?.environment ?? {};
  const review = () => {
    setDraft(overrides);
    setShowForm(!showForm);
  };
  const views = (
    <div className="switcher w-fit" role="group" aria-label="Hazard view">
      <button aria-pressed={!validation} onClick={() => setValidation(false)}>
        Outlook
      </button>
      <button aria-pressed={validation} onClick={() => setValidation(true)}>
        Forecast validation
      </button>
    </div>
  );
  if (validation) {
    return (
      <div className="hz">
        {views}
        <HazardValidation us={us} />
      </div>
    );
  }
  return (
    <div className="hz">
      {views}
      <header className="hz-head">
        <div>
          <h2>Hazard outlook</h2>
          <p>
            <MapPin size={15} />{" "}
            {point.name ?? point.lat.toFixed(3) + "° N, " + Math.abs(point.lon).toFixed(3) + "° W"} · {source}{" "}
            · {clock(timeline.timeline[0].timestamp, true)} PT
          </p>
        </div>
        <div className="hz-tools">
          <button className="control" aria-expanded={showForm} onClick={review}>
            <SlidersHorizontal size={16} /> Site inputs
            {manual ? " · " + Object.keys(overrides).length : ""}
          </button>
          <button
            aria-label="Download hazard outlook"
            className="control"
            disabled={!result}
            onClick={() =>
              downloadJson(
                {
                  request: payload,
                  result,
                  thunder: thunder.data,
                  supplementary: extra.data,
                },
                "hazard-outlook.json",
              )
            }
          >
            <Download size={16} />
          </button>
        </div>
      </header>
      {showForm && (
        <form
          className="hz-panel"
          onSubmit={(event) => {
            event.preventDefault();
            setOverrides(draft);
            setShowForm(false);
            seek(null);
          }}
        >
          <h3>Site inputs</h3>
          <p className="hz-note">
            These assumptions apply across the timeline. Blank fields use available weather or remain unknown.
            Changes reset when you leave this view.
          </p>
          <div className="hz-inputs">
            {inputs.map(([k, title, min, max]) => (
              <label key={k}>
                {title}
                <input
                  type="number"
                  min={min}
                  max={max}
                  step={k === "drought_category" ? 1 : "any"}
                  value={draft[k] ?? ""}
                  placeholder="Optional"
                  onChange={(e) => {
                    const next = { ...draft };
                    if (e.target.value === "") delete next[k];
                    else next[k] = Number(e.target.value);
                    setDraft(next);
                  }}
                />
              </label>
            ))}
          </div>
          {live && !!Object.keys(suggestions).length && (
            <p className="hz-note">
              Check basin alignment first.{" "}
              {Object.entries(suggestions)
                .map(([k, v]) => label(k) + " " + round(v, 2))
                .join(" · ")}{" "}
              <button type="button" onClick={() => setDraft({ ...draft, ...suggestions })}>
                Use nearby readings
              </button>
            </p>
          )}
          <div className="hz-tools">
            <button className="primary" type="submit">
              Apply inputs
            </button>
            {!live && (
              <button type="button" className="control" onClick={() => setDraft(example)}>
                Load sample values
              </button>
            )}
            <button type="button" className="control" onClick={() => setDraft({})}>
              Clear fields
            </button>
            <button className="control" type="button" onClick={review}>
              Cancel
            </button>
          </div>
        </form>
      )}
      <p className={"hz-note" + (manual ? " hz-warn" : "")}>
        {manual
          ? "Scenario with user-supplied site inputs. "
          : scene === "simulation"
            ? "Simulated weather. "
            : scene === "replay"
              ? "Reconstructed weather. "
              : "Forecast weather. "}
        Experimental thresholds only. Follow official warnings.{" "}
        {live &&
          (extra.isLoading
            ? "Checking additional forecasts…"
            : extra.data?.timeline?.length
              ? "Supplementary forecast · " + extra.data.source
              : "No supplementary forecast available.")}
      </p>
      {q.error && (
        <div className="notice">
          Unable to compute the outlook. <button onClick={() => q.refetch()}>Retry</button>
        </div>
      )}
      {q.isLoading && <p role="status">Calculating hourly indicators…</p>}
      {result && item && frame && peak && (
        <div className="hz-workspace">
          <section className="hz-panel">
            <div className="hz-head">
              <h3>Hourly conditions</h3>
              <div className="hz-key">
                {levels.map((l) => (
                  <span key={l}>
                    <i data-level={l} />
                    {l === "unavailable" ? "Missing" : l}
                  </span>
                ))}
              </div>
            </div>
            <div className="hz-row hz-axis">
              <span>Indicator</span>
              <div>
                {result.hourly.map((r, i) =>
                  [0, 1, 2, 3].some((t) => i === Math.round((t * (result.hourly.length - 1)) / 3)) ? (
                    <span key={i}>{clock(r.timestamp).replace(":00", "")}</span>
                  ) : null,
                )}
              </div>
              <span>Peak</span>
            </div>
            {Object.entries(result.summary).map(([k, summary]) => (
              <div key={k} className={"hz-row" + (k === active ? " hz-selected" : "")}>
                <button
                  aria-pressed={k === active}
                  onClick={() => {
                    select(k);
                    seek(null);
                  }}
                >
                  {hazardNames[k]}
                </button>
                <div className="hz-bars">
                  {result.hourly.map((r, i) => {
                    const a = r.hazards[k];
                    const title =
                      hazardNames[k] +
                      " · " +
                      clock(r.timestamp, true) +
                      " · " +
                      a.level +
                      " · " +
                      format(a, us);
                    return (
                      <button
                        type="button"
                        key={r.timestamp}
                        data-level={a.level}
                        title={title}
                        aria-label={title}
                        tabIndex={active === k && n === i ? 0 : -1}
                        aria-pressed={active === k && n === i}
                        onKeyDown={(e) => {
                          const j = i + (e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0);
                          if (i !== j && result.hourly[j]) {
                            e.preventDefault();
                            select(k);
                            seek(j);
                            (e.currentTarget.parentElement?.children[j] as HTMLElement)?.focus();
                          }
                        }}
                        onClick={() => {
                          select(k);
                          seek(i);
                        }}
                      />
                    );
                  })}
                </div>
                <span className="hz-max">{format(summary, us)}</span>
              </div>
            ))}
            <p className="hz-note">
              Select a row for its peak or a cell for an hour. Missing values reflect gaps in inputs or the
              observation window.
            </p>
          </section>
          <aside className="hz-panel" aria-live="polite">
            <div className="hz-head">
              <h3>{hazardNames[active]}</h3>
              <span className="hz-level">
                <i data-level={item.level} />
                {item.level}
              </span>
            </div>
            <p className="hz-note">
              {clock(frame.timestamp, true)} PT · {peak.available_hours} of {result.hourly.length} hours
              available
            </p>
            <div className="hz-value">{format(item, us)}</div>
            <p className="hz-note">{item.label}</p>
            <p>{item.detail}</p>
            {active === "dry_lightning" && thunder.data?.url && (
              <a href={thunder.data.url} target="_blank" rel="noreferrer" className="text-sm">
                NWS forecast · {clock(thunder.data.updated ?? "", true)} PT ↗
              </a>
            )}
            {!!item.missing.length && (
              <p className="hz-note hz-warn">Missing · {item.missing.map(label).join(", ")}</p>
            )}
            <dl>
              {Object.entries(item.metrics)
                .filter(([, v]) => v !== null)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{label(k)}</dt>
                    <dd>{round(v!, 3)}</dd>
                  </div>
                ))}
            </dl>
            <button className="control" onClick={() => onMap(n)}>
              View hour on map <ArrowUpRight size={16} />
            </button>
          </aside>
        </div>
      )}
      <Evidence
        data={
          !nearby.error && Array.isArray(nearby.data?.observations) && Array.isArray(nearby.data?.sources)
            ? nearby.data
            : undefined
        }
        loading={nearby.isLoading}
        refresh={() => nearby.refetch()}
        live={live}
        reserve={reserve}
        setReserve={setReserve}
      />
      {result && (
        <details className="hz-panel">
          <summary>
            Methods & limits <ChevronDown size={16} />
          </summary>
          {result.limitations.map((t) => (
            <p className="hz-note" key={t}>
              {t}
            </p>
          ))}
        </details>
      )}
    </div>
  );
}

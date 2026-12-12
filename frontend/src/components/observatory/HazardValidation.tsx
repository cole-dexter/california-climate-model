import { useState } from "react";
import { ChevronDown, Download } from "lucide-react";
import { round, useFeed } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";
import "./hazard-validation.css";

type Scores = {
  n: number;
  hits: number;
  misses: number;
  false_alarms: number;
  correct_negatives: number;
  mae: number | null;
  bias: number | null;
  precision_pct: number | null;
  recall_pct: number | null;
  csi_pct: number | null;
};
type Indicator = Scores & {
  key: string;
  label: string;
  unit: string;
  threshold: number;
  persistence?: Scores | null;
};
type Sample = {
  station_count: number;
  matched_hours: number;
  possible_hours: number;
  indicators: Indicator[];
};
type Event = Sample & {
  id: string;
  label: string;
  cycle: string;
  cutoff: string;
  stations: string[];
  latest_publication: string;
  observation_url: string;
};
type Study = Sample & {
  status: "available" | "unavailable";
  source: string;
  observation_source: string;
  event_count: number;
  lead_hours: [number, number];
  events: Event[];
  limitations: string[];
  flagged_pairs: number;
  without_maintenance_flags: Indicator[];
};

const pct = (value: number | null) => (value == null ? "—" : round(value) + "%");
const customary: Record<string, [string, number, number]> = {
  heat: ["°F", 1.8, 32],
  overnight_heat: ["°F", 1.8, 32],
  wind: ["mph", 2.23694, 0],
  rain: ["in/h", 1 / 25.4, 0],
  rain_3h: ["in / 3 h", 1 / 25.4, 0],
};
// Temperature differences convert by a scale factor alone. Only the cutoff has an offset.
function measure(item: Indicator, us: boolean, field: "threshold" | "mae" | "bias", scores: Scores = item) {
  const value = field === "threshold" ? item.threshold : scores[field];
  if (value == null) return "—";
  const [unit, scale, offset] = us && customary[item.key] ? customary[item.key] : [item.unit, 1, 0];
  const converted = value * scale + (field === "threshold" ? offset : 0);
  const digits = unit.startsWith("in") ? 3 : 2;
  const label =
    converted && Math.abs(converted) < 10 ** -digits
      ? converted.toLocaleString("en-US", { maximumSignificantDigits: 2 })
      : round(converted || 0, digits);
  return (field === "bias" && converted > 0 ? "+" : "") + label + " " + unit;
}

const pacific = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Los_Angeles",
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short",
});
function time(cycle: string, leadHours = 0) {
  return pacific.format(Date.parse(cycle) + leadHours * 3600000);
}

function Coverage({ study, event }: { study: Study; event?: Event }) {
  const sample = event ?? study;
  const [first, last] = study.lead_hours;
  const { matched_hours: matched, possible_hours: total } = sample;
  return (
    <section className="hz-panel hv-coverage" aria-label="Forecast timing and coverage">
      <div>
        <span>{event ? "Forecast cycle" : "Event sample"}</span>
        <strong>{event ? time(event.cycle) : round(study.event_count) + " event windows"}</strong>
        <small>{round(sample.station_count)} weather stations</small>
        {event?.cutoff && <small>Publication cutoff · {time(event.cutoff)}</small>}
      </div>
      <div>
        <span>Forecast lead</span>
        <strong>
          {first}–{last} hours after cycle start
        </strong>
        <small>
          {event
            ? "Valid " + time(event.cycle, first) + " to " + time(event.cycle, last)
            : "Choose a window to see forecast timing in Pacific time."}
        </small>
      </div>
      <div>
        <span>Matched station-hours</span>
        <strong>
          {round(matched)} of {round(total)} {total > 0 && <em>· {pct((100 * matched) / total)}</em>}
        </strong>
        <small>{round(total - matched)} excluded for missing data</small>
      </div>
    </section>
  );
}

function Comparison({
  item,
  chosen,
  select,
  us,
}: {
  item: Indicator;
  chosen: boolean;
  select: () => void;
  us: boolean;
}) {
  const { hits, misses, false_alarms: falseAlarms } = item;
  const largest = hits + Math.max(misses, falseAlarms);
  const threshold = "≥ " + measure(item, us, "threshold");
  return (
    <button
      className="hv-row"
      aria-pressed={chosen}
      aria-controls="hv-results"
      onClick={() => {
        select();
        if (window.matchMedia("(max-width: 940px)").matches) {
          requestAnimationFrame(() => document.getElementById("hv-results")?.focus());
        }
      }}
    >
      <span className="hv-name">
        {item.label}
        <small>{threshold}</small>
      </span>
      {largest > 0 ? (
        <span className="hv-pair">
          {(["Observed", "Forecast"] as const).map((label) => {
            const extra = label === "Observed" ? misses : falseAlarms;
            return (
              <span className="hv-track" key={label}>
                <span>{label}</span>
                <span className="hv-bar">
                  <span className="hv-hit" style={{ width: (hits / largest) * 100 + "%" }} />
                  <span
                    className={label === "Observed" ? "hv-miss" : "hv-false"}
                    style={{ width: (extra / largest) * 100 + "%" }}
                  />
                </span>
                <b>{round(hits + extra)}</b>
              </span>
            );
          })}
        </span>
      ) : (
        <span className="hv-empty">{item.n ? "Neither reached the threshold" : "No matched samples"}</span>
      )}
    </button>
  );
}

function Breakdown({ item, us }: { item: Indicator; us: boolean }) {
  const observed = item.hits + item.misses;
  const baseline = item.persistence;
  const unit =
    item.key === "overnight_heat"
      ? "station-nights"
      : item.key === "rain_3h"
        ? "3-hour windows"
        : "station-hours";
  const stats: [string, (sample: Scores) => string][] = [
    ["Paired " + unit, (s) => round(s.n)],
    ["Detection rate", (s) => pct(s.recall_pct)],
    ["Precision", (s) => pct(s.precision_pct)],
    ["Critical success index", (s) => pct(s.csi_pct)],
    ["Mean absolute error", (s) => measure(item, us, "mae", s)],
    ["Bias", (s) => measure(item, us, "bias", s)],
  ];
  return (
    <section
      id="hv-results"
      tabIndex={-1}
      className="hz-panel hv-detail"
      aria-label="Selected threshold results"
      aria-live="polite"
    >
      <h3>
        {item.label} ≥ {measure(item, us, "threshold")}
      </h3>
      {!item.n ? (
        <p className="hz-note">No complete {unit} for this selection.</p>
      ) : (
        <>
          <p>
            {observed ? (
              <>
                The forecast missed{" "}
                <strong>
                  {round(item.misses)} of {round(observed)}
                </strong>{" "}
                observed {unit} at or above the threshold.
              </>
            ) : (
              "No observation reached this threshold in the matched sample."
            )}
          </p>
          <table className="hv-matrix" aria-label="Observed and forecast outcomes">
            <thead>
              <tr>
                <th>Threshold</th>
                <th scope="col">Forecast ≥</th>
                <th scope="col">Forecast &lt;</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Observed ≥</th>
                <td className="hv-yes">
                  {round(item.hits)}
                  <small>Hits</small>
                </td>
                <td className="hv-no">
                  {round(item.misses)}
                  <small>Misses</small>
                </td>
              </tr>
              <tr>
                <th scope="row">Observed &lt;</th>
                <td className="hv-wrong">
                  {round(item.false_alarms)}
                  <small>False alarms</small>
                </td>
                <td>
                  {round(item.correct_negatives)}
                  <small>Both below</small>
                </td>
              </tr>
            </tbody>
          </table>
          <table className="hv-scores" aria-label="Forecast scores">
            <thead>
              <tr>
                <th>Score</th>
                <th scope="col">HRRR</th>
                {baseline && <th scope="col">Prior day</th>}
              </tr>
            </thead>
            <tbody>
              {stats.map(([title, format]) => (
                <tr key={title}>
                  <th scope="row">{title}</th>
                  <td>{format(item)}</td>
                  {baseline && <td>{format(baseline)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
          <small>
            Bias is forecast minus observed. A dash means the score is undefined.
            {baseline && " The baseline repeats the previous day’s readings at the same UTC hours."}
          </small>
        </>
      )}
      <button
        className="control hv-return"
        onClick={() => document.querySelector<HTMLButtonElement>(".hv-row[aria-pressed=true]")?.focus()}
      >
        Back to indicators ↑
      </button>
    </section>
  );
}

export function HazardValidation({ us }: { us: boolean }) {
  const report = useFeed<Study>("validation/hazards");
  const [eventId, selectEvent] = useState("");
  const [key, selectIndicator] = useState("");
  const study = report.data;
  if (report.isLoading) return <p role="status">Loading archived forecasts and station observations…</p>;
  if (!study || study.status !== "available" || !study.indicators?.length)
    return (
      <div className="notice" role="status">
        Hazard validation is unavailable. {study?.limitations?.[0]}
        <button disabled={report.isFetching} onClick={() => report.refetch()}>
          Retry validation
        </button>
      </div>
    );
  const event = study.events.find((row) => row.id === eventId);
  const indicators = (event ?? study).indicators;
  const active = indicators.find((row) => row.key === key) ?? indicators[0];
  const clean = study.without_maintenance_flags?.find((row) => row.key === active?.key);
  const years = study.events.map((row) => new Date(row.cycle).getUTCFullYear());
  return (
    <>
      <header className="hz-head hv-heading">
        <div>
          <h2>Hazard forecast validation</h2>
          <p>
            Archived HRRR forecasts compared with California station observations
            {years.length > 0 && " · " + Math.min(...years) + "–" + Math.max(...years)}
          </p>
        </div>
        <div className="hz-tools">
          <select
            aria-label="Event window"
            value={event?.id ?? ""}
            onChange={(e) => selectEvent(e.target.value)}
          >
            <option value="">All events</option>
            {study.events.map((e) => (
              <option key={e.id} value={e.id}>
                {e.label} · {e.cycle.slice(0, 4)}
              </option>
            ))}
          </select>
          <button
            className="control"
            aria-label="Download validation study"
            title="Download validation study"
            onClick={() => downloadJson(study, "hazard-validation.json")}
          >
            <Download size={16} />
          </button>
        </div>
      </header>
      <Coverage study={study} event={event} />
      <div className="hv-workspace">
        <section className="hz-panel" aria-label="Threshold comparison">
          <h3>At or above each threshold</h3>
          <p className="hz-note">
            Select an indicator to inspect errors. Each pair of bars shares its own scale.
          </p>
          <div className="hv-key">
            <span>
              <i className="hv-hit" />
              Hit
            </span>
            <span>
              <i className="hv-miss" />
              Miss
            </span>
            <span>
              <i className="hv-false" />
              False alarm
            </span>
          </div>
          {indicators.map((item) => (
            <Comparison
              key={item.key}
              item={item}
              us={us}
              chosen={item.key === active?.key}
              select={() => selectIndicator(item.key)}
            />
          ))}
          <p className="hz-note">
            Counts use paired station-hours, rolling three-hour periods or complete nights (10 PM–6 AM
            Pacific). Missing inputs are excluded.
          </p>
        </section>
        {active ? (
          <Breakdown item={active} us={us} />
        ) : (
          <p role="status">No matched indicators for this event.</p>
        )}
      </div>
      <p className="hz-note hz-warn">
        The archive tests HRRR weather forecasts. It cannot establish whether the outlook predicts flooding,
        ignitions or other impacts at your site.
      </p>
      <details className="hz-panel hv-method">
        <summary>
          Sources, scores & limits <ChevronDown size={16} />
        </summary>
        <p>
          <b>Forecast</b> · {study.source}
        </p>
        <p>
          <b>Observed</b> · {study.observation_source}
        </p>
        <p>
          Each station-hour pairs one forecast with an airport report for that hour. Heat exposure and the
          Fosberg Fire Weather Index use the same formulas on both sets of weather inputs. The study compares
          only forecasts published by the cutoff, before the first hour tested.
        </p>
        {event?.latest_publication && <p>Latest publication · {time(event.latest_publication)}</p>}
        {event?.observation_url && (
          <p>
            <a href={event.observation_url} target="_blank" rel="noreferrer">
              Station reports ↗
            </a>{" "}
            · {event.stations.join(", ")}
          </p>
        )}
        {!event && clean && (
          <p>
            {round(study.flagged_pairs)} station-hours have a maintenance flag on the current or previous day.
            Excluding those readings leaves {round(clean.n)} samples for {active.label.toLowerCase()}, with{" "}
            {round(clean.hits)} hits, {round(clean.misses)} misses and {round(clean.false_alarms)} false
            alarms.
          </p>
        )}
        <p>
          Detection rate is the share of observed threshold crossings the forecast caught. Precision is the
          share of forecast crossings that occurred. The critical success index divides hits by the sum of
          hits, misses and false alarms.
        </p>
        {study.limitations.map((text) => (
          <p className="hz-note" key={text}>
            {text}
          </p>
        ))}
      </details>
    </>
  );
}

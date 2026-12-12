import { useState } from "react";
import { ArrowUpRight, Download, RefreshCw } from "lucide-react";
import { useFeed } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";
import "./hazard-evidence.css";

type Score = {
  mae: number;
  bias: number;
  hits: number;
  misses: number;
  false_alarms: number;
  recall_pct: number | null;
};
type Indicator = {
  key: string;
  label: string;
  unit: string;
  threshold: number;
  n: number;
  candidate: Score;
  raw: Score;
  persistence: Score;
  mae_change: number;
  hit_changes: {raw:{gained:number; lost:number}};
};
type Fold = {
  cycle: string;
  training_cycles: number;
  last_training_cycle: string;
  indicators: Indicator[];
};
type Skill = {
  status: string;
  matched_hours: number;
  training_cycles: number;
  test_cycles: number;
  indicators: Indicator[];
  folds: Fold[];
  method: string;
  limitations: string[];
};
type Product = {
  key: string;
  title: string;
  url: string;
  kind: string;
  valid_at: string | null;
  status: string;
  detail: string;
  cycle?: string;
  readings: { label: string; value: number | string; unit: string }[];
};
type PointResult = {
  checked_at: string;
  available: number;
  sources: Product[];
};

const methods = [
  ["raw", "HRRR"],
  ["candidate", "Adjusted"],
  ["persistence", "Prior day"],
] as const;
const utc = (stamp: string) => stamp.slice(0, 16).replace("T", " ") + " UTC";
const number = (n: number) => n.toLocaleString("en-US");

function Comparison({ row }: { row: Indicator }) {
  const change = row.candidate.misses - row.raw.misses;
  const positives = row.raw.hits + row.raw.misses;
  const max = Math.max(...methods.map(([key]) => row[key].mae), 0.0001);
  return (
    <article>
      <h4>{row.label} · ≥{row.threshold} {row.unit}</h4>
      <p className="hz-note">{number(positives)} hours at or above threshold out of {number(row.n)} paired hours</p>
      <div className="ev-scroll">
        <table aria-label={row.label + " forecast comparison"}>
          <thead>
            <tr><th>Method</th><th>MAE</th><th>Bias</th><th>Hits</th><th>Misses</th><th>False alarms</th></tr>
          </thead>
          <tbody>
            {methods.map(([key, label]) => {
              const score = row[key];
              return (
                <tr key={key} className={key === "candidate" ? "ev-active" : ""}>
                  <th scope="row">{label}</th>
                  <td>{score.mae.toFixed(3)}<i style={{ width: (100 * score.mae) / max + "%" }} /></td>
                  <td>{score.bias.toFixed(3)}</td>
                  <td>{score.hits}</td><td>{score.misses}</td><td>{score.false_alarms}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="hz-note">
        Adjusted MAE {row.mae_change > 0 ? "+" : ""}{row.mae_change.toFixed(4)} {row.unit} vs HRRR ·{" "}
        <strong className={change > 0 || !positives ? "hz-warn" : ""}>
          {!positives ? "No positive cases" : change === 0 ? "Same number of misses" :
            Math.abs(change) + (change > 0 ? " more" : " fewer") + (Math.abs(change) === 1 ? " miss" : " misses")}
        </strong>
        {positives > 0 && <> · {row.hit_changes.raw.gained} gained and {row.hit_changes.raw.lost} lost detections</>}
      </p>
    </article>
  );
}

function WeatherSkill() {
  const result = useFeed<Skill>("hazard-evidence/forecast-skill");
  const [cycle, setCycle] = useState("");
  const study = result.data;
  if (result.isLoading) return <p role="status">Scoring archived weather forecasts…</p>;
  if (!study || result.error || study.status !== "available") {
    return <div className="hz-head" role="status">
      <p>Forecast comparison unavailable.</p>
      <button className="control" onClick={() => result.refetch()}>Retry comparison</button>
    </div>;
  }
  const selected = study.folds.find((f) => f.cycle === cycle);
  return (
    <section className="hz-panel he-skill">
      <div className="hz-head">
        <h3>Wind and rain correction trial</h3>
        <div className="hz-tools">
          <select aria-label="Forecast cycle" value={cycle} onChange={(e) => setCycle(e.target.value)}>
            <option value="">All {study.test_cycles} test cycles</option>
            {study.folds.map((fold) => <option key={fold.cycle} value={fold.cycle}>{utc(fold.cycle)}</option>)}
          </select>
          <button className="control" title="Download comparison" aria-label="Download comparison"
            onClick={() => downloadJson(study, "weather-correction-trial.json")}><Download size={15} /></button>
        </div>
      </div>
      <p className="hz-note">
        {selected
          ? "Fit on " + selected.training_cycles + " earlier cycles through " + utc(selected.last_training_cycle)
          : number(study.matched_hours) + " California airport hours · " + study.training_cycles + " initial training cycles"}
        {" · "}NOAA HRRR leads 5–24 h vs station reports. The prior day uses the same airport and UTC hour.
      </p>
      <div className="he-grid" aria-live="polite">
        {(selected ?? study).indicators.map((row) => <Comparison key={row.key} row={row} />)}
      </div>
      <p className="hz-note">
        Lower mean absolute error (MAE) is better. Bias is forecast minus observation. {" "}
        {study.limitations[0]}
      </p>
      <details>
        <summary>How the trial works</summary>
        <p className="hz-note">{study.method} {study.limitations.slice(1).join(" ")}</p>
      </details>
    </section>
  );
}

function ProductCard({ item }: { item: Product }) {
  return (
    <article>
      <div className="hz-head">
        <h4>
          <a href={item.url} target="_blank" rel="noreferrer">
            {item.title}<ArrowUpRight size={14} />
          </a>
        </h4>
        <span>{item.kind}</span>
      </div>
      {item.status === "available" ? (
        <dl>
          {item.readings.map((r) => (
            <div key={r.label}>
              <dt>{r.label}</dt><dd>{r.value} {r.unit}</dd>
            </div>
          ))}
        </dl>
      ) : <small className="hz-warn">Unavailable</small>}
      <p className="hz-note">{item.detail}</p>
      {item.valid_at && <small>
        {item.cycle && <>Run {utc(item.cycle)} · </>}
        {item.key === "severity" || item.key === "postfire" ? item.valid_at.slice(0, 10) : utc(item.valid_at)}
      </small>}
    </article>
  );
}

export function HazardEvidence({ lat, lon }: { lat: number; lon: number }) {
  const point = "hazard-evidence/sources?latitude=" + lat + "&longitude=" + lon;
  const [selected, setSelected] = useState<string | null>(null);
  const active = selected === point;
  const feed = useFeed<PointResult>(active ? point : null, active);
  const data = active && !feed.error ? feed.data : undefined;
  return (
    <div className="he-view">
      <WeatherSkill />
      <section className="hz-panel">
        <div className="hz-head">
          <h3>Site evidence · {lat.toFixed(4)}, {lon.toFixed(4)}</h3>
          <button className="control" disabled={feed.isFetching}
            onClick={() => active ? feed.refetch() : setSelected(point)}>
            <RefreshCw size={14} />
            {feed.isFetching ? "Checking sources…" : active ? "Refresh site data" : "Load site data"}
          </button>
        </div>
        <p className="hz-note">
          Check precipitation, watersheds, burn severity, soil moisture, winds and air quality.
          Live queries share this point with public providers. Checks refresh every five minutes while this view is active.
          These readings do not change the forecast.
        </p>
        {active && feed.error && <p role="alert" className="hz-warn">Site data unavailable. Please retry.</p>}
        {data && <>
          <div className="hz-head">
            <p className="hz-note" role="status">
              {data.available} of {data.sources.length} available · Checked {utc(data.checked_at)}
            </p>
            <button className="control" onClick={() => downloadJson(data, "hazard-site-evidence.json")}>
              <Download size={14} /> Download site report
            </button>
          </div>
          <div className="he-products">
            {data.sources.map((item) => <ProductCard key={item.key} item={item} />)}
          </div>
        </>}
      </section>
    </div>
  );
}

export default HazardEvidence;

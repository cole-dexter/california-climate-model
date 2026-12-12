import { useState, type KeyboardEvent } from "react";
import { Check, CirclePause, Download } from "lucide-react";
import { round, useFeed } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";
import "./calibration.css";

const labels = { experimental: "Experimental", original: "Original", seasonal: "Station × month" };
const checks = {
  sample: "90 dates and 10 stations with at least 30 scores",
  coverage: "At least 80% of possible station-days",
  majority: "Lower error at a majority of eligible stations",
  beats_original: "Lower error than original across the 95% interval",
  beats_seasonal: "Lower error than seasonal across the 95% interval",
  bias: "Mean error within 3 percentage points and no worse than original",
};
const reasons = {
  high_rate: "More event days than seasonal expectation",
  low_rate: "Fewer event days than seasonal expectation",
  low_coverage: "Below 80% coverage",
  coverage_drop: "Coverage fell at least 15 points",
};
type Flag = keyof typeof reasons;
type Scores = {
  n: number;
  expected_days: number;
  coverage: number;
  event_days: number;
  observed_rate: number | null;
  metrics: Record<keyof typeof labels, { brier: number; mean_probability: number; bias: number; ece: number }>;
};
type Month = Scores & { month: string; flags: Flag[] };
type Gate = { status: string; improved: number; eligible: number; checks: Record<keyof typeof checks, boolean> };
type Archive = Scores & {
  start: string;
  end: string;
  gate: Gate;
  comparisons: { original: { lower: number; upper: number } };
  stations: (Scores & { station_id: string; name: string; region: string; series: Month[] })[];
  alerts: unknown[];
};
type Trials = { experimental_calibration?: {
  issued: number;
  scored: number;
  pending: number;
  groups: (Scores & { model_sha256: string; gate: Gate; alert_count: number })[];
}};
const pct = (n: number | null) => n === null ? "—" : round(100 * n, 2) + "%";
const monthName = (v: string) => new Date(v + "-01T12:00Z").toLocaleString("en-US", { month: "short", timeZone: "UTC" });
const marker = (flags: Flag[]) => flags.includes("high_rate") ? "+" : flags.includes("low_rate") ? "−" : flags.length ? "!" : "";
const describe = (flags: Flag[]) => flags.map(f => reasons[f]).join(" · ") || "No flags";

function Diagnostics({ data }: { data: Archive }) {
  const [selected, select] = useState({ site: "KRDD", month: 6 });
  const site = data.stations.find(s => s.station_id === selected.site) ?? data.stations[0];
  const cell = site.series[selected.month] ?? site.series[0];
  function navigate(event: KeyboardEvent<HTMLButtonElement>, row: number, column: number) {
    const moves: Record<string, [number, number]> = {
      ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1],
    };
    const step = moves[event.key];
    if (!step) return;
    event.preventDefault();
    const station = data.stations[row + step[0]];
    const month = column + step[1];
    if (!station?.series[month]) return;
    select({ site: station.station_id, month });
    const group = event.currentTarget.closest(".cal-grid");
    group?.querySelector<HTMLButtonElement>(`[data-cell="${station.station_id}-${month}"]`)?.focus();
  }
  return (
    <section className="hz-panel">
      <h3>Station checks</h3>
      <p className="hz-note">{data.alerts.length} station-months flagged. Select a cell to inspect report frequency and input coverage.</p>
      <div className="cal-grid" role="group" aria-label="Monthly checks by station. Use arrow keys to move between cells.">
        <span />
        {site.series.map(m => <span key={m.month}>{monthName(m.month)}</span>)}
        {data.stations.map((s, row) => (
          <div className="cal-line" key={s.station_id}>
            <span>{s.station_id}</span>
            {s.series.map((m, i) => {
              const label = s.station_id + " " + m.month + " · " + describe(m.flags);
              return <button key={m.month} title={label} aria-label={label}
                aria-pressed={site === s && cell === m}
                tabIndex={site === s && cell === m ? 0 : -1}
                data-cell={s.station_id + "-" + i}
                onKeyDown={event => navigate(event, row, i)}
                data-flag={marker(m.flags)}
                onClick={() => select({ site: s.station_id, month: i })}>
                {marker(m.flags)}
              </button>;
            })}
          </div>
        ))}
      </div>
      <div className="cal-legend">
        <span><b>+</b> Above seasonal</span><span><b>−</b> Below seasonal</span>
        <span><b>!</b> Coverage</span><span>Blank · No flag</span>
      </div>
      <div className="cal-detail" aria-live="polite">
        <strong>{site.name} · {monthName(cell.month)} · {site.region}</strong>
        <p>{describe(cell.flags)}</p>
        <div>{cell.n} of {cell.expected_days} days eligible
          {cell.n > 0 && <> · {pct(cell.observed_rate)} with reports vs {pct(cell.metrics.seasonal.mean_probability)} seasonal</>}</div>
        {site.n > 0 && <div>Full period · {site.n} days · Brier {site.metrics.experimental.brier.toFixed(4)} experimental
          {" vs "}{site.metrics.original.brier.toFixed(4)} original</div>}
      </div>
      <details className="cal-details">
        <summary>How the flags work</summary>
        <p className="hz-note">With at least 20 days, a rate flag requires a gap of 10 percentage points and two
          estimated standard deviations from the seasonal baseline. Coverage flags mark fewer than 80% eligible days
          or a monthly drop of at least 15 points. These checks cannot identify the cause.</p>
      </details>
    </section>
  );
}

export default function CalibrationPanel() {
  const archive = useFeed<Archive>("validation/calibration");
  const trials = useFeed<Trials>("validation/prospective", true);
  const data = archive.data;
  const local = trials.data?.experimental_calibration;
  if (!data) return <section className="hz-panel" role="status">{archive.error ?
    <button className="control" onClick={() => archive.refetch()}>Retry calibration report</button> :
    "Comparing discovery probabilities…"}</section>;
  const ci = data.comparisons.original;
  return (
    <div className="cal-panel">
      <section className="hz-panel">
        <div className="hz-head">
          <h3>Discovery calibration</h3>
          <button className="control" onClick={() => downloadJson(data, "discovery-calibration.json")}>
            <Download size={14} /> Replay data
          </button>
        </div>
        <p className="hz-note">Historical replay · {data.start} – {data.end} · {round(data.n, 0)} station-days</p>
        <p>Can recent errors improve tomorrow’s estimate? The experiment adjusts the original odds using
          up to 90 days of station and regional reports. It leaves nine days between the latest outcome and the forecast date.</p>
        <table className="cal-scores">
          <thead><tr><th>Forecast</th><th>Mean</th><th>ECE ↓</th><th>Brier ↓</th></tr></thead>
          <tbody>{(Object.keys(labels) as (keyof typeof labels)[]).map(k => <tr key={k}>
            <th>{labels[k]}</th><td>{pct(data.metrics[k].mean_probability)}</td><td>{pct(data.metrics[k].ece)}</td><td>{data.metrics[k].brier.toFixed(5)}</td>
          </tr>)}</tbody>
        </table>
        <p className="hz-note">Reports occurred on {pct(data.observed_rate)} of eligible days. Lower Brier scores indicate
          less error. ECE measures average calibration error across ten probability ranges. Experimental minus original Brier, 95% paired weekly interval {ci.lower.toFixed(5)} to {ci.upper.toFixed(5)}.</p>
        <div className="cal-status">
          {data.gate.status === "hold" ? "On hold" : "Replay criteria met"} · Original remains in use
        </div>
        <p>{data.gate.improved} of {data.gate.eligible} stations improved. The experimental mean
          differed from the observed rate by {round(Math.abs(data.metrics.experimental.bias) * 100, 2)} percentage points.</p>
        <ul className="cal-checks">
          {(Object.keys(checks) as (keyof typeof checks)[]).map(k => (
            <li key={k} data-pass={data.gate.checks[k]}>
              {data.gate.checks[k] ? <Check size={15} aria-label="Passed" /> : <CirclePause size={15} aria-label="Failed" />}
              {checks[k]}
            </li>
          ))}
        </ul>
        <p className="hz-note">Researchers have reviewed this archive. The replay assumes reports were available after
          seven complete days. Later revisions and missing data can affect the result.</p>
      </section>
      <Diagnostics data={data} />
      <section className="hz-panel cal-live">
        <div className="hz-head">
          <h3>Independent forecasts</h3>
          <button className="control" disabled={trials.isFetching} onClick={() => trials.refetch()}>Refresh</button>
        </div>
        {!local ? <p role="status">{trials.error || trials.data ? "Local calibration scores are unavailable." :
          "Checking local forecasts…"}</p> : <>
          <p>{local.issued} experimental estimates recorded · {local.pending} pending · {local.scored} verified</p>
          {local.groups.map(g => <p key={g.model_sha256}>
            Model {g.model_sha256.slice(0, 8)} · {g.n} verified · {g.gate.status === "review" ? "Ready for review" : "On hold"}
            {" · "}Brier {g.metrics.experimental.brier.toFixed(5)} experimental vs {g.metrics.original.brier.toFixed(5)} original
            {" and "}{g.metrics.seasonal.brier.toFixed(5)} seasonal · {g.alert_count} station-months flagged
          </p>)}
          <p className="hz-note">Only estimates saved on this installation before the target day count.
            Run <code>california-climate prospective verify</code> and then <code>california-climate prospective issue</code> daily.
            The replay never populates these scores.</p>
        </>}
      </section>
    </div>
  );
}

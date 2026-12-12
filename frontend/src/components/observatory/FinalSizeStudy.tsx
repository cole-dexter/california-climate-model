import { useState } from "react";
import { round, useFeed } from "@/lib/observatory";

type Metrics = { auc: number; brier: number; average_precision: number };
type Summary = Metrics & {
  test_n: number;
  test_events: number;
  training_n: number;
  observed: number;
  mean_prediction: number;
  baseline_brier: number;
  scope: string;
  test_start: string;
  test_end: string;
  size_used?: boolean;
  brier_difference?: { size_only: { lower: number; upper: number; difference: number } };
  size_note?: string;
  baselines?: { size_only: Metrics; location_time: Metrics };
};
type Estimate = Summary & {
  sample_within_50km: number;
  probability: number;
  lower: number;
  upper: number;
  interval: string;
};
type Props = {
  us: boolean;
  station: string;
  choose: (id: string) => void;
  stations: { station_id: string; name: string; latitude: number; longitude: number }[];
};

const pct = (x: number) => round(x * 100, 2) + "%";
function Evaluation({ stats: v }: { stats: Summary }) {
  const delta = v.brier_difference?.size_only;
  const rows: [string, Metrics][] =
    v.size_used && v.baselines
      ? [
          ["Location and time", v.baselines.location_time],
          ["Discovery size", v.baselines.size_only],
          ["Combined", v],
        ]
      : [["Location and time", v]];
  return (
    <>
      <h3>Held-out incidents</h3>
      <p className="hz-note">
        {v.test_start} – {v.test_end}
      </p>
      <p>
        Of {round(v.test_n, 0)} incidents, {v.test_events} reached 100 acres. Trained on{" "}
        {round(v.training_n, 0)} earlier records.
      </p>
      <div className="bt-frequencies">
        {(
          [
            ["Mean estimate", v.mean_prediction],
            ["Observed", v.observed],
          ] as const
        ).map(([name, value]) => (
          <div key={name}>
            {name}
            <strong>{pct(value)}</strong>
            <div>
              <span
                style={{
                  width: (100 * value) / Math.max(v.mean_prediction, v.observed, Number.EPSILON) + "%",
                }}
              />
            </div>
          </div>
        ))}
      </div>
      <table className="bt-compare" aria-label="Size model scores">
        <thead>
          <tr>
            <th>Inputs</th>
            <th>AUC</th>
            <th>
              Average
              <br />
              precision
            </th>
            <th>Brier</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, s]) => (
            <tr key={name}>
              <th scope="row">{name}</th>
              <td>{round(s.auc, 3)}</td>
              <td>{pct(s.average_precision)}</td>
              <td>{round(s.brier, 5)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="hz-note">
        Higher AUC and average precision indicate better ranking. A lower Brier score means smaller
        probability errors.
        {v.baseline_brier != null && " Constant baseline Brier score · " + round(v.baseline_brier, 5) + "."}
      </p>
      {delta && (
        <p className="hz-note">
          Combined minus size-only Brier score · {round(delta.difference, 6)}. The 95% interval from
          resampling test months spans {round(delta.lower, 6)} to {round(delta.upper, 6)}.
          {delta.lower <= 0 &&
            delta.upper >= 0 &&
            " The comparison shows no clear advantage for either model."}
        </p>
      )}
      <p className="hz-note hz-warn">{v.scope}</p>
    </>
  );
}

export function FinalSizeStudy({ stations, station, choose, us }: Props) {
  const [month, setMonth] = useState(7);
  const [hour, setHour] = useState(14);
  const [input, enter] = useState("");
  const [sizeMode, setSizeMode] = useState(false);
  const site = stations.find((s) => s.station_id === station);
  const acres = Number(input);
  const valid = !sizeMode || (acres > 0 && acres < 100);
  const params = new URLSearchParams({
    latitude: String(site?.latitude),
    longitude: String(site?.longitude),
    month: String(month),
    hour: String(hour),
  });
  if (sizeMode) params.set("discovery_acres", String(acres));
  const outlook = useFeed<Estimate>(site && valid ? "severity/outlook?" + params : null);
  const summary = useFeed<Summary>(sizeMode ? "severity/summary?with_size=true" : "severity/summary");
  const v = outlook.data;
  const note = summary.data?.size_note ?? v?.size_note;
  return (
    <div className="hz">
      <header className="hz-head">
        <div>
          <h2>Chance of reaching 100 acres{!us && " (40.47 ha)"}</h2>
          <p>For fires discovered below 100 acres. Use the discovery location and Pacific time.</p>
        </div>
      </header>
      <div className="bt-size-layout">
        <section className="hz-panel">
          <h3>Discovery conditions</h3>
          <div className="hz-inputs">
            <label>
              Station
              <select value={station} onChange={(e) => choose(e.target.value)}>
                {stations.map((s) => (
                  <option key={s.station_id} value={s.station_id}>
                    {s.station_id} · {s.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Discovery month
              <select value={month} onChange={(e) => setMonth(+e.target.value)}>
                {Array.from({ length: 12 }, (_, m) => (
                  <option key={m} value={m + 1}>
                    {new Date(2026, m, 1).toLocaleString("en-US", { month: "long" })}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Discovery hour (Pacific)
              <select value={hour} onChange={(e) => setHour(+e.target.value)}>
                {Array.from({ length: 24 }, (_, n) => (
                  <option key={n} value={n}>
                    {String(n).padStart(2, "0")}:00
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="bt-size-toggle">
            <input type="checkbox" checked={sizeMode} onChange={(e) => setSizeMode(e.target.checked)} />
            Include discovery size
          </label>
          {sizeMode && (
            <div className="hz-inputs">
              <label>
                Discovery area in acres
                <input
                  type="number"
                  min={0}
                  max={100}
                  step="any"
                  inputMode="decimal"
                  value={input}
                  aria-describedby="bt-size-help"
                  aria-invalid={!!input && !valid}
                  onChange={(e) => enter(e.target.value)}
                />
              </label>
            </div>
          )}
          <p className="hz-note" id="bt-size-help">
            {sizeMode
              ? "Enter more than 0 and less than 100 acres. This switches to a different sample of fires reported out. Their incident size serves as a proxy for final acreage."
              : "Uses location and discovery time only. Including discovery size switches the outcome and sample."}
          </p>
          <div aria-live="polite">
            {!valid ? (
              <p className="hz-warn">Enter a valid discovery area to see an estimate.</p>
            ) : outlook.isError || !v ? (
              <p role="status">
                {outlook.isError
                  ? "Insufficient nearby records or model unavailable. Try another station."
                  : "Calculating…"}
              </p>
            ) : (
              <>
                <span className="eyebrow">
                  {v.size_used
                    ? "Incident size at fire-out · proxy"
                    : "Recorded final acres · location and time only"}
                </span>
                <div className="bt-big">{pct(v.probability)}</div>
                <div>
                  95% interval · {pct(v.lower)} – {pct(v.upper)}
                </div>
                <p className="hz-note">{v.interval}</p>
                <p>{round(v.sample_within_50km, 0)} training incidents within approximately 50 km.</p>
              </>
            )}
          </div>
          {sizeMode && note && <p className="hz-note hz-warn">{note}</p>}
        </section>
        <section className="hz-panel">
          {summary.isError ? (
            <button className="control" onClick={() => summary.refetch()}>
              Retry size evaluation
            </button>
          ) : summary.data ? (
            <Evaluation stats={summary.data} />
          ) : (
            <p role="status">Loading size evaluation…</p>
          )}
        </section>
      </div>
      <p className="hz-note">
        Source · NIFC WFIGS. Missing size reports limit both studies. Compare models within each study only.
        Follow official warnings for safety decisions.
      </p>
    </div>
  );
}

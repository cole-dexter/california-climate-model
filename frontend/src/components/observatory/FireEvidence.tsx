import { useState } from "react";
import { useFeed, round, rain, temp, speed } from "@/lib/observatory";
import { ProspectiveStudy } from "./ProspectiveStudy";
import { FinalSizeStudy } from "./FinalSizeStudy";
import "./hazards.css";

type Metrics = {
  n: number;
  event_days: number;
  auc: number;
  matched_auc: number;
  average_precision: number;
  brier: number;
  mean_prediction: number;
  observed: number;
  hits_top2: number;
  selections: number;
  reliability: {
    lower: number;
    upper: number;
    n: number;
    predicted: number | null;
    observed: number | null;
  }[];
};
type Evaluation = {
  stations: {
    station_id: string;
    name: string;
    latitude: number;
    longitude: number;
    available_dates: string[];
  }[];
  metrics: Metrics;
  baseline: Metrics;
  holdout_start: string;
  holdout_end: string;
  training_days: number;
};
type Estimate = { probability: number; lower: number; upper: number; interval: string };
type Discovery = Estimate & {
  reports: number;
  weather_date: string;
  baseline_probability: number;
  weather: { temp_max_c: number; wind_ms: number; rain_7d_mm: number; vpd_kpa: number };
};
const pct = (n: number, d = 1) => round(n * 100, d) + "%";
function Band({ result, digits = 1 }: { result: Estimate; digits?: number }) {
  return (
    <div className="my-4">
      <div className="text-4xl font-medium text-primary">{pct(result.probability, digits)}</div>
      <p>
        95% interval · {pct(result.lower, digits)} – {pct(result.upper, digits)}
      </p>
      <p className="hz-note">{result.interval}</p>
    </div>
  );
}

export function FireEvidence({ size, us }: { size: boolean; us: boolean }) {
  const [station, choose] = useState("KRDD");
  const [day, setDay] = useState("2026-07-15");
  const report = useFeed<Evaluation>("occurrence/summary");
  const site = report.data?.stations.find((d) => d.station_id === station);
  const date = site?.available_dates.includes(day) ? day : site?.available_dates[0];
  const hit = useFeed<Discovery>(
    !size && site && date ? "occurrence/outlook?station_id=" + station + "&date=" + date : null,
  );
  if (!report.data)
    return (
      <div role="status">
        {report.error ? (
          <button onClick={() => report.refetch()}>Retry fire report data</button>
        ) : (
          "Loading station records…"
        )}
      </div>
    );
  const { metrics: m, baseline: b } = report.data;
  if (size)
    return <FinalSizeStudy stations={report.data.stations} station={station} choose={choose} us={us} />;
  return (
    <div className="hz">
      <div className="grid gap-4 lg:grid-cols-2">
        <section className="hz-panel">
          <h3>Chance of a wildfire report</h3>
          <p className="hz-note">
            At least one recorded discovery assigned to this station within 40 km. The model uses weather
            through two calendar days earlier.
          </p>
          <div className="hz-inputs">
            <label>
              Station
              <select value={station} onChange={(e) => choose(e.target.value)}>
                {report.data.stations.map((s) => (
                  <option key={s.station_id} value={s.station_id}>
                    {s.station_id} · {s.name}
                  </option>
                ))}
              </select>
            </label>

            <label>
              Evaluation date
              <select value={date} onChange={(e) => setDay(e.target.value)}>
                {site?.available_dates.map((d) => <option key={d}>{d}</option>)}
              </select>
            </label>
          </div>
          {hit.data ? (
            <>
              <Band result={hit.data} />
              <p>Station and month alone · {pct(hit.data.baseline_probability)}</p>
              <p className="border-t pt-4">
                <b>
                  {hit.data.reports} actual {hit.data.reports === 1 ? "report" : "reports"}
                </b>{" "}
                · {date}
              </p>
              <p className="hz-note">
                {hit.data.weather_date} observations · {temp(hit.data.weather.temp_max_c, us)} high ·{" "}
                {speed(hit.data.weather.wind_ms, us)} wind · {rain(hit.data.weather.rain_7d_mm, us)} over
                seven days · {round(hit.data.weather.vpd_kpa, 2)} kPa vapor pressure deficit
              </p>
            </>
          ) : (
            <p role="status">
              {hit.error
                ? "Weather outside model coverage. Choose another station or date."
                : "Loading prediction…"}
            </p>
          )}
        </section>
        <section className="hz-panel">
          <h3>January–November 2026 evaluation</h3>
          <p>
            {round(m.event_days, 0)} of {round(m.n, 0)} station-days had new reports across{" "}
            {report.data.stations.length} stations. Trained on {round(report.data.training_days, 0)} earlier
            station-days.
          </p>
          <table className="w-full text-sm text-right">
            <thead className="text-muted-foreground">
              <tr>
                <th className="text-left">Metric</th>
                <th>Seasonal</th>
                <th>Model</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["Ranking AUC", "auc"],
                  ["Same station & month", "matched_auc"],
                  ["Average precision", "average_precision"],
                  ["Brier error", "brier"],
                  ["Hits at two sites daily", "hits_top2"],
                ] as const
              ).map(([name, k]) => (
                <tr className="border-t" key={k}>
                  <td className="py-2 text-left">{name}</td>
                  <td>{round(b[k], 4)}</td>
                  <td>{round(m[k], 4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="hz-note hz-warn">
            Average forecast {pct(m.mean_prediction)} · observed {pct(m.observed)}. The seasonal baseline uses
            station and calendar month. Model inputs add weather and fire risk. These historical dates
            informed development.
          </p>
        </section>
      </div>
      <section className="hz-panel">
        <h3>Do predicted probabilities match report rates?</h3>
        <p className="hz-note">
          <span className="text-primary">Mean prediction</span> and{" "}
          <span className="text-orange-300">observed frequency</span> by probability range. Reporting can vary
          across regions and years.
        </p>
        {m.reliability.map((bin) => (
          <div
            key={bin.lower}
            className="grid items-center gap-3 grid-cols-[74px_1fr_104px] text-xs py-2 border-t"
          >
            <span>
              {pct(bin.lower, 0)}–{pct(bin.upper, 0)}
              <br />
              <span className="text-muted-foreground">n = {bin.n}</span>
            </span>
            <div>
              {bin.predicted !== null && (
                <div className="h-2 bg-primary rounded-r-sm mb-1" style={{ width: pct(bin.predicted) }} />
              )}
              {bin.observed !== null && (
                <div className="h-2 bg-orange-300 rounded-r-sm" style={{ width: pct(bin.observed) }} />
              )}
            </div>
            <div className="text-right">
              {bin.predicted !== null && bin.observed !== null
                ? pct(bin.predicted) + " / " + pct(bin.observed)
                : "—"}
            </div>
          </div>
        ))}
      </section>
      <ProspectiveStudy />
      <p className="hz-note">
        Source · NIFC WFIGS wildfire records and IEM station weather. These research estimates require
        prospective validation. Use official warnings for safety decisions.
      </p>
    </div>
  );
}

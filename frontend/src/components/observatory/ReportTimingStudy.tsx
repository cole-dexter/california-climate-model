import { useState } from "react";
import { Download, ExternalLink } from "lucide-react";
import { area, round, useFeed } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";

type Score = {
  n: number;
  median_factor_error: number | null;
  within_2x_pct: number | null;
  mean_absolute_error_acres: number | null;
  geometric_ratio: number | null;
};
type Report = {
  id: string;
  name: string;
  incident_start: string;
  reported_at: string;
  elapsed_hours: number;
  reported_acres: number;
  archive_acres: number;
  archive_hours: number;
  horizon_offset_hours: number;
  report_url: string;
  station_acres: number | null;
  hrrr_acres: number | null;
  station_id: string | null;
  hrrr_issue_time: string | null;
  station_exclusion: string | null;
  hrrr_exclusion: string | null;
};
type Study = {
  summary: {
    incident_count: number;
    report_count: number;
    scored_count: number;
    paired_count: number;
    excluded_count: number;
  };
  metrics: {
    station: Score;
    hrrr: Score;
    paired_station: Score;
    paired_hrrr: Score;
    latest_station: Score;
    latest_hrrr: Score;
  };
  reports: Report[];
  limitations: string[];
};

const formatDate = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Los_Angeles",
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const time = (iso: string) => formatDate.format(new Date(iso)) + " PT";
const factor = (n: number | null) => (n == null ? "—" : n > 0 && n < 0.01 ? "<0.01×" : round(n, 2) + "×");
const keyOf = (r: Report) => r.id + "/" + r.reported_at;
const paired = (r: Report) => r.station_acres != null && r.hrrr_acres != null;

function ScoreComparison({ station, forecast, us }: { station: Score; forecast: Score; us: boolean }) {
  const rows: [string, (s: Score) => string][] = [
    ["Reports", (s) => round(s.n, 0)],
    ["Median error factor", (s) => factor(s.median_factor_error)],
    ["Within 2×", (s) => (s.within_2x_pct == null ? "—" : round(s.within_2x_pct) + "%")],
    [
      "Mean absolute error",
      (s) => (s.mean_absolute_error_acres == null ? "—" : area(s.mean_absolute_error_acres, us)),
    ],
    ["Geometric mean ratio", (s) => factor(s.geometric_ratio)],
  ];
  return (
    <table aria-label="Area estimates by weather source" className="bt-compare">
      <thead>
        <tr>
          <th scope="col">Report metrics</th>
          <th scope="col">
            <i className="bt-station" />
            Station
          </th>
          <th scope="col">
            <i className="bt-forecast" />
            HRRR
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, get]) => (
          <tr key={name}>
            <th scope="row">{name}</th>
            <td>{get(station)}</td>
            <td>{get(forecast)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ReportDetails({ report: r, us }: { report: Report; us: boolean }) {
  const sources = [
    ["Station", r.station_acres, r.station_id, r.station_exclusion],
    ["HRRR", r.hrrr_acres, r.hrrr_issue_time ? "Issued " + time(r.hrrr_issue_time) : null, r.hrrr_exclusion],
  ] as const;
  return (
    <section className="hz-panel bt-report" aria-label="Selected report" aria-live="polite">
      <div className="section-line">
        <span className="eyebrow">Reported area</span>
        <a href={r.report_url} target="_blank" rel="noreferrer" className="bt-link">
          Source report <ExternalLink size={13} aria-hidden />
        </a>
      </div>
      <h3>{r.name}</h3>
      <div className="bt-big">{area(r.reported_acres, us)}</div>
      <div className="hz-note">
        {time(r.reported_at)} · {round(r.elapsed_hours, 2)} h after start
      </div>
      {sources.map(([label, value, source, reason]) => (
        <div key={label} className="bt-reading">
          <div className="section-line">
            <strong>{label}</strong>
            <span>{value != null ? area(value, us) : "Unscored"}</span>
          </div>
          <div className="hz-note">
            {value == null
              ? reason?.replaceAll("_", " ") || "No matching estimate"
              : [source, r.reported_acres > 0 ? factor(value / r.reported_acres) + " of reported area" : null]
                  .filter(Boolean)
                  .join(" · ")}
          </div>
        </div>
      ))}
      <div className="bt-reading hz-note">
        <div>Incident start · {time(r.incident_start)}</div>
        <div>
          {r.horizon_offset_hours === 0
            ? "Report matches the archive time"
            : round(Math.abs(r.horizon_offset_hours), 2) +
              " h " +
              (r.horizon_offset_hours < 0 ? "before" : "after") +
              " the archive time"}
        </div>
        {r.archive_acres != null && (
          <div>
            Original {r.archive_hours} h target · {area(r.archive_acres, us)}
          </div>
        )}
      </div>
    </section>
  );
}

function RatioChart({
  reports,
  select,
  current,
}: {
  reports: Report[];
  select: (r: Report) => void;
  current: Report;
}) {
  // A log scale gives a twofold miss the same distance on either side of 1.
  const ratio = (r: Report, value: number | null) =>
    value == null || value <= 0 || r.reported_acres <= 0 ? null : Math.log2(value / r.reported_acres);
  const extent = reports.reduce(
    (max, r) =>
      Math.max(max, Math.abs(ratio(r, r.station_acres) ?? 0), Math.abs(ratio(r, r.hrrr_acres) ?? 0)),
    2,
  );
  const steps = Math.ceil(extent);
  const pos = (v: number) => 50 + (v / steps) * 50 + "%";
  return (
    <section className="hz-panel bt-chart" aria-label="Predicted to reported area">
      <h3>Predicted area ÷ reported area</h3>
      <p className="hz-note">
        Select a report to inspect the estimates. The band spans ½× to 2× on a log scale.
      </p>
      <div className="bt-key">
        <span>
          <i className="bt-station" />
          Station
        </span>
        <span>
          <i className="bt-forecast" />
          HRRR forecast
        </span>
      </div>
      <div className="bt-row bt-axis">
        <span>Report</span>
        <span>
          <span>1/{round(2 ** steps, 0)}×</span>
          <b>1×</b>
          <span>{round(2 ** steps, 0)}×</span>
        </span>
      </div>
      <div className="bt-list">
        {reports.map((r) => {
          const station = ratio(r, r.station_acres);
          const forecast = ratio(r, r.hrrr_acres);
          return (
            <button
              key={keyOf(r)}
              type="button"
              className="bt-row"
              onClick={() => select(r)}
              aria-pressed={keyOf(current) === keyOf(r)}
              aria-label={
                r.name + ", " + time(r.reported_at) + ", " + round(r.elapsed_hours, 2) + " hours after start"
              }
            >
              <span>
                {r.name.split(" (")[0]}
                <small>+{round(r.elapsed_hours, 2)} h</small>
              </span>
              <span className="bt-track" aria-hidden>
                <span className="bt-band" style={{ left: pos(-1), right: pos(-1) }} />
                {station != null && <i className="bt-station" style={{ left: pos(station) }} />}
                {forecast != null && <i className="bt-forecast" style={{ left: pos(forecast) }} />}
                {station == null && forecast == null && (
                  <span className="bt-unscored">
                    {r.station_acres != null || r.hrrr_acres != null ? "Off scale" : "Unscored"}
                  </span>
                )}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

export function ReportTimingStudy({ us }: { us: boolean }) {
  const query = useFeed<Study>("validation/report-timing");
  const [sample, setSample] = useState("matched");
  const [selected, choose] = useState("");
  if (query.isError || !query.data) {
    return (
      <div role="status" className="hz-panel hz-tools">
        {query.isError ? (
          <>
            Report timing unavailable.
            <button className="control" onClick={() => query.refetch()}>
              Retry report timing
            </button>
          </>
        ) : (
          "Loading time-stamped reports…"
        )}
      </div>
    );
  }
  const { summary, metrics, reports, limitations } = query.data;
  const mode = summary.paired_count ? sample : "all";
  const matched = reports.filter(paired);
  // Reports are chronological. Keep the latest comparable update per incident.
  const latest = new Map(matched.map((r) => [r.id, r]));
  const rows =
    mode === "matched"
      ? matched
      : mode === "latest"
        ? matched.filter((r) => latest.get(r.id) === r)
        : reports;
  const current = rows.find((r) => keyOf(r) === selected) ?? rows[0];
  return (
    <div className="hz">
      <header className="hz-head">
        <div>
          <h2>Growth at report time</h2>
          <p>
            {summary.report_count} reports · {summary.incident_count} fires · {summary.paired_count} reports
            with both weather sources
          </p>
        </div>
        <button className="control" onClick={() => downloadJson(query.data, "report-timing.json")}>
          <Download size={16} aria-hidden />
          Download study
        </button>
      </header>
      <div className="bt-study">
        <section className="hz-panel">
          <h3>Weather comparison</h3>
          <p className="hz-note">
            Compare reconstructed growth at each update time against the area in that report.
          </p>
          <div className="switcher bt-sample" role="group" aria-label="Report sample">
            {(
              [
                ["matched", "Matched"],
                ["latest", "Latest per fire"],
                ["all", "All reports"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                disabled={!summary.paired_count && value !== "all"}
                aria-pressed={mode === value}
                onClick={() => {
                  setSample(value);
                  choose("");
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <ScoreComparison
            station={
              mode === "latest"
                ? metrics.latest_station
                : mode === "matched"
                  ? metrics.paired_station
                  : metrics.station
            }
            forecast={
              mode === "latest"
                ? metrics.latest_hrrr
                : mode === "matched"
                  ? metrics.paired_hrrr
                  : metrics.hrrr
            }
            us={us}
          />
          <p className="hz-note">
            {mode === "latest"
              ? "One update per fire, using the latest matched report."
              : mode === "matched"
                ? "Both sources cover the same reports."
                : "Each source uses its available reports. The samples may differ."}{" "}
            An error factor of 1× is exact. Ratios above 1× indicate overestimation.
          </p>
        </section>
        {current && (
          <>
            <RatioChart key={mode} reports={rows} select={(r) => choose(keyOf(r))} current={current} />
            <ReportDetails report={current} us={us} />
          </>
        )}
      </div>
      {!current && <p role="status">No reports available for this sample.</p>}
      <section className="hz-panel">
        <h3>Coverage and limits</h3>
        <p>
          {summary.scored_count} reports scored · {summary.excluded_count} excluded. Repeated updates from the
          same fire are related.
        </p>
        <ul className="hz-note list-disc pl-5">
          {limitations.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}

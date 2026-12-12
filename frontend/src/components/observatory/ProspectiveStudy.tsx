import { useState } from "react";
import { round, useFeed } from "@/lib/observatory";
import { Download } from "lucide-react";
import { downloadJson } from "@/lib/utils";

type Score = {
  n: number;
  event_days: number;
  brier: number;
  baseline_brier: number;
  skill: number | null;
  mean_probability: number;
  observed_rate: number;
};
type History = {
  stations: (Score & { station_id: string; name: string })[];
  excluded: string[];
  start: string;
  end: string;
};
type RecordBook = {
  issued: number;
  scored: number;
  pending: number;
  first_target: string | null;
  last_target: string | null;
  delay_days: number;
  metrics: (Score & { model_sha256: string })[];
};
const pct = (v: number | null) => v == null ? "—" : round(v * 100, 2) + "%";

export function ProspectiveStudy() {
  const archive = useFeed<History>("validation/station-skill");
  const local = useFeed<RecordBook>("validation/prospective", true);
  const [station, select] = useState("KRDD");
  const scores = archive.data?.stations ?? [];
  const row = scores.find((s) => s.station_id === station) ?? scores[0];
  const scale = Math.max(...scores.map((s) => Math.abs(s.skill ?? 0)), 0.01);
  const log = local.data;
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <section className="hz-panel">
        <div className="hz-head">
          <h3>Historical skill by station</h3>
          {archive.data && <button className="control" onClick={() => downloadJson(archive.data, "station-skill.json")}>
            <Download size={14} /> Station scores
          </button>}
        </div>
        {!row ? <div role="status">{archive.error ?
          <button onClick={() => archive.refetch()}>Retry station scores</button> : "Loading station scores…"}</div> : <>
          <p className="hz-note">Reduction in squared probability error against the station and month baseline.
            Positive skill means lower error on average. Select a station for details.</p>
          <div role="group" aria-label="Station skill">
            {scores.map((s) => {
              const v = s.skill ?? 0;
              return (
                <button key={s.station_id} aria-pressed={row === s} onClick={() => select(s.station_id)}
                  className={"grid w-full grid-cols-[48px_1fr_72px] items-center gap-2 rounded px-2 py-1.5 text-left text-xs " +
                    (row === s ? "bg-[#20404d] text-white" : "text-[#bdd1db] hover:bg-[#162f3d]")}>
                  {s.station_id}
                  <span className="relative h-3">
                    <span className="absolute left-1/2 top-0 h-full w-px bg-[#678693]" />
                    <span className="absolute top-0.5 h-2 rounded-sm" style={{
                      width: Math.abs(v) * 50 / scale + "%", left: 50 + Math.min(v, 0) * 50 / scale + "%",
                      backgroundColor: v < 0 ? "#ffa86e" : "#50dfc8",
                    }} />
                  </span>
                  <span className="text-right">{pct(s.skill)}</span>
                </button>
              );
            })}
          </div>
          <div className="mt-4 border-t border-[#284551] pt-3 text-sm" aria-live="polite">
            {row.name} · {row.event_days} days with reports out of {row.n}
            <p className="hz-note">Brier score {round(row.brier, 5)} vs {round(row.baseline_brier, 5)} seasonal.
              Mean estimate {pct(row.mean_probability)} vs {pct(row.observed_rate)} observed.</p>
          </div>
          <small className="hz-note">{archive.data?.start} – {archive.data?.end}
            {archive.data?.excluded.length ? " · No eligible days at " + archive.data.excluded.join(", ") : ""}</small>
        </>}
      </section>
      <section className="hz-panel">
        <div className="hz-head">
          <h3>Prospective validation</h3>
          <button className="control" disabled={local.isFetching} onClick={() => local.refetch()}>Refresh</button>
        </div>
        {local.error ? <p role="status">Local forecast records are unavailable.</p> : !log ?
          <p role="status">Checking the local forecast database…</p> : <>
          <p className="hz-note">This installation records predictions before the target day. Only verified days count toward the scores below.</p>
          <div className="my-5 grid grid-cols-3 gap-3">
            {Object.entries({ Issued: log.issued, Pending: log.pending, Scored: log.scored }).map(([k, v]) =>
              <div key={k}><div className="text-2xl text-primary">{round(v, 0)}</div><span className="hz-note">{k}</span></div>)}
          </div>
          {log.issued > 0 ? <p>Pacific dates · {log.first_target} – {log.last_target}</p> :
            <p>No forecasts have been recorded here yet. Historical replays stay separate.</p>}
          {log.metrics.map((m) => (
            <div key={m.model_sha256} className="border-t border-[#284551] py-3 text-sm">
              Model {m.model_sha256.slice(0, 8)} · {m.n} verified station-days
              <p>Brier skill {pct(m.skill)} · {round(m.brier, 5)} vs {round(m.baseline_brier, 5)} seasonal</p>
              <p className="hz-note">Estimated {pct(m.mean_probability)} vs {pct(m.observed_rate)} observed</p>
            </div>
          ))}
          <p className="hz-note">WFIGS outcomes become eligible after {log.delay_days} complete days.
            Missing or incomplete responses remain pending. Reports can be revised later.</p>
          <details className="mt-4 border-t border-[#284551] pt-4">
            <summary>How to record next-day forecasts</summary>
            <p className="hz-note">Run both commands daily against the dashboard database. Issuance uses yesterday’s IEM weather for tomorrow’s Pacific date, January through November.</p>
            <code className="block break-words text-xs text-primary">california-climate prospective issue</code>
            <code className="mt-2 block break-words text-xs text-primary">california-climate prospective verify</code>
          </details>
        </>}
      </section>
    </div>
  );
}

import { useState } from "react";
import { Download, LocateFixed } from "lucide-react";
import { area, round, useFeed } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";
import "./resolution.css";

type Run = {
  terrain: string;
  cell_size_m: number;
  grid_dimension: number;
  status: string;
  nonburnable_pct: number | null;
  hourly_acres: number[];
  first_boundary_hour: number | null;
};
type Scene = {
  event_id: string;
  name: string;
  latitude: number;
  longitude: number;
  duration_hours: number;
  runs: Run[];
  comparisons: { terrain: string; overlap_pct: number | null; change_pct: number | null }[];
};
type Study = {
  events: Scene[];
  comparison_hour: number;
  domain_width_m: number;
  source: string;
  limitations: string[];
};
type Polygon = [number, number][][];
type Shape = { type: "Polygon"; coordinates: Polygon } | { type: "MultiPolygon"; coordinates: Polygon[] };
type Collection = { features: { geometry: Shape | null }[] };
const color = ["#f9a85f", "#4ee3ce"];

// Local metre projection used by the spread model. Keep both grids in the same north-up frame.
function paths(geometry: Shape | null | undefined, scene: Scene) {
  if (!geometry) return [];
  const scale = 111320 * Math.cos((scene.latitude * Math.PI) / 180);
  const polygons = geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates;
  return polygons.map((polygon) =>
    polygon.map((ring) => "M" + ring.map(([lon, lat]) =>
      Math.round((lon - scene.longitude) * scale) + "," + Math.round((scene.latitude - lat) * 111320)
    ).join("L") + "Z").join(" "),
  );
}

function Comparison({ scene, study, us }: { scene: Scene; study: Study; us: boolean }) {
  const [terrain, choose] = useState("mapped");
  const [hour, setHour] = useState(study.comparison_hour);
  const url = "validation/resolution/" + scene.event_id + "?terrain=" + terrain + "&cell_size_m=";
  const coarse = useFeed<Collection>(url + 120);
  const fine = useFeed<Collection>(url + 40);
  const layers = [coarse, fine];
  const pair = scene.runs.filter((r) => r.terrain === terrain).sort((a, b) => b.cell_size_m - a.cell_size_m);
  const stats = scene.comparisons.find((c) => c.terrain === terrain);
  const change = stats?.change_pct;
  const max = Math.max(...pair.flatMap((r) => r.hourly_acres), 1);
  const clipped = pair.some((r) => r.first_boundary_hour != null && hour >= r.first_boundary_hour);
  const missing = pair.some((r) => r.status === "unavailable");
  const size = study.domain_width_m;
  const half = size / 2;
  const comparison = study.comparison_hour;
  return (
    <div className="res-layout">
      <section className="hz-panel res-left">
        <div className="hz-head">
          <h3>Modeled footprints</h3>
          <div className="switcher" role="group" aria-label="Terrain inputs">
            {["mapped", "analytical"].map((k) => (
              <button key={k} onClick={() => choose(k)} aria-pressed={terrain === k}>
                {k === "mapped" ? "Mapped" : "Analytical"}
              </button>
            ))}
          </div>
        </div>
        <div className="res-map">
          {layers.some((q) => q.isError) ? (
            <button className="control" onClick={() => layers.forEach((q) => q.refetch())}>Retry footprints</button>
          ) : missing ? (
            <span role="status">Mapped data unavailable</span>
          ) : layers.some((q) => !q.data) ? (
            <span role="status">Computing both grids…</span>
          ) : (
            <svg role="img" aria-label={"120 m and 40 m modeled footprints at hour " + hour}
                 viewBox={[-half, -half, size, size].join(" ")}>
              <defs>
                <pattern id="metre-grid" width="1000" height="1000" patternUnits="userSpaceOnUse">
                  <path d="M0 1000V0H1000" stroke="#345464" fill="none" strokeWidth="16" />
                </pattern>
              </defs>
              <rect x={-half} y={-half} width={size} height={size} fill="url(#metre-grid)" />
              {layers.map((q, i) => (
                <g key={i} stroke={color[i]} fill={color[i]} fillOpacity=".33" fillRule="evenodd">
                  {paths(q.data?.features[hour - 1]?.geometry, scene).map((path, j) => (
                    <path key={j} d={path} vectorEffect="non-scaling-stroke" strokeWidth="1.6" />
                  ))}
                </g>
              ))}
              <circle r="78" fill="#fff" stroke="#0c202f" strokeWidth="28" />
              <path d="M-3600 3390v100h1000v-100" stroke="#dcecf1" strokeWidth="25" fill="none" />
              <g fill="#dcecf1" fontSize="236" textAnchor="middle">
                <text x="-3100" y="3280">1 km</text><text x="3400" y="-3220">↑ N</text>
              </g>
            </svg>
          )}
        </div>
        <div className="hz-head">
          <span className="hz-note">● Ignition · {size / 1000} km square</span>
          <button className="res-reset" onClick={() => setHour(comparison)}>
            <LocateFixed size={14} /> Hour {comparison} comparison
          </button>
        </div>
        <label className="res-time">Hour {hour}
          <input type="range" min="1" max={scene.duration_hours} value={hour}
            aria-label="Elapsed hours" onChange={(e) => setHour(+e.target.value)} />
          <span>{scene.duration_hours} h</span>
        </label>
      </section>
      <div className="res-stack">
        <section className="hz-panel">
          <div className="hz-head">
            <h3>Burned area at hour {hour}</h3>
            <span className="hz-note">{terrain === "mapped" ? "3DEP + LANDFIRE" : "Estimated terrain and fuels"}</span>
          </div>
          <div className="res-pair">
            {pair.map((r, i) => (
              <div key={r.cell_size_m}>
                <span className="res-key" style={{ color: color[i] }}>● {r.cell_size_m} m cells</span>
                <strong>{r.hourly_acres[hour-1] == null ? "—" : area(r.hourly_acres[hour-1], us)}</strong>
                <small>{r.grid_dimension} × {r.grid_dimension} cells</small>
                {r.nonburnable_pct != null && <small>{round(r.nonburnable_pct)}% nonburnable</small>}
                {r.status === "nonburnable" && <small>Start blocked</small>}
              </div>
            ))}
          </div>
          {clipped && <p className="hz-warn" role="status">Spread reached the grid edge. Area outside the grid is missing.</p>}
          <div className="res-bars" aria-label="Hourly area by grid" role="group">
            {Array.from({ length: scene.duration_hours }, (_, i) => (
              <button key={i} aria-label={"Show hour " + (i+1)} aria-pressed={hour === i + 1} onClick={() => setHour(i+1)}>
                <span>{pair.map((r, j) => (
                  <b key={j} style={{ height: ((r.hourly_acres[i] ?? 0) / max * 100) + "%", background: color[j],
                    opacity: r.first_boundary_hour && i+1 >= r.first_boundary_hour ? .48 : 1 }} />
                ))}</span>{i+1}
              </button>
            ))}
          </div>
          <small>Elapsed hours · Faded bars include edge contact</small>
        </section>
        <section className="hz-panel">
          <h3>At hour {comparison} · 40 m compared with 120 m</h3>
          <div className="res-pair">
            <div><strong>{change == null ? "—" : (change > 0 ? "+" : "") + round(change, 1) + "%"}</strong>Area change</div>
            <div><strong>{stats?.overlap_pct == null ? "—" : round(stats.overlap_pct, 1) + "%"}</strong>Footprint overlap</div>
          </div>
          <p className="hz-note">Overlap measures the shared area divided by the combined footprint.
            This comparison shows sensitivity to cell size. Both runs use reconstructed weather.</p>
          <div className="hz-tools">
            {layers.map((q, i) => (
              <button key={i} className="control" disabled={!q.data?.features.length} onClick={() =>
                downloadJson(q.data, [scene.event_id, terrain, pair[i].cell_size_m + "m"].join("-") + ".geojson")}>
                <Download size={14} /> {pair[i].cell_size_m} m GeoJSON
              </button>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

export function ResolutionStudy({ us }: { us: boolean }) {
  const [index, select] = useState(0);
  const { data, error, refetch } = useFeed<Study>("validation/resolution");
  if (!data?.events.length) return (
    <div role="status">{error || data ? <button className="control" onClick={() => refetch()}>Retry grid study</button>
      : "Comparing archived terrain grids…"}</div>
  );
  const scene = data.events[index] ?? data.events[0];
  return (
    <div className="hz">
      <div className="hz-head">
        <div>
          <h2>Grid resolution</h2>
          <p>One ignition, two cell sizes and the same weather.</p>
        </div>
        <select aria-label="Resolution event" className="control res-event" value={index} onChange={(e) => select(+e.target.value)}>
          {data.events.map((s, i) => (
            <option key={s.event_id} value={i}>{s.name.split(" (")[0].split(" Heat Dome")[0]}</option>
          ))}
        </select>
      </div>
      <Comparison key={scene.event_id} scene={scene} study={data} us={us} />
      <details className="hz-panel">
        <summary>Sources and interpretation</summary>
        <p>{data.source}</p>
        <ul className="hz-note">{data.limitations.map((v) => <li key={v}>{v}</li>)}</ul>
      </details>
    </div>
  );
}

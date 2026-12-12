import { useEffect, useMemo, useState } from "react";
import { Download, Pause, Play } from "lucide-react";
import { area, clock, round, useFeed } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";

type Run = {
  model: string; interior_iou: number | null; predicted_acres: number; iou: number | null; precision: number | null;
  recall: number | null; brier_score: number | null; boundary_reached: boolean;
};
type Observation = {
  object_id: number; observed_at: string; elapsed_hours: number; observed_acres: number;
  method: string; quality_flags?: string[]; source_url: string; runs: Run[];
};
type Incident = {
  event_id: string; name: string; start: string; latitude: number; longitude: number;
  station_id: string; station_distance_km: number; observations: Observation[];
  arrival: {model:string;interval_cells:number;on_time_pct:number|null;missed_pct:number|null;early_pct:number|null}[];
  nist?: {cells:number;source_url:string;runs:{model:string;by_report_pct:number|null}[]}|null;
};
export type Perimeters = {
  events: Incident[]; limitations: string[]; source_url: string; cell_size_m:number;
  grid_dimension:number; ensemble_members:number;
};
const titles: Record<string,string> = {
  observed:"Mapped perimeter", baseline:"Radial reference", grid:"2D spread", terrain:"Experimental 2D", ensemble:"Ensemble",
};
const pct = (v: number | null) => v == null ? "—" : round(100 * v, 1) + "%";
const score = (v: number | null) => v == null ? "—" : v.toFixed(4);

// Use one local projection for playback. The backend scores the original grid.
function project(features: GeoJSON.Feature[], event: Incident) {
  const cos = Math.cos(event.latitude * Math.PI / 180);
  function local(p: GeoJSON.Position) {
    return [(p[0] - event.longitude) * cos * 111.32, (event.latitude - p[1]) * 111.32];
  }
  function rings(g: GeoJSON.Geometry): GeoJSON.Position[][] {
    if (g.type === "Polygon") return g.coordinates;
    if (g.type === "MultiPolygon") return g.coordinates.flat();
    if (g.type === "GeometryCollection") return g.geometries.flatMap(rings);
    return [];
  }
  let minX = 0, minY = 0, maxX = 0, maxY = 0;
  const shapes = features.filter(f => f.geometry != null).map(f => {
    const loops = rings(f.geometry).map(line => line.map(local));
    for (const line of loops) for (const [x,y] of line) {
      minX = Math.min(x,minX); minY = Math.min(y,minY); maxX = Math.max(x,maxX); maxY = Math.max(y,maxY);
    }
    return { model: f.properties?.model, at: f.properties?.observed_at, loops };
  });
  const scale = Math.min(420/Math.max(maxX-minX,.1),270/Math.max(maxY-minY,.1));
  const cx = 240-(maxX+minX)*scale/2, cy = 160-(maxY+minY)*scale/2;
  const paths = shapes.map(({model, at, loops}) => ({ model, at,
    path: loops.map(line => "M"+line.map(([x,y]) =>
      (cx+x*scale).toFixed(2)+","+(cy+y*scale).toFixed(2)).join("L")+"Z").join(" "),
  }));
  const km = [50,20,10,5,2,1,.5,.1].find(k=>k*scale<105) ?? .01;
  return {paths,cx,cy,km,bar:km*scale};
}

function Footprints({event, obs, run, cell}: {event:Incident;obs:Observation;run:Run;cell:number}) {
  const model = run.model;
  const [showBand, toggleBand] = useState(false);
  const layers = useFeed<GeoJSON.FeatureCollection>("validation/perimeters/"+event.event_id);
  const display = useMemo(() => project(layers.data?.features ?? [], event),[event,layers.data]);
  if (layers.error) return <button className="control" onClick={()=>layers.refetch()}>Retry footprints</button>;
  if (!layers.data) return <p role="status">Loading footprints…</p>;
  const {paths,cx,cy,km,bar} = display;
  return <>
    <div className="ev-pair">
      {["observed", model].map(k => {
        const color = k === "observed" ? "#50ddcb" : "#ff9a55";
        const active = paths.filter(p=>p.model===k && p.at===obs.observed_at && p.path);
        return <figure key={k} className="ev-footprint">
          <figcaption style={{color}}>{titles[k] ?? k}</figcaption>
          <svg role="img" aria-label={(titles[k] ?? k)+" at "+obs.observed_at} viewBox="0 0 480 320">
            {paths.filter(p=>p.model==="observed" && p.at===obs.observed_at && k!=="observed").map(({path},i)=>
              <path key={i} d={path} fill="none" stroke="#50ddcb" strokeDasharray="4 4" strokeWidth="1.5"/>)}
            {active.map(({path},i)=><path key={i} d={path} fill={color} fillRule="evenodd" fillOpacity=".47" strokeWidth="1.4" stroke={color}/>)}
            {showBand && paths.filter(p=>p.model==="mapping_band" && p.at===obs.observed_at).map(({path},i)=>
              <path key={i} d={path} fill="#ffe68f" fillRule="evenodd" fillOpacity=".55"/>)}
            <circle cx={cx} cy={cy} r="5" stroke="#071923" strokeWidth="2" fill="white"/>
            {!active.length && <text x="240" y="160" textAnchor="middle" fill="white">No footprint</text>}
            <g fill="#bed3db" fontSize="14">
              <path d={"M18 297v5h"+bar+"v-5"} stroke="#bed3db" fill="none" strokeWidth="2"/>
              <text x="18" y="290">{km} km</text><text x="439" y="29">N ↑</text>
            </g>
          </svg>
        </figure>;
      })}
    </div>
    <div className="hz-head"><span className="hz-note">White dot · reported start　 Dashed line · mapped edge</span>
      <label className="check"><input type="checkbox" checked={showBand} onChange={e=>toggleBand(e.target.checked)} /> Show edge uncertainty</label>
      <button className="control" onClick={()=>downloadJson(layers.data,event.event_id+"-progression.geojson")}>
        <Download size={15}/> Save GeoJSON</button></div>
    {showBand && <p className="hz-note" role="status">The yellow band spans one {cell} m cell on each side of the mapped edge.
      Excluding those cells gives {pct(run.interior_iou)} overlap. This measures sensitivity to the boundary. It is not a probability interval.</p>}
  </>;
}

export default function Progression({report,us}:{report:Perimeters;us:boolean}) {
  const [incident,select] = useState(0);
  const [model,compare] = useState("grid");
  const [frame,seek] = useState(0);
  const [playing,play] = useState(false);
  const event = report.events[incident];
  const count = event?.observations.length ?? 0;
  const obs = event?.observations[frame];
  const run = obs?.runs.find(r=>r.model===model) ?? obs?.runs[0];
  useEffect(()=>{
    if (!playing || count<2) return;
    const timer = window.setInterval(()=>seek(i=>(i+1)%count),2000);
    return ()=>window.clearInterval(timer);
  },[playing,count]);
  if (!obs || !run) return <p role="status">No comparable time-stamped footprints available.</p>;
  const arrival = event.arrival?.find(r=>r.model===model);
  const presence = event.nist?.runs.find(r=>r.model===model);
  return <section className="hz-panel ev-history">
    <div className="hz-head">
      <h3>Fire progression</h3>
      <div className="hz-tools">
        <select aria-label="Progression fire" value={incident} onChange={e=>{play(false);seek(0);select(+e.target.value);}}>
          {report.events.map((e,i)=><option key={e.event_id} value={i}>{e.name}</option>)}
        </select>
        <select aria-label="Comparison model" value={run.model} onChange={e=>compare(e.target.value)}>
          {obs.runs.map(r=><option key={r.model} value={r.model}>{titles[r.model] ?? r.model}</option>)}
        </select>
      </div>
    </div>
    <div className="ev-play">
      <button className="control" aria-label={playing?"Pause progression":"Play progression"} onClick={()=>play(!playing)}>
        {playing?<Pause size={15}/>:<Play size={15}/>}
      </button>
      <input type="range" min="0" max={count-1} step="1" aria-label="Perimeter update" value={frame}
        onChange={e=>{play(false);seek(+e.target.value);}} />
      <span>{frame+1} / {count} · {clock(obs.observed_at,true)} PT · +{round(obs.elapsed_hours,2)} h</span>
    </div>
    <Footprints event={event} obs={obs} run={run} cell={report.cell_size_m}/>
    <div className="ev-numbers">
      <div>Mapped area<strong>{area(obs.observed_acres,us)}</strong></div>
      <div>Modeled area<strong>{area(run.predicted_acres,us)}</strong></div>
      <div>Footprint overlap<strong>{pct(run.iou)}</strong></div>
      <div>Mapped cells hit<strong>{pct(run.recall)}</strong></div>
    </div>
    <p className="hz-note">{run.boundary_reached && <span className="hz-warn">Spread reached the analysis edge. </span>}
      <a href={obs.source_url || report.source_url} target="_blank" rel="noreferrer">Perimeter record</a> · {obs.method} ·
      Weather from {event.station_id}, {round(event.station_distance_km)} km away. Mapping can lag fire arrival.</p>
    {obs.quality_flags?.length ? <p className="hz-warn">{obs.quality_flags.map(x=>x.replaceAll("_"," ")).join(" · ")}</p> : null}
    <div className="ev-scroll">
      <table aria-label="Models at this perimeter update">
        <thead><tr><th>Model</th><th>Overlap</th><th>Precision</th><th>Recall</th><th>Brier ↓</th></tr></thead>
        <tbody>{obs.runs.map(r=><tr key={r.model} className={r.model===run.model?"ev-active":""}>
          <th><button onClick={()=>compare(r.model)}>{titles[r.model] ?? r.model}</button></th>
          <td>{pct(r.iou)}</td><td>{pct(r.precision)}</td><td>{pct(r.recall)}</td><td>{score(r.brier_score)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p className="hz-note">Overlap is the intersection divided by the union. Brier measures squared error in cell burn probabilities.
      {arrival && <> Across the incident, {round(arrival.interval_cells,0)} cells had mapped arrival intervals.
        {arrival.on_time_pct != null && <> {round(arrival.on_time_pct)}% arrived in the same interval.</>}</>}
      {presence && presence.by_report_pct!=null && event.nist &&
        <> The simulation reached {round(presence.by_report_pct)}% of {event.nist.cells} <a href={event.nist.source_url}>NIST observation cells</a> by report time.</>}
    </p>
    <details><summary>How to interpret these comparisons</summary>
      {report.limitations?.map(t=><p className="hz-note" key={t}>{t}</p>)}
    </details>
  </section>;
}

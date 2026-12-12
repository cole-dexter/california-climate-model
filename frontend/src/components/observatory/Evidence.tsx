import { useState } from "react";
import { ArrowUpRight, RefreshCw } from "lucide-react";
import { clock, round, useFeed } from "@/lib/observatory";
import HazardEvidence from "./HazardEvidence";
import CalibrationPanel from "./CalibrationPanel";
import FieldObservations from "./FieldObservations";
import Progression, { type Perimeters } from "./Progression";
import "./hazards.css";
import "./evidence.css";

type Location = {lat:number;lon:number;us:boolean};
type Health = {
  mode:string; as_of:string;
  sources: {id:string;name:string;url:string;status:string;detail:string;max_age_hours:number;count:number}[];
  observations:{source:string;observed_at:string;age_hours:number;fresh:boolean}[];
};
function HealthPanel({lat,lon}:Location) {
  const [live,setLive]=useState(false);
  const q=useFeed<Health>("environment/nearby?latitude="+lat+"&longitude="+lon+"&radius_km=75&live="+live,live);
  const data=q.error?undefined:q.data;
  return <section className="hz-panel">
    <div className="hz-head"><h3>Data health · 75 km</h3>
      <div className="hz-tools">
        <select aria-label="Data health source" value={live?"live":"archive"} onChange={e=>setLive(e.target.value==="live")}>
          <option value="archive">Archive samples</option><option value="live">Live sources</option>
        </select>
        <button className="control" onClick={()=>q.refetch()} disabled={q.isFetching}><RefreshCw size={14}/> Refresh</button>
      </div>
    </div>
    <p className="hz-note">{live?"Live requests exclude expired observations. A missing feed cannot rule out hazards.":"Archive ages are relative to the selected check time. Historical samples cannot establish current conditions."}</p>
    {data ? <>
      <p className="hz-note">Checked {new Date(data.as_of).toLocaleString("en-US",{timeZone:"America/Los_Angeles"})} PT · {lat.toFixed(3)}, {lon.toFixed(3)}</p>
      <div className="ev-scroll"><table aria-label="Source status and observation ages">
        <thead><tr><th>Provider</th><th>Status</th><th>Records</th><th>Latest returned</th><th>Age limit</th></tr></thead>
        <tbody>{data.sources.map(s=>{
          const row=data.observations.filter(r=>r.source===s.id).sort((a,b)=>a.age_hours-b.age_hours)[0];
          const status=!row?s.status==="unavailable"?"Unavailable":"No match":!row.fresh?"Expired":live?"Within limit":"Archive";
          return <tr key={s.id}><th><a href={s.url} rel="noreferrer" target="_blank">{s.name}</a>
            <small>{s.detail}</small></th><td className={status==="Expired"||status==="Unavailable"?"hz-warn":""}>{status}</td>
            <td>{s.count}</td><td>{row?<>{clock(row.observed_at,true)} PT<small>{round(row.age_hours)} h old</small></>:"—"}</td>
            <td>{round(s.max_age_hours)} h</td></tr>;
        })}</tbody>
      </table></div></> : <p role="status">{q.error?"Data health unavailable":"Checking sources…"}</p>}
  </section>;
}

type Metric = {brier:number};
type Scores = {original:Metric; experimental:Metric; seasonal:Metric};
type Calibration = {n:number;start:string;end:string;metrics:Scores;months:{month:string;n:number;metrics:Scores}[]};
type Indicators = {matched_hours:number;indicators:{label:string;recall_pct:number|null}[]};
const sections=["Overview","Fire progression","Discovery","Weather","Field observations","Data health"] as const;
type Section = typeof sections[number];

function History({data}:{data:Calibration}) {
  const [selected,select]=useState(data.months.length-1);
  const row=data.months[selected];
  const rows=[["original","Current"],["experimental","Regional"],["seasonal","Seasonal"]] as const;
  const max=Math.max(.01,...data.months.flatMap(m=>rows.map(([id])=>m.metrics[id].brier)));
  return <section className="hz-panel">
    <div className="hz-head"><h3>Discovery forecast error</h3><div className="hz-tools">
      {rows.map(([id,label])=><span key={id} className={"ev-key "+id}>{label}</span>)}</div></div>
    <p className="hz-note">Brier score by month · lower is better. Compare {round(data.n,0)} station-days from {data.start} through {data.end}.</p>
    <div className="ev-bars">{data.months.map((item,i)=>
      <button key={item.month} aria-pressed={selected===i} onClick={()=>select(i)} aria-label={"Scores for "+item.month}>
        <span>{rows.map(([id])=><i key={id} className={id} style={{height:item.metrics[id].brier/max*100+"%"}} />)}</span>
        {String(item.month).slice(-2)}
      </button>)}</div>
    <div aria-live="polite" className="ev-numbers">
      <div>{row.n} station-days<strong>{row.month}</strong></div>
      {rows.map(([id,label])=><div key={id}>{label}<strong>{row.metrics[id].brier.toFixed(4)}</strong></div>)}
    </div>
  </section>;
}

export default function Evidence(props: Location) {
  const [section,open] = useState<Section>("Overview");
  const overview=section==="Overview";
  const calibration=useFeed<Calibration>(overview?"validation/calibration":null);
  const growth=useFeed<Perimeters>(overview||section==="Fire progression"?"validation/perimeters":null);
  const hazards=useFeed<Indicators>(overview?"validation/hazards":null);
  const gate=useFeed<{candidates:{name:string;status:string;checks:Record<string,boolean>}[];policy:string}>(overview?"validation/candidate-checks":null);
  const future=useFeed<{issued:number;scored:number}>(overview?"validation/prospective":null,true);
  const metrics=calibration.data?.metrics;
  const frames=growth.data?.events?.flatMap(e=>e.observations);
  const items:[string,string,string,Section][]=[
    ["Discovery · Brier",metrics?metrics.experimental.brier.toFixed(4):"—",metrics?"Regional trial · current "+metrics.original.brier.toFixed(4):"Regional trial","Discovery"],
    ["Fire progression",frames?frames.length+" maps":"—","Timed perimeter comparisons","Fire progression"],
    ["Forecast checks",hazards.data?.matched_hours?round(hazards.data.matched_hours,0):"—","Matched station-hours","Weather"],
    ["Prospective",future.data?round(future.data.scored,0)+" scored":"—",future.data?round(future.data.issued,0)+" issued locally":"Local database","Discovery"],
  ];
  const failed=[calibration,growth,hazards,future,gate].filter(q=>q.isError);
  return <div className="hz ev">
    <div className="hz-head"><div>
      <span className="eyebrow">Model evaluation</span><h2>Evidence</h2>
      <p>Compare model runs with archived observations and inspect the sources near your location.</p>
    </div><span className="hz-note">{props.lat.toFixed(4)}° N · {Math.abs(props.lon).toFixed(4)}° W</span></div>
    <div className="ev-tabs" role="group" aria-label="Evidence sections">{sections.map(s=>
      <button key={s} onClick={()=>open(s)} aria-pressed={s===section}>{s}</button>)}</div>
    {overview && <>
      <div className="ev-summary">{items.map(([label,value,note,target])=>
        <button key={label} onClick={()=>open(target)}>
          <ArrowUpRight size={16}/>{label}<strong>{value}</strong><small>{note}</small>
        </button>)}</div>
      {!!failed.length && <button className="control" onClick={()=>failed.forEach(q=>q.refetch())}>Retry unavailable checks</button>}
      {calibration.data && <History data={calibration.data}/>}
      {gate.data && <section className="hz-panel">
        <h3>Model review</h3>
        <p className="hz-note">{gate.data.policy}</p>
        <div className="ev-scroll"><table aria-label="Review status">
          <thead><tr><th>Candidate</th><th>Status</th><th>Unmet criteria</th></tr></thead>
          <tbody>{gate.data.candidates.map(r=><tr key={r.name}>
            <th className="capitalize">{r.name.replaceAll("_"," ")}</th>
            <td className="hz-warn">{r.status==="hold"?"Hold":"Independent test needed"}</td>
            <td style={{whiteSpace:"normal"}}>{Object.entries(r.checks).filter(([,pass])=>!pass).map(([k])=>k.replaceAll("_"," ")).join(" · ") || "Independent test"}</td>
          </tr>)}</tbody>
        </table></div>
      </section>}
      <p className="hz-note">Historical studies use different data and geographic scales. Follow official warnings for safety decisions.</p>
    </>}
    {section==="Fire progression" && (growth.data?.events?.length?<Progression report={growth.data} us={props.us}/>:
      growth.isFetching?<p role="status">Matching time-stamped fire maps…</p>:<button className="control" onClick={()=>growth.refetch()}>Retry progression study</button>)}
    {section==="Weather" && <HazardEvidence {...props}/>}
    {section==="Discovery" && <CalibrationPanel/>}
    {section==="Field observations" && <FieldObservations {...props}/>}
    {section==="Data health" && <HealthPanel {...props}/>}
  </div>;
}

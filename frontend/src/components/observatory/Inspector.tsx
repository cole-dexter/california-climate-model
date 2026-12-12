import {
  AlertTriangle,
  ChevronDown,
  Droplets,
  Flame,
  Mountain,
  Navigation2,
  Wind,
  Thermometer,
  ChartNoAxesColumn,
  CloudRain,
  Play,
  Pause,
} from "lucide-react";
import { useEffect, useState } from "react";
import { SpreadLimits, SpreadStatus } from "./SpreadStatus";
import {
  AQ,
  Hour,
  Perimeter,
  Point,
  Scene,
  Settings,
  Spread,
  Timeline,
  area,
  cardinal,
  clock,
  elevation,
  models,
  rain,
  round,
  speed,
  temp,
} from "@/lib/observatory";

function Gauge({
  label,
  value,
  next,
  fwi = false,
}: {
  label: string;
  value: number;
  next?: number;
  fwi?: boolean;
}) {
  const cuts = fwi ? [8, 18, 30, 50] : [20, 40, 60, 80];
  const band = cuts.filter((n) => value >= n).length;
  const diff = next === undefined ? null : next - value;
  const levels = ["Low", "Moderate", "High", "Very high", "Extreme"];
  const colors = ["#49d6b1", "#b5d664", "#f8be59", "#ff9155", "#ff725f"];
  return (
    <div className="gauge" title={"Display bands start at 0, " + cuts.join(", ") + ". Local model scale."}>
      <div className="soft">{label}</div>
      <div className="gauge-value">
        <b>{round(value)}</b>
        <span style={{ color: colors[band] }}>{levels[band]}</span>
      </div>
      <div className="bands">
        {colors.map((color, i) => (
          <i key={color} style={{ background: color, opacity: i > band ? 0.16 : 1 }} />
        ))}
      </div>
      <div className="sub">
        {diff === null ? "End of timeline" : (diff > 0 ? "+" : "") + round(diff) + " next hour"}
      </div>
    </div>
  );
}

function Distribution({ spread, us }: { spread: Spread; us: boolean }) {
  const bins = spread.burned_area_acres_histogram;
  const stats = spread.burned_area_acres_stats;
  if (!bins?.length || !stats) return null;
  const max = Math.max(...bins.map((b) => b.count), 1);
  return (
    <>
      <div
        className="hist"
        role="img"
        aria-label={
          "Burn area distribution. " +
          bins
            .map((b) => area(b.lower_acres, us) + " to " + area(b.upper_acres, us) + ", " + b.count + " runs")
            .join(". ")
        }
      >
        {bins.map((b, i) => (
          <i
            key={i}
            style={{ height: Math.max(2, (b.count / max) * 100) + "%" }}
            title={area(b.lower_acres, us) + " – " + area(b.upper_acres, us) + " · " + b.count + " runs"}
          />
        ))}
      </div>
      <div className="section-line sub">
        <span>P10 · {area(stats.p10, us)}</span>
        <span>P90 · {area(stats.p90, us)}</span>
      </div>
    </>
  );
}

function SpreadClock({ value, max, set }: { value: number; max: number; set: (n: number) => void }) {
  const [running, run] = useState(false);
  useEffect(() => {
    if (!running) return;
    if (value === max) {
      run(false);
      return;
    }
    const timeout = setTimeout(() => set(value + 1), 900);
    return () => clearTimeout(timeout);
  }, [running, value, max, set]);
  return (
    <div className="spread-clock">
      <button
        className="control"
        aria-label={running ? "Pause spread" : "Play spread"}
        onClick={() => {
          if (value === max) set(0);
          run(!running);
        }}
      >
        {running ? <Pause size={15} /> : <Play size={15} />}
      </button>
      <label className="sub">
        Elapsed spread · {value} h
        <input
          aria-label="Elapsed spread"
          type="range"
          min={0}
          max={max}
          value={value}
          onChange={(e) => {
            run(false);
            set(+e.target.value);
          }}
        />
      </label>
    </div>
  );
}

type Props = {
  playing: boolean;
  point: Point;
  scene: Scene;
  source: string;
  data: Timeline;
  hour: Hour;
  index: number;
  us: boolean;
  settings: Settings;
  spread?: Spread;
  failed: boolean;
  aq?: AQ;
  observed?: Perimeter;
  showObserved: boolean;
  toggleObserved: () => void;
  review: () => void;
  elapsed?: number;
  setElapsed: (v: number) => void;
  wet: boolean;
};
export function Inspector({
  point,
  playing,
  scene,
  source,
  data,
  hour: h,
  index,
  us,
  settings,
  spread,
  failed,
  aq,
  observed,
  showObserved,
  toggleObserved,
  review,
  elapsed,
  setElapsed,
  wet,
}: Props) {
  const [open, setOpen] = useState(false);
  const live = scene === "live",
    replay = scene === "replay";
  const model = replay ? "2d" : settings.model;
  const next = data.timeline[index + 1];
  const stats = spread?.burned_area_acres_stats;
  const acres =
    elapsed === 0 && spread
      ? 0
      : (spread?.isochrones?.find((i) => i.hour === elapsed)?.burned_acres ??
        stats?.p50_median ??
        spread?.spread_area_acres ??
        spread?.burned_area_acres);
  const land = spread?.landscape;
  const height = land?.ignition_elevation_m ?? data.location?.elevation_m;
  const label =
    point.name ||
    (point.lat === 34.1408 && point.lon === -118.8062
      ? "Malibu, CA"
      : data.location?.climate_zone?.replaceAll("_", " ") || "Selected point");
  return (
    <aside aria-label="Selected location" className={"inspector" + (open ? " expanded" : "")}>
      <section className="place">
        <div className="section-line">
          <div className="eyebrow">{source}</div>
          <span className="sub">{clock(h.timestamp, true)} PT</span>
        </div>
        <h2>{label}</h2>
        <div className="coordinates">
          {point.lat.toFixed(3)}° N &nbsp; {Math.abs(point.lon).toFixed(3)}° W
          {height != null && (
            <>
              {" "}
              <Mountain size={14} />
              {elevation(height, us)}
            </>
          )}
        </div>
        <div className="readings">
          <div>
            <span>
              <Thermometer />
              Temp
            </span>
            <b>{temp(h.temperature_c, us)}</b>
          </div>
          <div>
            <span>
              <Droplets />
              Humidity
            </span>
            <b>{round(h.humidity_pct)}%</b>
          </div>
          <div>
            <span>
              <Wind />
              Wind · {cardinal(h.wind_direction_deg)}
            </span>
            <b>{speed(h.wind_speed_ms, us)}</b>
          </div>
        </div>
        <button className="more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {wet
            ? "Precipitation · " + rain(h.precipitation_mm_hr, us) + "/h"
            : "FWI " + round(h.fwi) + (h.critical_fire_weather ? " · Critical conditions" : "")}
          <span>
            {open ? "Less" : "Details"} <ChevronDown size={16} />
          </span>
        </button>
      </section>
      <section className="indices">
        <div className="section-line">
          <h3>
            <Flame />
            Fire weather
          </h3>
          {h.risk_score != null && (
            <span className="risk" title={"Modeled risk level · " + h.risk_level?.replaceAll("_", " ")}>
              Risk score · {round(h.risk_score * 100, 0)}/100
            </span>
          )}
        </div>
        <div className="gauges">
          <Gauge label="Canadian FWI" value={h.fwi} next={next?.fwi} fwi />
          <Gauge label="Fosberg FFWI" value={h.fosberg_ffwi} next={next?.fosberg_ffwi} />
        </div>
        {h.critical_fire_weather && (
          <div className="critical">
            <AlertTriangle size={16} />
            {replay ? "Replay" : live ? "Model" : "Simulation"} · Critical fire weather
          </div>
        )}
        <div className="section-line sub">
          <span>VPD {round(h.vpd_kpa, 2)} kPa</span>
          <span>
            <CloudRain size={14} /> {rain(h.precipitation_mm_hr, us)}/h
          </span>
          <span>
            <Navigation2 size={13} style={{ transform: "rotate(" + (h.wind_direction_deg + 180) + "deg)" }} />{" "}
            From {round(h.wind_direction_deg, 0)}°
          </span>
        </div>
        {h.ffmc != null && h.dmc != null && h.dc != null && (
          <details className="sub">
            <summary>Fuel moisture codes</summary>
            <div className="section-line">
              <span>FFMC {round(h.ffmc)}</span>
              <span>DMC {round(h.dmc)}</span>
              <span>DC {round(h.dc)}</span>
            </div>
          </details>
        )}
        {live && (
          <p className="sub">
            Current US AQI ·{" "}
            {aq?.status === "live" && aq.us_aqi != null
              ? aq.us_aqi +
                " " +
                aq.category +
                (aq.pm2_5_ug_m3 != null ? " · PM₂.₅ " + aq.pm2_5_ug_m3 + " µg/m³" : "") +
                (aq.observed_at ? " · " + clock(aq.observed_at) + " PT" : "")
              : "Unavailable"}
          </p>
        )}
      </section>
      {wet ? (
        <section>
          <h3>
            <CloudRain />
            Reconstructed precipitation
          </h3>
          <h2>
            {rain(
              data.timeline.slice(0, index + 1).reduce((a, b) => a + b.precipitation_mm_hr, 0),
              us,
            )}
          </h2>
          <p className="soft">Total across the selected hourly samples.</p>
        </section>
      ) : (
        <section className="spread">
          <div className="section-line">
            <h3>
              <ChartNoAxesColumn />
              Modeled spread
            </h3>
            <span className="sub">
              {models[model]}
              {model === "mc" ? " · " + round(spread?.ensemble_members ?? settings.members) + " runs" : ""}
            </span>
          </div>
          {acres != null ? (
            <>
              <div className="burn-area">
                <strong>{area(acres, us)}</strong>
                <span>
                  {elapsed ?? settings.duration} h {stats ? "median area" : "burned area"}
                </span>
              </div>
              {spread && <Distribution spread={spread} us={us} />}
              {model === "2d" && !replay && !!spread?.isochrones?.length && (
                <SpreadClock max={settings.duration} value={elapsed ?? 0} set={setElapsed} />
              )}
            </>
          ) : (
            <p className="soft" role="status">
              {failed
                ? "Spread unavailable for this point."
                : playing && !replay
                  ? "Pause the timeline to compute spread."
                  : settings.landscape && model !== "elliptical"
                    ? "Loading terrain and calculating spread…"
                    : "Calculating spread…"}
            </p>
          )}
          {model === "2d" && !replay && settings.duration > data.timeline.length - index && (
            <p className="sub">Weather after the outlook holds at the last available hour.</p>
          )}
          {spread && <SpreadStatus spread={spread} us={us} />}
          {replay && (
            <p className="sub">
              {observed?.status === "available" ? (
                <>
                  <label>
                    <input type="checkbox" checked={showObserved} onChange={toggleObserved} /> Show final
                    perimeter
                  </label>{" "}
                  ·{" "}
                  <a href={observed.source_url} target="_blank" rel="noreferrer">
                    CAL FIRE
                  </a>{" "}
                  {observed.date}
                </>
              ) : (
                "Final perimeter unavailable"
              )}
            </p>
          )}
        </section>
      )}
      {!wet && spread && (
        <SpreadLimits
          spread={spread}
          hasBreaks={model === "2d" && settings.fuelBreaks.length > 0}
          review={review}
        />
      )}
    </aside>
  );
}

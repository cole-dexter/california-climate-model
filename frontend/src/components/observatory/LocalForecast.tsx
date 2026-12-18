import { useState } from "react";
import { ChartNoAxesColumn, CloudLightning, Droplets, Gauge, Thermometer, Wind } from "lucide-react";
import { Block, Context, distance, hourLabel, Outlook, short, stamp } from "@/lib/local";
import { temp } from "@/lib/observatory";

export function Forecast({
  data,
  forecast: f,
  context,
  imperial,
}: {
  data: Outlook;
  forecast: Block;
  context: Context;
  imperial: boolean;
}) {
  const peak = f.hours.reduce((a, h, i) => (h.weather > f.hours[a].weather ? i : a), 0);
  const [focus, setFocus] = useState(peak);
  const count = f.hours.length;
  const active = focus < count ? focus : peak;
  const current = f.hours[active];
  const maximum = Math.max(...f.hours.flatMap((h) => [h.weather, h.calendar]), 0.00001) * 1.1;
  const ratio = (p: number) => (100 * p) / maximum + "%";
  const station = context.station;
  const delta = 100 * (f.weather - f.calendar);
  const highlighted = delta > 0.05 ? "above" : delta < -0.05 ? "below" : "near";
  const gust = (v: number) => (imperial ? (v * 2.23694).toFixed(0) + " mph" : v.toFixed(1) + " m/s");
  const byTile = [...f.nearby].sort((a, b) => b.north - a.north || a.east - b.east);

  return (
    <section className="lc-panel lc-forecast">
      <div className="lc-line">
        <h2>
          <ChartNoAxesColumn /> Wildfire discovery
        </h2>
        <span className="lc-tag">Experimental · {count} h</span>
      </div>
      {(f.prior_cycle || count < 24) && (
        <p role="status" className="lc-warn">
          Earlier NOAA bulletin.{" "}
          {count < 24
            ? `Only ${count} future ${count === 1 ? "hour remains" : "hours remain"}. The estimate covers this shorter period.`
            : "The new cycle is unavailable for this location."}
        </p>
      )}
      <div className="lc-risk">
        <strong>{short(f.weather)}</strong>
        <div>
          <h3>Chance of at least one recorded discovery</h3>
          <p>
            In a 20 × 20 km square · {highlighted} the {short(f.calendar)} place and season estimate
          </p>
        </div>
      </div>
      <div className="lc-line lc-chart-head">
        <span>
          {stamp(f.start)} – {stamp(f.end)}
        </span>
        <div>
          <i /> Forecast <i /> Without weather
        </div>
      </div>
      <div className="lc-histogram" role="group" aria-label="Hourly discovery estimates">
        <div className="lc-axis" aria-hidden="true">
          <span>{short(maximum)}</span>
          <span>{short(maximum / 2)}</span>
          <span>0%</span>
        </div>
        {f.hours.map((h, i) => (
          <button
            key={h.start}
            aria-pressed={i === active}
            tabIndex={i === active ? 0 : -1}
            aria-label={`${stamp(h.start)}, forecast ${short(h.weather)}, without weather ${short(h.calendar)}`}
            onFocus={() => setFocus(i)}
            onClick={() => setFocus(i)}
            onKeyDown={(e) => {
              const direction = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
              if (direction) {
                e.preventDefault();
                e.currentTarget.parentElement
                  ?.querySelectorAll("button")
                  [(i + direction + count) % count]?.focus();
              }
            }}
          >
            <span style={{ height: ratio(h.weather) }} />
            <i style={{ bottom: ratio(h.calendar) }} />
            {i % 4 === 0 && <small>{hourLabel(h.start)}</small>}
          </button>
        ))}
      </div>
      <div className="lc-selected">
        <div className="lc-line">
          <span>
            <b>{short(current.weather)}</b> · Hour starting {stamp(current.start)}
          </span>
          <button className="lc-link" onClick={() => setFocus(peak)}>
            Peak · {hourLabel(f.hours[peak].start)}
          </button>
        </div>
        <div className="lc-metrics">
          <div>
            <span>
              <Thermometer />
              Temp
            </span>
            <b>{temp(current.temp_c, imperial)}</b>
          </div>
          <div>
            <span>
              <Wind />
              Gust
            </span>
            <b>{gust(current.gust_ms)}</b>
          </div>
          <div>
            <span>
              <Gauge />
              VPD
            </span>
            <b>{current.vpd_kpa.toFixed(1)} kPa</b>
          </div>
          <div>
            <span>
              <CloudLightning />
              Thunder
            </span>
            <b>{current.thunder_pct}%</b>
          </div>
          <div>
            <span>
              <Droplets />
              Rain
            </span>
            <b>{current.precip_pct}%</b>
          </div>
        </div>
        <p>
          3 h weather from {hourLabel(current.interval_start)} · rain chance over 6 h ·{" "}
          {current.guidance_day === 2 ? "second-day" : "first-day"} guidance
        </p>
      </div>
      <p className="lc-caption">
        Local accuracy is unverified. A fire can start hours or days before discovery. Hourly estimates split
        a three-hour forecast using historical reporting patterns.{" "}
        {f.second_day_hours > 0 &&
          `This period uses ${f.second_day_hours} h of second-day guidance beyond the fixed daily test.`}
      </p>
      <details>
        <summary>Weather source and neighboring squares</summary>
        <p>
          NOAA National Blend · {station.name} ({station.code}) ·{" "}
          {distance(station.distance_from_center_km, imperial)} from center.{" "}
          {data.source && (
            <>
              Cycle {stamp(data.source.cycle)}. Posted {stamp(data.source.published)}. Received{" "}
              {stamp(data.source.received)}.
            </>
          )}{" "}
          Model {data.version}.
        </p>
        <p>
          VPD measures the drying power of the air. Thunder is a weather forecast. It cannot identify a
          lightning strike or the cause of a fire.
        </p>
        <div className="lc-neighbors" aria-label="Neighboring 20 km squares">
          {byTile.map((t) => (
            <span
              key={t.tile}
              style={{ gridRow: 2 - t.north, gridColumn: t.east + 2 }}
              className={t.tile === context.tile ? "here" : ""}
            >
              {t.tile === context.tile
                ? "Selected"
                : (t.north === 1 ? "N" : t.north === -1 ? "S" : "") +
                  (t.east === 1 ? "E" : t.east === -1 ? "W" : "")}{" "}
              · {t.weather === null ? "—" : short(t.weather)}
            </span>
          ))}
        </div>
      </details>
    </section>
  );
}

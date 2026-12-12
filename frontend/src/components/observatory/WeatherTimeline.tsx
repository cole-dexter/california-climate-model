import { useState } from "react";
import { ChevronLeft, ChevronRight, Pause, Play } from "lucide-react";
import { clock, Hour, rain, round, speed, temp } from "@/lib/observatory";

const metrics = {
  temperature_c: { name: "Temperature", color: "#ffae62", format: temp },
  wind_speed_ms: { name: "Wind speed", color: "#65c8ff", format: speed },
  fwi: { name: "Canadian FWI", color: "#ff8065", format: (n: number) => round(n) },
  vpd_kpa: { name: "Vapor deficit", color: "#d1a2ff", format: (n: number) => round(n, 2) + " kPa" },
  flame_length_m: {
    name: "Flame length",
    color: "#ff9157",
    format: (n: number, us: boolean) => round(us ? n * 3.28084 : n) + (us ? " ft" : " m"),
  },
  humidity_pct: { name: "Humidity", color: "#59dbc8", format: (n: number) => round(n) + "%" },
  precipitation_mm_hr: {
    name: "Precipitation",
    color: "#89aaff",
    format: (n: number, u: boolean) => rain(n, u) + "/h",
  },
};

export function WeatherTimeline({
  rows,
  index,
  playing,
  setPlaying,
  onSeek,
  replay,
  fireReplay,
  imperial,
}: {
  rows: Hour[];
  index: number;
  playing: boolean;
  setPlaying: (v: boolean) => void;
  onSeek: (n: number) => void;
  replay: boolean;
  fireReplay: boolean;
  imperial: boolean;
}) {
  const [selected, setSelected] = useState<keyof typeof metrics>(
    fireReplay ? "fwi" : replay ? "precipitation_mm_hr" : "temperature_c",
  );
  const { color, format } = metrics[selected];
  const values = rows.map((r) => r[selected]!);
  const max = Math.max(...values),
    min = Math.min(...values);
  const last = rows.length - 1;
  const x = (i: number) => (i * 1000) / Math.max(last, 1);
  const y = (v: number) => (max === min ? 34 : 54 - ((v - min) / (max - min)) * 42);
  const position = (i: number) => x(i) / 10 + "%";
  const path = values.map((v, i) => (i ? "L" : "M") + x(i) + " " + y(v)).join(" ");
  const cursor = rows[index];
  const move = (i: number) => {
    setPlaying(false);
    onSeek(i);
  };
  if (!cursor) return null;
  return (
    <section className="clock-panel" aria-label="Weather timeline">
      <div className="clock-head">
        <div className="clock-buttons">
          <button aria-label="Previous hour" disabled={!index} onClick={() => move(index - 1)}>
            <ChevronLeft />
          </button>
          <button
            className="play"
            aria-label={playing ? "Pause" : "Play"}
            disabled={last === 0}
            onClick={() => setPlaying(!playing)}
          >
            {playing ? <Pause fill="currentColor" /> : <Play fill="currentColor" />}
          </button>
          <button aria-label="Next hour" disabled={index === last} onClick={() => move(index + 1)}>
            <ChevronRight />
          </button>
        </div>
        <div className="clock-title">
          <b>{replay ? "Event replay" : "24-hour outlook"}</b>
          <span>{clock(cursor.timestamp, true)} PT</span>
        </div>
        <div className="clock-metric">
          <strong style={{ color }}>{format(values[index], imperial)}</strong>
          <select
            aria-label="Chart metric"
            value={selected}
            onChange={(e) => setSelected(e.target.value as keyof typeof metrics)}
          >
            {Object.entries(metrics)
              .filter(
                ([id]) =>
                  id !== "flame_length_m" || (fireReplay && rows.every((row) => row.flame_length_m != null)),
              )
              .map(([id, m]) => (
                <option key={id} value={id}>
                  {m.name}
                </option>
              ))}
          </select>
        </div>
      </div>
      <div className="plot" style={{ color }}>
        <svg aria-hidden="true" viewBox="0 0 1000 66" preserveAspectRatio="none">
          <defs>
            <linearGradient id="trace" x2="0" y2="1">
              <stop stopColor={color} stopOpacity=".28" />
              <stop offset="1" stopColor={color} stopOpacity=".015" />
            </linearGradient>
          </defs>
          {[12, 33, 54].map((n) => (
            <path key={n} d={"M0 " + n + "h1000"} stroke="#263a48" strokeDasharray="5 5" />
          ))}
          <path d={path + " L1000 66 L0 66 Z"} fill="url(#trace)" />
          <path
            d={path}
            fill="none"
            stroke={color}
            strokeWidth="2"
            vectorEffect="non-scaling-stroke"
            strokeLinejoin="round"
          />
        </svg>
        <div className="cursor" style={{ left: position(index) }}>
          <i style={{ top: (y(values[index]) / 66) * 100 + "%" }} />
        </div>
        {rows.map(
          (r, i) =>
            (i === 0 || i === last || (i % Math.ceil(last / 6) === 0 && last - i >= last / 10)) && (
              <span
                key={i}
                className="tick"
                style={{
                  left: position(i),
                  transform: "translateX(" + (i === 0 ? 0 : i === last ? -100 : -50) + "%)",
                }}
              >
                {replay ? "+" + r.hour + "h" : clock(r.timestamp).replace(":00", "")}
              </span>
            ),
        )}
        <input
          type="range"
          aria-label={replay ? "Replay hour" : "Forecast hour"}
          min={0}
          max={last}
          value={index}
          aria-valuetext={clock(cursor.timestamp, true) + " PT, " + format(values[index], imperial)}
          onChange={(e) => move(Number(e.target.value))}
        />
      </div>
    </section>
  );
}

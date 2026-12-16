import { FrontStudy, useStudy } from "./FrontStudy";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Crosshair, Mountain, RotateCcw, Scan, Wind } from "lucide-react";
import {
  cardinal,
  clamp,
  clock,
  elevation,
  rain,
  round,
  speed,
  temp,
  useFeed,
  type Hour,
  type Timeline,
} from "@/lib/observatory";
import { WeatherTimeline } from "./WeatherTimeline";
import {
  coverage,
  contourInterval,
  fuelColors,
  limits,
  paintWind,
  prepare,
  radians,
  ramp,
  renderMesh,
  type Camera,
  type Layer,
  type Mesh,
  type Terrain,
} from "./terrainProjection";
import "./terrain.css";

interface Props {
  lat: number;
  lon: number;
  timeline: Timeline | null;
  index: number;
  seek: (i: number) => void;
  us: boolean;
}
const initial = { yaw: -27, pitch: 31, vertical: 3 };
const layers: Layer[] = ["Elevation", "Fuels", "Coverage"];
const fuelName = (name: string) => name.replaceAll("_", " ");
const heightLabel = (h: number | null, us: boolean) => (h === null ? "No elevation" : elevation(h, us));

function Legend({ tile, layer, us }: { tile: Terrain; layer: Layer; us: boolean }) {
  if (layer === "Elevation") {
    const [low, high] = limits(tile);
    return (
      <div className="tr-key" aria-label="Elevation range">
        {elevation(low, us)}
        <i className="tr-ramp" style={{ background: "linear-gradient(90deg," + ramp.join(",") + ")" }} />
        {elevation(high, us)}
        {high !== low && <span>Contours · {elevation(contourInterval(low, high), us)}</span>}
      </div>
    );
  }
  const colors =
    layer === "Coverage"
      ? coverage
      : [
          ...tile.fuel_classes.map((key) => [fuelName(key), fuelColors[key]]),
          ...(tile.fuel.includes(null) ? [["No fuel data", coverage[0][1]]] : []),
        ];
  return (
    <div className="tr-key">
      {colors.map(([name, color]) => (
        <span key={name}>
          <i style={{ background: color }} />
          {name}
        </span>
      ))}
    </div>
  );
}

function Surface({ tile, weather, us, burn, members }: { burn?:number[]; members?:number; tile: Terrain; weather?: Hour; us: boolean }) {
  const ground = useRef<HTMLCanvasElement>(null);
  const air = useRef<HTMLCanvasElement>(null);
  const [size, resize] = useState(0);
  const [camera, setCamera] = useState<Camera>(initial);
  const [mesh, setMesh] = useState<Mesh>();
  const [traces, setTraces] = useState(true);
  const [selection, choose] = useState<Layer>("Elevation");
  const layer = selection === "Elevation" && !tile.elevation_coverage_pct ? "Coverage" : selection;
  const drag = useRef<{ x: number; y: number; camera: Camera; moved: boolean }>();
  const [sample, inspect] = useState<number>();
  const n = tile.dimension;
  const center = (n * n - 1) / 2;
  const probe = sample ?? center;
  const fuel = tile.fuel[probe];
  const pin = mesh?.probes[probe];
  const east = ((probe % n) - (n - 1) / 2) * tile.cell_size_m;
  const northing = ((n - 1) / 2 - Math.floor(probe / n)) * tile.cell_size_m;
  const wind = weather?.wind_speed_ms;
  const direction = weather?.wind_direction_deg;
  const canTrace = !!(wind && wind > 0 && Number.isFinite(direction) && tile.elevation_coverage_pct);
  const north = Math.atan2(
    -Math.sin(radians(camera.yaw)),
    Math.cos(radians(camera.yaw)) * Math.sin(radians(camera.pitch)),
  );
  const reset = () => {
    setCamera(initial);
    inspect(undefined);
  };
  useLayoutEffect(() => {
    const observer = new ResizeObserver(() => resize((v) => v + 1));
    observer.observe(ground.current!);
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => {
    setMesh(renderMesh(ground.current!, tile, camera, layer, burn, members));
  }, [tile, camera, layer, size, burn, members]);
  useEffect(() => {
    const ctx = prepare(air.current!);
    if (!canTrace || !traces || !mesh || wind == null || direction == null) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frame = 0,
      last = -Infinity;
    const draw = (time: number) => {
      if (time - last >= 32) {
        paintWind(ctx, mesh, tile, camera, direction, wind, time / 1000);
        last = time;
      }
      if (!reduced) frame = requestAnimationFrame(draw);
    };
    draw(performance.now());
    return () => cancelAnimationFrame(frame);
  }, [canTrace, traces, mesh, wind, direction, tile, camera]);

  return (
    <section className="tr-surface tr-panel" aria-label="Terrain viewer">
      <div className="tr-controls">
        <div role="group" aria-label="Terrain layer">
          {layers.map((name) => (
            <button
              key={name}
              disabled={name === "Elevation" && !tile.elevation_coverage_pct}
              aria-pressed={layer === name}
              onClick={() => {
                choose(name);
                inspect(undefined);
              }}
            >
              {name}
            </button>
          ))}
        </div>
        <button disabled={!canTrace} aria-pressed={canTrace && traces} onClick={() => setTraces(!traces)}>
          <Wind size={16} /> Wind traces
        </button>
      </div>
      <div className="tr-stage">
        <canvas
          ref={ground}
          tabIndex={0}
          role="img"
          aria-label={layer + " surface. Drag or use arrow keys to rotate and tilt. Tap cells to inspect."}
          onPointerDown={(e) => {
            if (!e.isPrimary) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = { x: e.clientX, y: e.clientY, camera, moved: false };
          }}
          onPointerMove={(e) => {
            const start = drag.current;
            if (!start || !e.isPrimary) return;
            const dx = e.clientX - start.x,
              dy = e.clientY - start.y;
            if (!start.moved && Math.hypot(dx, dy) < 4) return;
            start.moved = true;
            setCamera({
              ...start.camera,
              yaw: start.camera.yaw + dx * 0.5,
              pitch: clamp(start.camera.pitch - dy * 0.4, 12, 90),
            });
          }}
          onPointerCancel={() => {
            drag.current = undefined;
          }}
          onPointerUp={(e) => {
            if (!e.isPrimary) return;
            const pick = drag.current && !drag.current.moved;
            drag.current = undefined;
            if (!pick || !mesh) return;
            const rect = e.currentTarget.getBoundingClientRect();
            let distance = Math.max(10, mesh.scale),
              cell;
            for (const i of mesh.cells) {
              const p = mesh.probes[i];
              if (!p) continue;
              const d = Math.hypot(e.clientX - rect.left - p[0], e.clientY - rect.top - p[1]);
              if (d <= distance) {
                cell = i;
                distance = d;
              }
            }
            inspect(cell);
          }}
          onKeyDown={(e) => {
            if (e.key === "Home") reset();
            else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              setCamera({ ...camera, yaw: camera.yaw + (e.key === "ArrowLeft" ? -10 : 10) });
            } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
              setCamera({ ...camera, pitch: clamp(camera.pitch + (e.key === "ArrowUp" ? 5 : -5), 12, 90) });
            } else return;
            e.preventDefault();
          }}
        />
        <canvas ref={air} aria-hidden="true" />
        <div className="tr-north" aria-hidden="true">
          <svg viewBox="0 0 50 50" style={{ transform: "rotate(" + north + "rad)" }}>
            <path d="M25 5 L31 25 L25 23 L19 25Z" fill="#53f1d4" />
            <path d="M25 45 L31 27 L25 25 L19 27Z" fill="#91aab7" />
          </svg>
          <span
            style={{ transform: "translate(" + Math.sin(north) * 30 + "px," + -Math.cos(north) * 30 + "px)" }}
          >
            N
          </span>
        </div>
        {pin && (
          <div aria-hidden="true" className="tr-pin" style={{ left: pin[0], top: pin[1] }}>
            <span>{heightLabel(tile.elevation_m[probe], us)}</span>
          </div>
        )}
        <div className="tr-tools">
          <button
            title="Look straight down"
            aria-label="Overhead view"
            aria-pressed={camera.pitch === 90}
            onClick={() => setCamera({ ...camera, pitch: 90, yaw: 0 })}
          >
            <Scan size={17} />
          </button>
          <button title="Reset camera" aria-label="Reset camera" onClick={reset}>
            <RotateCcw size={16} />
          </button>
        </div>
        <div className="tr-hint">Drag to orbit · Tap a cell to inspect</div>
      </div>
      <div className="tr-footer">
        <div className="tr-readout">
          <button title="Inspect the center cell" onClick={() => inspect(undefined)}>
            <Crosshair size={15} />
            {probe === center ? "Center" : "Recenter"}
          </button>
          <span>
            {heightLabel(tile.elevation_m[probe], us)} ·{" "}
            {fuel === null ? "No fuel data" : fuelName(tile.fuel_classes[fuel])}
          </span>
          {burn && layer!=="Coverage" && <span>Burned in {burn[probe]} of {members} runs</span>}
          {probe !== center && (
            <span className="tr-offset">
              {[
                east && elevation(Math.abs(east), us) + (east > 0 ? " E" : " W"),
                northing && elevation(Math.abs(northing), us) + (northing > 0 ? " N" : " S"),
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          )}
        </div>
        <Legend tile={tile} layer={layer} us={us} />
        <label className="tr-height">
          Vertical scale
          <input
            type="range"
            min={1}
            max={5}
            step={0.5}
            value={camera.vertical}
            disabled={!tile.elevation_coverage_pct || camera.pitch === 90}
            onChange={(e) => setCamera({ ...camera, vertical: +e.target.value })}
          />
          <b>{camera.vertical}×</b>
        </label>
      </div>
    </section>
  );
}

function Conditions({ timeline, index, us }: Pick<Props, "timeline" | "index" | "us">) {
  const h = timeline?.timeline[index];
  if (!h)
    return (
      <section className="tr-panel tr-info" role="status">
        <h3>Point weather unavailable</h3>
        <p>Wind and playback need an hourly weather series. Check the source on the map.</p>
      </section>
    );
  const live = timeline?.status === "live";
  const source = live
    ? index
      ? "Forecast"
      : "Current"
    : timeline?.status === "historical"
      ? "Replay"
      : "Simulation";
  return (
    <section className="tr-panel tr-info">
      <div className="tr-row">
        <h3>Point weather</h3>
        <span className="tr-tag">{source}</span>
      </div>
      <p>
        {clock(h.timestamp, true)} PT · {timeline?.name || timeline?.source}
      </p>
      <div className="tr-weather">
        <div>
          Temperature<strong>{temp(h.temperature_c, us)}</strong>
        </div>
        <div>
          Humidity<strong>{round(h.humidity_pct)}%</strong>
        </div>
        <div>
          Wind {h.wind_speed_ms > 0 && "from " + cardinal(h.wind_direction_deg)}
          <strong>{speed(h.wind_speed_ms, us)}</strong>
        </div>
        <div>
          Precipitation<strong>{rain(h.precipitation_mm_hr, us)}/h</strong>
        </div>
      </div>
      <p>Traces repeat the center wind across the tile. Motion is illustrative. Local wind can vary.</p>
    </section>
  );
}

function Availability({ tile, us, retry }: { tile: Terrain; us: boolean; retry: () => void }) {
  const rows = [
    { name: "Elevation", source: tile.elevation_source, percent: tile.elevation_coverage_pct },
    { name: "Fuel classes", source: tile.fuel_source, percent: tile.fuel_coverage_pct },
  ];
  return (
    <section className="tr-panel tr-info">
      <h3>Data coverage</h3>
      {rows.map(({ name, source, percent }) => (
        <div key={name} className="tr-source">
          <div className="tr-row">
            {name}
            <b>{round(percent, 3)}%</b>
          </div>
          <div className="tr-track">
            <i style={{ width: percent + "%" }} />
          </div>
          <p>{source || "Unavailable"}</p>
        </div>
      ))}
      <p>
        {tile.dimension} × {tile.dimension} cells · {elevation(tile.cell_size_m, us)} spacing. Coverage
        measures available cells. Forecast confidence is unknown.
      </p>
      {tile.status === "partial" && (
        <>
          <p>
            Missing heights leave gaps. Flat base tiles show where only fuel data or neither source is
            available.
          </p>
          <button className="tr-link" onClick={retry}>
            Retry missing data
          </button>
        </>
      )}
    </section>
  );
}

export default function TerrainScene({ lat, lon, timeline, index, seek, us }: Props) {
  const [playing, play] = useState(false);
  const replay = timeline?.status === "historical";
  const year = replay ? 2016 : 2025;
  const query = useFeed<Terrain>("terrain/" + lat + "/" + lon + "?year=" + year);
  const tile = query.data;
  const rows = timeline?.timeline;
  const weather = rows?.[index];
  const study = useStudy(lat,lon,year,rows);
  useEffect(() => {
    if (!playing || !rows?.length) return;
    const handle = setTimeout(() => seek((index + 1) % rows.length), 1200);
    return () => clearTimeout(handle);
  }, [playing, rows, index, seek]);
  useEffect(() => play(false), [lat, lon, timeline?.status]);
  const span = tile && tile.dimension * tile.cell_size_m;
  return (
    <div className="tr-view">
      <header>
        <h2>Terrain &amp; atmosphere</h2>
        <span>
          {lat.toFixed(4)}° N · {Math.abs(lon).toFixed(4)}° W
          {!!span && " · " + round(span / (us ? 1609.344 : 1000)) + (us ? " mi" : " km") + " across"}
        </span>
      </header>
      <div className="tr-layout">
        <div className="tr-main">
          {query.isPending ? (
            <div className="tr-empty tr-panel" role="status">
              <Mountain />
              Loading mapped terrain…
            </div>
          ) : !tile || query.isError || tile.status === "unavailable" ? (
            <div role="status" className="tr-empty tr-panel">
              <Mountain size={33} />
              <h3>Mapped terrain unavailable</h3>
              <p>
                No elevation or fuel grid loaded for this point. Check the connection or select another
                location on the map.
              </p>
              <button className="control" disabled={query.isFetching} onClick={() => query.refetch()}>
                {query.isFetching ? "Retrying…" : "Retry terrain"}
              </button>
            </div>
          ) : (
            <Surface key={lat + "," + lon + "," + year} tile={tile} us={us} weather={weather} burn={study.trial?.counts[index-1]} members={study.trial?.members} />
          )}
          {rows && weather && (
            <WeatherTimeline
              rows={rows}
              index={index}
              playing={playing}
              setPlaying={play}
              onSeek={seek}
              replay={replay}
              fireReplay={replay && weather.flame_length_m != null}
              imperial={us}
            />
          )}
        </div>
        <aside>
          <Conditions timeline={timeline} index={index} us={us} />
          {tile && rows && rows.length>1 && !query.isError ? <FrontStudy study={study} index={index} us={us}/> : null}
          {tile && !query.isError && <Availability tile={tile} us={us} retry={() => query.refetch()} />}
        </aside>
      </div>
    </div>
  );
}

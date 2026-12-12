import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import {
  ChevronDown,
  ChevronsLeftRight,
  Crosshair,
  Layers,
  Map,
  Maximize,
  Minus,
  Plus,
  Settings2,
  Wind,
  X,
} from "lucide-react";
import type { CalFireIncident, MonitoredAddress, SpotFire, Station } from "@/lib/api";
import { clock, type Snapshot } from "@/lib/observatory";
import { bounds, field, groups, isGrid, isHazard, liveOnly, metrics, type Metric } from "./map/fields";
import { type FireLayer, fireFeatures, fit, levelFor, spotFeatures, style } from "./map/style";
import { attachField, useExternalLayers, useField } from "./map/useWeatherLayers";
import { useMarkers, usePin } from "./map/markers";
import { WindField } from "./map/Wind";
import { HazardInfo, Legend } from "./map/Legend";
import "./map/map.css";

export type BasemapId = "dark" | "satellite" | "terrain";
export type HeatmapMetric = Metric;
interface ObservatoryMapProps {
  lat: number;
  lon: number;
  zoom?: number;
  focusKey?: number;
  autoFit?: boolean;
  mode?: "simulation" | "live" | "replay";
  imperial?: boolean;
  stations: Station[];
  snapshot?: Snapshot;
  heatmapMetric: Metric;
  onHeatmapChange?: (metric: Metric) => void;
  comparison?: Snapshot;
  compareLabels?: [string, string];
  windSpeedMs: number | null;
  windDirDeg: number | null;
  fireGeoJsonLayers: FireLayer[];
  spotFires?: SpotFire[];
  calfireIncidents?: CalFireIncident[];
  monitoredAddresses?: MonitoredAddress[];
  observed?: { geojson: GeoJSON.FeatureCollection; date: string | null; source: string } | null;
  onMapClick: (lat: number, lon: number) => void;
}
const empty: never[] = [];
const bases: BasemapId[] = ["dark", "satellite", "terrain"];
const duration = () => (window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 570);
const overview = (m: maplibregl.Map, ms: number) => {
  const small = m.getContainer().clientWidth < 510;
  m.fitBounds(bounds, {
    duration: ms,
    padding: { top: small ? 57 : 48, bottom: small ? 90 : 40, left: small ? 62 : 32, right: small ? 38 : 32 },
  });
};

export function ObservatoryMap({
  lat,
  lon,
  zoom,
  focusKey,
  autoFit,
  mode = "simulation",
  imperial = false,
  stations,
  snapshot,
  heatmapMetric,
  onHeatmapChange,
  comparison,
  compareLabels,
  windSpeedMs,
  windDirDeg,
  fireGeoJsonLayers,
  spotFires = empty,
  calfireIncidents = empty,
  monitoredAddresses = empty,
  observed,
  onMapClick,
}: ObservatoryMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const fitted = useRef(false);
  const previousMode = useRef(mode);
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [webglError, setWebglError] = useState(false);
  const [base, setBase] = useState<BasemapId>("dark");
  const [open, setOpen] = useState(false);
  const [opacity, setOpacity] = useState(60);
  const [satellite, setSatellite] = useState(88);
  const [split, setSplit] = useState(50);
  const [wind, setWind] = useState(true);
  const [still, setStill] = useState(duration() === 0);
  const [pitch, setPitch] = useState(false);
  const [showStations, setShowStations] = useState(true);
  const [showSpread, setShowSpread] = useState(true);
  const [failed, setFailed] = useState<Record<string, boolean>>({});
  const callback = useRef(onMapClick);
  callback.current = onMapClick;
  const select = useCallback((lat: number, lon: number) => callback.current(lat, lon), []);

  const compare = mode === "simulation" && !!compareLabels;
  const metric: Metric =
    mode === "replay" || (mode !== "live" && liveOnly.includes(heatmapMetric)) ? "off" : heatmapMetric;
  const swipe = compare && isGrid(metric);
  const left = useMemo(
    () => (mode === "replay" ? null : field(snapshot, metric, mode === "live")),
    [snapshot, metric, mode],
  );
  const right = useMemo(() => (swipe ? field(comparison, metric, false) : null), [swipe, comparison, metric]);
  const recorded = observed?.geojson;
  const layers = showSpread ? fireGeoJsonLayers : empty;
  const fire = useMemo(() => fireFeatures(layers, recorded), [layers, recorded]);
  const levels = Array.from(new Set(layers.filter((l) => l.data?.geometry).map((l) => levelFor(l.id))));
  if (recorded?.features.length) levels.push("recorded");

  useEffect(() => {
    let m: maplibregl.Map;
    try {
      // Keep a single style. Remote tiles never gate vector overlays or scenario updates.
      m = new maplibregl.Map({
        container: container.current!,
        style: style(),
        center: [-119.4, 37],
        zoom: 5,
        minZoom: 3,
        maxZoom: 17,
        attributionControl: { compact: true },
        renderWorldCopies: false,
      });
    } catch {
      setWebglError(true);
      return;
    }
    overview(m, 0);
    m.on("style.load", () => {
      attachField(m);
      setMap(m);
    });
    m.on("click", ({ lngLat }) => {
      setOpen(false);
      select(+lngLat.lat.toFixed(4), +lngLat.lng.toFixed(4));
    });
    const tileStatus = (id: string, fail: boolean) => {
      if (["dark", "satellite", "terrain", "radar", "labels"].includes(id)) {
        setFailed((prev) => (!!prev[id] === fail ? prev : { ...prev, [id]: fail }));
      }
    };
    m.on("error", (e) => {
      const id = (e as { sourceId?: string }).sourceId;
      if (id) tileStatus(id, true);
      else console.warn("Map renderer", e.error);
    });
    m.on("sourcedata", (e) => {
      if (e.tile?.state === "loaded") tileStatus(e.sourceId, false);
    });
    m.on("pitchend", () => setPitch(m.getPitch() > 10));
    const prefers = window.matchMedia("(prefers-reduced-motion: reduce)");
    const mediaChange = () => setStill(prefers.matches);
    prefers.addEventListener("change", mediaChange);
    const observer = new ResizeObserver(() => m.resize());
    observer.observe(container.current!);
    return () => {
      observer.disconnect();
      prefers.removeEventListener("change", mediaChange);
      m.remove();
    };
  }, [select]);

  useField(map, left, right, split, swipe);
  const issue = useExternalLayers(map, metric);
  useMarkers(
    map,
    showStations ? stations : empty,
    calfireIncidents,
    monitoredAddresses,
    failed.labels || failed[base],
    imperial,
    select,
  );
  usePin(map, lon, lat, wind && !left?.hasWind, windDirDeg, windSpeedMs, imperial);

  useEffect(() => {
    if (!map) return;
    for (const key of ["satellite", "terrain"])
      map.setLayoutProperty(key, "visibility", base === key ? "visible" : "none");
    map.setLayoutProperty("labels", "visibility", base === "terrain" ? "none" : "visible");
    map.setPaintProperty("satellite", "raster-opacity", satellite / 100);
  }, [map, base, satellite]);
  useEffect(() => {
    if (!map) return;
    map.setPaintProperty("drought", "fill-opacity", opacity / 100);
    // Preserve local road and fire detail while retaining the statewide color range.
    map.setPaintProperty("weather", "raster-opacity", [
      "interpolate",
      ["linear"],
      ["zoom"],
      6,
      opacity / 100,
      10,
      opacity / 285,
    ]);
    map.setPaintProperty("radar", "raster-opacity", opacity / 100);
  }, [map, opacity]);
  useEffect(() => {
    map?.getSource<maplibregl.GeoJSONSource>("fire")?.setData(fire);
  }, [map, fire]);
  useEffect(() => {
    map?.getSource<maplibregl.GeoJSONSource>("spots")?.setData(spotFeatures(showSpread ? spotFires : empty));
  }, [map, spotFires, showSpread]);
  useEffect(() => {
    if (!map) return;
    fitted.current = false;
    if (mode !== previousMode.current && !zoom) {
      overview(map, duration());
    } else if (zoom || !map.getBounds().contains([lon, lat])) {
      map.easeTo({ center: [lon, lat], zoom: zoom ?? map.getZoom(), duration: duration() });
    }
    previousMode.current = mode;
  }, [lat, lon, zoom, map, focusKey, mode]);
  // Frame the selected ignition once. Scrubbing and layer changes preserve the user's camera.
  useEffect(() => {
    if (!map || !autoFit || fitted.current || !fire.features.length) return;
    fit(map, fire, [lon, lat], duration());
    fitted.current = true;
  }, [map, autoFit, fire, lon, lat, focusKey, mode]);

  const activeGrid = !left?.image && right?.image ? comparison : snapshot;
  const pointWind = !left?.hasWind && windDirDeg != null && windSpeedMs != null;
  const observedTitle = [observed?.source, observed?.date && "Contained " + observed.date]
    .filter(Boolean)
    .join(" · ");
  if (webglError)
    return (
      <div className="wx-error" role="alert">
        <Map />
        Map requires WebGL 2. Enable hardware acceleration or use another browser. The point analysis remains
        available.
      </div>
    );
  return (
    <section
      className="wx-map"
      aria-label="California weather and fire map"
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
    >
      <div ref={container} className="wx-world" />
      {map && wind && left?.hasWind && (
        <WindField map={map} left={left} right={right} split={swipe ? split : 100} still={still} />
      )}
      <div className="wx-top">
        <div className="wx-glass wx-tools">
          {mode !== "replay" && (
            <label>
              <Layers size={15} />
              <select
                aria-label="Map layer"
                value={metric}
                onChange={(e) => onHeatmapChange?.(e.target.value as Metric)}
              >
                {Object.entries(groups(mode === "live")).map(([group, keys]) => (
                  <optgroup key={group} label={group}>
                    {keys.map((k) => (
                      <option value={k} key={k}>
                        {metrics[k]}
                      </option>
                    ))}
                  </optgroup>
                ))}
                <option value="off">{metrics.off}</option>
              </select>
              <ChevronDown size={14} />
            </label>
          )}
          <button
            title="Map settings"
            aria-label="Map settings"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            <Settings2 size={16} />
            {mode === "replay" && "Layers"}
          </button>
        </div>
        <div className="wx-glass wx-view">
          <button
            aria-label="Show California"
            title="Show California"
            onClick={() => map && overview(map, duration())}
          >
            <Maximize size={15} />
            <span>Statewide</span>
          </button>
          <button
            aria-label="Center selected location"
            title="Center selected location"
            onClick={() => map?.easeTo({ center: [lon, lat], zoom: 11, duration: duration() })}
          >
            <Crosshair size={15} />
            <span>Local</span>
          </button>
          {fire.features.length > 0 && (
            <button
              onClick={() => map && fit(map, fire, [lon, lat], duration())}
              title="Fit fire perimeter"
              aria-label="Fit fire perimeter"
            >
              Fit fire
            </button>
          )}
        </div>
      </div>
      <div className="wx-side wx-glass">
        <button
          aria-label="Zoom in"
          title="Zoom in"
          onClick={() => map?.zoomIn({ duration: duration() / 2 })}
        >
          <Plus size={17} />
        </button>
        <button
          aria-label="Zoom out"
          title="Zoom out"
          onClick={() => map?.zoomOut({ duration: duration() / 2 })}
        >
          <Minus size={17} />
        </button>
        <button
          aria-label="Tilt map"
          title="Tilt map"
          aria-pressed={pitch}
          onClick={() =>
            map?.easeTo({ pitch: pitch ? 0 : 46, bearing: pitch ? 0 : -16, duration: duration() })
          }
        >
          3D
        </button>
        <button
          aria-label="Show wind"
          title={pointWind ? "Point wind direction" : "Wind field"}
          aria-pressed={wind}
          onClick={() => setWind(!wind)}
        >
          <Wind size={17} />
        </button>
      </div>
      {open && (
        <aside className="wx-panel wx-glass" aria-label="Map settings">
          <div>
            <b>Map settings</b>
            <button title="Close" aria-label="Close map settings" onClick={() => setOpen(false)}>
              <X size={16} />
            </button>
          </div>
          {isHazard(metric) && (
            <HazardInfo
              metric={metric}
              imperial={imperial}
              snapshot={snapshot}
              comparison={comparison}
              labels={compareLabels}
            />
          )}
          <div className="wx-bases">
            {bases.map((b) => (
              <button key={b} aria-pressed={base === b} onClick={() => setBase(b)}>
                {b}
              </button>
            ))}
          </div>
          {base === "satellite" && (
            <label>
              Satellite opacity · {satellite}%
              <input type="range" value={satellite} onChange={(e) => setSatellite(+e.target.value)} />
            </label>
          )}
          {metric !== "off" && (
            <label>
              Overlay opacity · {opacity}%
              <input type="range" value={opacity} onChange={(e) => setOpacity(+e.target.value)} />
            </label>
          )}
          <label>
            <input
              type="checkbox"
              checked={showStations}
              onChange={(e) => setShowStations(e.target.checked)}
            />{" "}
            Weather stations
          </label>
          <label>
            <input type="checkbox" checked={wind} onChange={(e) => setWind(e.target.checked)} />{" "}
            {pointWind ? "Point wind direction" : "Wind field"}
          </label>
          {!!fireGeoJsonLayers.length && (
            <label>
              <input type="checkbox" checked={showSpread} onChange={(e) => setShowSpread(e.target.checked)} />{" "}
              Modeled spread
            </label>
          )}
          {observed && <small>Final perimeter · {observedTitle}</small>}
          {metric === "drought" && (
            <small>
              U.S. Drought Monitor via Esri · D0 abnormally dry, D1 moderate, D2 severe, D3 extreme, D4
              exceptional
            </small>
          )}
          {metric === "radar" && (
            <small>
              Iowa Environmental Mesonet · NEXRAD reflectivity, checked every 5 minutes. Independent of the
              forecast timeline.
            </small>
          )}
          {isGrid(metric) && activeGrid?.timestamp && (
            <small>
              {activeGrid.source} · {clock(activeGrid.timestamp, true)} PT · Interpolated statewide grid
            </small>
          )}
          <small>Census county outlines · 2010</small>
        </aside>
      )}
      {swipe && (
        <>
          <div className="wx-labels">
            <span>
              {compareLabels[0]}
              {!left?.image ? " · no grid" : ""}
            </span>
            <span>
              {compareLabels[1]}
              {!right?.image ? " · no grid" : ""}
            </span>
          </div>
          <div className="wx-divider" style={{ left: split + "%" }}>
            <button
              type="button"
              role="slider"
              aria-label="Scenario divider"
              aria-valuemin={5}
              aria-valuemax={95}
              aria-valuenow={split}
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
              }}
              onPointerMove={(e) => {
                if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
                const box = container.current!.getBoundingClientRect();
                setSplit(Math.min(95, Math.max(5, Math.round((100 * (e.clientX - box.left)) / box.width))));
              }}
              onKeyDown={(e) => {
                const next: Record<string, number> = {
                  ArrowRight: split + 1,
                  ArrowUp: split + 1,
                  ArrowLeft: split - 1,
                  ArrowDown: split - 1,
                  Home: 5,
                  End: 95,
                };
                if (e.key in next) {
                  e.preventDefault();
                  setSplit(Math.min(95, Math.max(5, next[e.key])));
                }
              }}
            >
              <ChevronsLeftRight size={19} />
            </button>
          </div>
        </>
      )}
      <Legend
        metric={metric}
        imperial={imperial}
        unavailable={!left?.image && !right?.image}
        settingsOpen={open}
        toggleSettings={() => setOpen(!open)}
        radarFailed={failed.radar}
        drought={issue}
        source={activeGrid?.source}
        time={activeGrid?.timestamp}
        fire={levels}
        hours={layers.filter((l) => l.id.startsWith("2d-iso-")).map((l) => Number(l.id.slice(7)))}
        observation={observedTitle}
        noContours={!!layers.length && !layers.some((l) => l.data?.geometry)}
      />
      {(failed[base] || (pointWind && wind)) && (
        <div className="wx-status">{failed[base] ? "Base tiles unavailable" : "Point wind"}</div>
      )}
    </section>
  );
}

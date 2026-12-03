import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Compass, Layers, Wind } from "lucide-react";
import { CalFireIncident, MonitoredAddress, SnapshotPoint, SpotFire, Station } from "@/lib/api";

export type BasemapId = "dark" | "satellite" | "terrain";
export type HeatmapMetric = "temperature_c" | "vpd_kpa" | "humidity_pct" | "off";

interface ObservatoryMapProps {
  lat: number;
  lon: number;
  zoom?: number;
  stations: Station[];
  snapshotPoints: SnapshotPoint[];
  heatmapMetric: HeatmapMetric;
  windSpeedMs: number;
  windDirDeg: number;
  fireGeoJsonLayers: Array<{ id: string; data: any; fill: string; stroke: string; opacity: number }>;
  spotFires?: SpotFire[];
  calfireIncidents?: CalFireIncident[];
  monitoredAddresses?: MonitoredAddress[];
  onMapClick: (lat: number, lon: number) => void;
}

const CA_BOUNDS = { north: 42.1, south: 32.4, west: -124.6, east: -114.0 };

function rampColor(t: number): [number, number, number] {
  const c = Math.max(0, Math.min(1, t));
  const stops: Array<[number, number, number]> = [
    [37, 99, 235],
    [16, 185, 129],
    [234, 179, 8],
    [249, 115, 22],
    [220, 38, 38],
  ];
  const idx = c * (stops.length - 1);
  const lo = Math.floor(idx);
  const hi = Math.min(stops.length - 1, lo + 1);
  const f = idx - lo;
  return [
    Math.round(stops[lo][0] + f * (stops[hi][0] - stops[lo][0])),
    Math.round(stops[lo][1] + f * (stops[hi][1] - stops[lo][1])),
    Math.round(stops[lo][2] + f * (stops[hi][2] - stops[lo][2])),
  ];
}

function renderSmoothHeatmapDataUrl(
  points: SnapshotPoint[],
  metric: HeatmapMetric
): string | null {
  if (metric === "off" || points.length === 0) return null;

  const w = 140;
  const h = 150;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  const img = ctx.createImageData(w, h);
  const cfg = {
    temperature_c: { min: 6, max: 42, inv: false },
    vpd_kpa: { min: 0.3, max: 5.5, inv: false },
    humidity_pct: { min: 10, max: 90, inv: true },
  }[metric];

  // Inverse-distance weighted smooth interpolation within California footprint
  const radiusDegSq = 0.55 * 0.55;
  for (let py = 0; py < h; py++) {
    const lat = CA_BOUNDS.north - (py / (h - 1)) * (CA_BOUNDS.north - CA_BOUNDS.south);
    for (let px = 0; px < w; px++) {
      const lon = CA_BOUNDS.west + (px / (w - 1)) * (CA_BOUNDS.east - CA_BOUNDS.west);
      let wSum = 0;
      let vSum = 0;
      let minD2 = 999;

      for (let i = 0; i < points.length; i++) {
        const pt = points[i];
        const dLat = lat - pt.lat;
        const dLon = lon - pt.lon;
        const d2 = dLat * dLat + dLon * dLon;
        if (d2 < minD2) minD2 = d2;
        if (d2 < radiusDegSq) {
          const wt = 1.0 / (d2 + 0.015);
          wSum += wt;
          vSum += wt * pt[metric];
        }
      }

      const off = (py * w + px) * 4;
      if (wSum > 0 && minD2 < 0.22) {
        const val = vSum / wSum;
        let t = (val - cfg.min) / (cfg.max - cfg.min);
        if (cfg.inv) t = 1 - t;
        const [r, g, b] = rampColor(t);
        const edgeFade = Math.max(0, Math.min(1, (0.22 - minD2) / 0.12));
        img.data[off] = r;
        img.data[off + 1] = g;
        img.data[off + 2] = b;
        img.data[off + 3] = Math.round(135 * edgeFade);
      } else {
        img.data[off + 3] = 0;
      }
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL("image/png");
}

function basemapStyle(basemap: BasemapId): maplibregl.StyleSpecification {
  const tileUrl =
    basemap === "satellite"
      ? "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
      : basemap === "terrain"
      ? "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}"
      : "https://tile.openstreetmap.org/{z}/{x}/{y}.png";

  return {
    version: 8,
    sources: {
      base: {
        type: "raster",
        tiles: [tileUrl],
        tileSize: 256,
        attribution: basemap === "dark" ? "© OpenStreetMap contributors" : "Tiles © Esri",
      },
    },
    layers: [
      {
        id: "base-layer",
        type: "raster",
        source: "base",
        paint:
          basemap === "dark"
            ? {
                "raster-brightness-max": 0.42,
                "raster-saturation": -0.65,
                "raster-contrast": 0.28,
              }
            : { "raster-brightness-max": 0.88 },
      },
    ],
  };
}

export function ObservatoryMap({
  lat,
  lon,
  zoom,
  stations,
  snapshotPoints,
  heatmapMetric,
  windSpeedMs,
  windDirDeg,
  fireGeoJsonLayers,
  spotFires = [],
  calfireIncidents = [],
  monitoredAddresses = [],
  onMapClick,
}: ObservatoryMapProps) {
  const mapContainerRef = useRef<HTMLDivElement>(null);
  const windCanvasRef = useRef<HTMLCanvasElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const markerRef = useRef<maplibregl.Marker | null>(null);
  const stationMarkersRef = useRef<maplibregl.Marker[]>([]);
  const calfireMarkersRef = useRef<maplibregl.Marker[]>([]);
  const monitorMarkersRef = useRef<maplibregl.Marker[]>([]);

  const [basemap, setBasemap] = useState<BasemapId>("dark");
  const [pitch3D, setPitch3D] = useState(false);
  const [showWind, setShowWind] = useState(true);
  const [styleVersion, setStyleVersion] = useState(0);

  // Initialize MapLibre GL JS
  useEffect(() => {
    if (!mapContainerRef.current) return;
    const map = new maplibregl.Map({
      container: mapContainerRef.current,
      style: basemapStyle("dark"),
      center: [-119.5, 36.8],
      zoom: 5.4,
      pitch: 0,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "top-left");

    map.on("click", (e) => {
      onMapClick(Number(e.lngLat.lat.toFixed(4)), Number(e.lngLat.lng.toFixed(4)));
    });
    map.on("load", () => setStyleVersion((v) => v + 1));

    const el = document.createElement("div");
    el.className = "h-4 w-4 rounded-full border-2 border-amber-300 bg-orange-500 shadow-md";
    markerRef.current = new maplibregl.Marker({ element: el }).setLngLat([lon, lat]).addTo(map);

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Switch basemap cleanly
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.setStyle(basemapStyle(basemap));
    map.once("style.load", () => setStyleVersion((v) => v + 1));
  }, [basemap]);

  // Toggle 3D pitch tilt
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.easeTo({ pitch: pitch3D ? 52 : 0, bearing: pitch3D ? -18 : 0, duration: 600 });
  }, [pitch3D]);

  // Move ignition marker & optional flyTo when zoom prop changes
  useEffect(() => {
    markerRef.current?.setLngLat([lon, lat]);
    if (zoom && mapRef.current) {
      mapRef.current.flyTo({ center: [lon, lat], zoom, duration: 850 });
    }
  }, [lat, lon, zoom]);

  // Render NOAA station dots
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    stationMarkersRef.current.forEach((m) => m.remove());
    stationMarkersRef.current = stations.map((st) => {
      const el = document.createElement("div");
      el.className =
        "h-2.5 w-2.5 cursor-pointer rounded-full border border-sky-200 bg-sky-500/90 hover:scale-125 transition-transform";
      el.title = `${st.station_id} — ${st.name}`;
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        onMapClick(st.latitude, st.longitude);
      });
      return new maplibregl.Marker({ element: el }).setLngLat([st.longitude, st.latitude]).addTo(map);
    });
  }, [stations]);

  // Render smooth bilinear California canvas heatmap
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !map.isStyleLoaded()) return;

    if (map.getLayer("ca-heatmap-layer")) map.removeLayer("ca-heatmap-layer");
    if (map.getSource("ca-heatmap-src")) map.removeSource("ca-heatmap-src");

    const dataUrl = renderSmoothHeatmapDataUrl(snapshotPoints, heatmapMetric);
    if (!dataUrl) return;

    map.addSource("ca-heatmap-src", {
      type: "image",
      url: dataUrl,
      coordinates: [
        [CA_BOUNDS.west, CA_BOUNDS.north],
        [CA_BOUNDS.east, CA_BOUNDS.north],
        [CA_BOUNDS.east, CA_BOUNDS.south],
        [CA_BOUNDS.west, CA_BOUNDS.south],
      ],
    });
    map.addLayer({
      id: "ca-heatmap-layer",
      type: "raster",
      source: "ca-heatmap-src",
      paint: { "raster-opacity": 0.78, "raster-resampling": "linear" },
    });
  }, [snapshotPoints, heatmapMetric, styleVersion]);

  // Render GeoJSON fire perimeters (Monte Carlo, 2D Isochrones, or Elliptical)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !map.isStyleLoaded()) return;

    // Remove previous fire layers
    const existing = map.getStyle().layers?.filter((l) => l.id.startsWith("fire-layer-")) || [];
    for (const l of existing) {
      if (map.getLayer(l.id)) map.removeLayer(l.id);
    }
    const sources = Object.keys(map.getStyle().sources || {}).filter((s) => s.startsWith("fire-src-"));
    for (const s of sources) {
      if (map.getSource(s)) map.removeSource(s);
    }

    for (const layer of fireGeoJsonLayers) {
      if (!layer.data) continue;
      const srcId = `fire-src-${layer.id}`;
      map.addSource(srcId, { type: "geojson", data: layer.data });
      map.addLayer({
        id: `fire-layer-fill-${layer.id}`,
        type: "fill",
        source: srcId,
        paint: { "fill-color": layer.fill, "fill-opacity": layer.opacity },
      });
      map.addLayer({
        id: `fire-layer-line-${layer.id}`,
        type: "line",
        source: srcId,
        paint: { "line-color": layer.stroke, "line-width": 2 },
      });
    }
  }, [fireGeoJsonLayers, styleVersion]);

  // Render 2D Albini (1979) downwind ember spotting trajectories & landing points
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !map.isStyleLoaded()) return;

    for (const id of ["spot-lines-layer", "spot-dots-layer"]) {
      if (map.getLayer(id)) map.removeLayer(id);
    }
    for (const src of ["spot-lines-src", "spot-dots-src"]) {
      if (map.getSource(src)) map.removeSource(src);
    }

    if (!spotFires.length) return;

    const lineFeatures = spotFires.map((s) => ({
      type: "Feature",
      properties: { distance_m: s.distance_m, arrival_hours: s.arrival_hours },
      geometry: {
        type: "LineString",
        coordinates: [
          [s.src_lon, s.src_lat],
          [s.lon, s.lat],
        ],
      },
    }));

    const pointFeatures = spotFires.map((s) => ({
      type: "Feature",
      properties: { distance_m: s.distance_m, arrival_hours: s.arrival_hours },
      geometry: { type: "Point", coordinates: [s.lon, s.lat] },
    }));

    map.addSource("spot-lines-src", {
      type: "geojson",
      data: { type: "FeatureCollection", features: lineFeatures } as any,
    });
    map.addSource("spot-dots-src", {
      type: "geojson",
      data: { type: "FeatureCollection", features: pointFeatures } as any,
    });

    map.addLayer({
      id: "spot-lines-layer",
      type: "line",
      source: "spot-lines-src",
      paint: {
        "line-color": "#fbbf24",
        "line-width": 1.5,
        "line-dasharray": [2, 2],
        "line-opacity": 0.85,
      },
    });
    map.addLayer({
      id: "spot-dots-layer",
      type: "circle",
      source: "spot-dots-src",
      paint: {
        "circle-radius": 4,
        "circle-color": "#f59e0b",
        "circle-stroke-color": "#fef3c7",
        "circle-stroke-width": 1.5,
      },
    });
  }, [spotFires, styleVersion]);

  // Render live CAL FIRE active wildfire incident markers
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    calfireMarkersRef.current.forEach((m) => m.remove());
    calfireMarkersRef.current = calfireIncidents.map((inc) => {
      const el = document.createElement("div");
      el.className =
        "h-3 w-3 cursor-pointer rounded-full border-2 border-red-200 bg-red-600 shadow-sm hover:scale-125 transition-transform";
      el.title = `CAL FIRE: ${inc.name} (${inc.county}) — ${inc.acres.toLocaleString()} ac (${inc.percent_contained}% contained)`;
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        onMapClick(inc.latitude, inc.longitude);
      });
      return new maplibregl.Marker({ element: el })
        .setLngLat([inc.longitude, inc.latitude])
        .addTo(map);
    });
  }, [calfireIncidents]);

  // Render Monitored Addresses + Wildfire Alert Radius Circles
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    monitorMarkersRef.current.forEach((m) => m.remove());
    const active = monitoredAddresses.filter((m) => m.enabled);
    monitorMarkersRef.current = active.map((m) => {
      const el = document.createElement("div");
      el.className =
        "h-3.5 w-3.5 cursor-pointer rounded-full border-2 border-emerald-200 bg-emerald-500 shadow-md hover:scale-125 transition-transform";
      el.title = `${m.label}: ${m.address} (Wildfire alert: ${m.wildfire_radius_miles} mi · Smoke: ${m.smoke_radius_miles} mi)`;
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        onMapClick(m.latitude, m.longitude);
      });
      return new maplibregl.Marker({ element: el })
        .setLngLat([m.longitude, m.latitude])
        .addTo(map);
    });

    if (!map.isStyleLoaded()) return;
    for (const id of ["monitor-rings-fill", "monitor-rings-line"]) {
      if (map.getLayer(id)) map.removeLayer(id);
    }
    if (map.getSource("monitor-rings-src")) map.removeSource("monitor-rings-src");
    if (!active.length) return;

    const ringFeatures = active.map((m) => {
      const km = m.wildfire_radius_miles * 1.60934;
      const dLat = km / 111.32;
      const dLon = km / (111.32 * Math.max(Math.cos((m.latitude * Math.PI) / 180), 0.1));
      const pts: Array<[number, number]> = [];
      for (let i = 0; i <= 48; i++) {
        const theta = (i / 48) * 2 * Math.PI;
        pts.push([m.longitude + dLon * Math.cos(theta), m.latitude + dLat * Math.sin(theta)]);
      }
      return {
        type: "Feature",
        properties: { label: m.label, radius_miles: m.wildfire_radius_miles },
        geometry: { type: "Polygon", coordinates: [pts] },
      };
    });

    map.addSource("monitor-rings-src", {
      type: "geojson",
      data: { type: "FeatureCollection", features: ringFeatures } as any,
    });
    map.addLayer({
      id: "monitor-rings-fill",
      type: "fill",
      source: "monitor-rings-src",
      paint: { "fill-color": "#10b981", "fill-opacity": 0.08 },
    });
    map.addLayer({
      id: "monitor-rings-line",
      type: "line",
      source: "monitor-rings-src",
      paint: {
        "line-color": "#34d399",
        "line-width": 1.6,
        "line-dasharray": [3, 2],
        "line-opacity": 0.85,
      },
    });
  }, [monitoredAddresses, styleVersion]);

  // Animated Wind Particle Streamlines Canvas Overlay
  useEffect(() => {
    const canvas = windCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    if (!showWind) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      return;
    }

    let animId = 0;
    const resize = () => {
      canvas.width = canvas.clientWidth;
      canvas.height = canvas.clientHeight;
    };
    resize();

    // Wind blows FROM windDirDeg -> particles travel TOWARD (windDirDeg + 180)
    const bearingRad = (((windDirDeg + 180) % 360) * Math.PI) / 180;
    const speedPx = Math.max(0.7, Math.min(4.2, windSpeedMs * 0.16));
    const vx = Math.sin(bearingRad) * speedPx;
    const vy = -Math.cos(bearingRad) * speedPx;

    const particles = Array.from({ length: 85 }, () => ({
      x: Math.random() * canvas.width,
      y: Math.random() * canvas.height,
      age: Math.floor(Math.random() * 65),
      maxAge: 50 + Math.floor(Math.random() * 45),
    }));

    const tick = () => {
      ctx.globalCompositeOperation = "destination-in";
      ctx.fillStyle = "rgba(0,0,0,0.88)";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.globalCompositeOperation = "source-over";

      ctx.strokeStyle = windSpeedMs >= 12 ? "rgba(251, 146, 60, 0.58)" : "rgba(56, 189, 248, 0.45)";
      ctx.lineWidth = windSpeedMs >= 12 ? 1.5 : 1.1;

      for (const p of particles) {
        const nx = p.x + vx;
        const ny = p.y + vy;
        ctx.beginPath();
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(nx, ny);
        ctx.stroke();

        p.x = nx;
        p.y = ny;
        p.age++;
        if (p.age > p.maxAge || p.x < 0 || p.x > canvas.width || p.y < 0 || p.y > canvas.height) {
          p.x = Math.random() * canvas.width;
          p.y = Math.random() * canvas.height;
          p.age = 0;
        }
      }
      animId = requestAnimationFrame(tick);
    };

    animId = requestAnimationFrame(tick);
    window.addEventListener("resize", resize);
    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener("resize", resize);
    };
  }, [showWind, windSpeedMs, windDirDeg]);

  const legendMeta = {
    temperature_c: { title: "Statewide Temp (°C)", min: "6°C", mid: "24°C", max: "42°C" },
    vpd_kpa: { title: "Vapor Pressure Deficit", min: "0.3", mid: "2.9", max: "5.5 kPa" },
    humidity_pct: { title: "Relative Humidity", min: "90%", mid: "50%", max: "10% Dry" },
    off: null,
  }[heatmapMetric];

  return (
    <div className="relative h-full w-full overflow-hidden rounded-lg border border-border bg-slate-950">
      <div ref={mapContainerRef} className="h-full w-full" />
      <canvas
        ref={windCanvasRef}
        className="pointer-events-none absolute inset-0 h-full w-full z-10"
      />

      {/* Floating Map Controls (Basemap, 3D Tilt, Wind Streamlines) */}
      <div className="absolute right-3 top-3 z-20 flex items-center gap-1.5 rounded-lg border border-border bg-card/90 p-1 backdrop-blur-md">
        {(["dark", "satellite", "terrain"] as BasemapId[]).map((id) => (
          <button
            key={id}
            onClick={() => setBasemap(id)}
            className={`rounded px-2 py-1 text-[11px] font-medium capitalize transition-colors ${
              basemap === id ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {id}
          </button>
        ))}
        <div className="h-4 w-px bg-border mx-0.5" />
        <button
          onClick={() => setPitch3D((v) => !v)}
          className={`flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium ${
            pitch3D ? "bg-sky-500/20 text-sky-300" : "text-muted-foreground hover:text-foreground"
          }`}
          title="Toggle 3D Camera Tilt"
        >
          <Compass className="h-3 w-3" /> 3D
        </button>
        <button
          onClick={() => setShowWind((v) => !v)}
          className={`flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium ${
            showWind ? "bg-sky-500/20 text-sky-300" : "text-muted-foreground hover:text-foreground"
          }`}
          title="Toggle Animated Wind Streamlines"
        >
          <Wind className="h-3 w-3" /> Wind
        </button>
      </div>

      {/* Floating Legend */}
      {legendMeta && (
        <div className="pointer-events-none absolute bottom-4 left-3 z-20 rounded-lg border border-border bg-card/90 px-3 py-2 text-[11px] backdrop-blur-md">
          <div className="flex items-center gap-1.5 font-medium text-foreground">
            <Layers className="h-3 w-3 text-sky-400" /> {legendMeta.title}
          </div>
          <div
            className="my-1.5 h-2 w-40 rounded"
            style={{ background: "linear-gradient(90deg,#2563eb,#10b981,#eab308,#f97316,#dc2626)" }}
          />
          <div className="flex justify-between font-mono text-[10px] text-muted-foreground">
            <span>{legendMeta.min}</span>
            <span>{legendMeta.mid}</span>
            <span>{legendMeta.max}</span>
          </div>
        </div>
      )}
    </div>
  );
}

import type { Map, RasterSourceSpecification, StyleSpecification } from "maplibre-gl";
import type { MonitoredAddress, SpotFire } from "@/lib/api";
import { counties, droughtColors, state } from "./fields";

// Public domain U.S. Census Bureau county outlines (2010), via Plotly's
// geojson-counties-fips.json. California state union + merged county lines,
// simplified to 0.006 degrees. Provides the clipping mask and offline geography.
const osm =
  'Esri, HERE, Garmin, © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, GIS community';
const esri = "Tiles © Esri and contributors";
function tiles(url: string, attribution: string, maxzoom = 18): RasterSourceSpecification {
  return { type: "raster", tileSize: 256, tiles: [url], attribution, maxzoom };
}
const empty: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
const hidden = { visibility: "none" as const };
const data = { type: "geojson" as const, data: empty };
export const radarTile =
  "https://mesonet.agron.iastate.edu/cache/tile.py/1.0.0/nexrad-n0q-900913/{z}/{x}/{y}.png";
export const levels = {
  p10: { color: "#ffe28b", dash: [1, 2] },
  p50: { color: "#ff963d", dash: [4, 2] },
  p90: { color: "#ff535a", dash: [1, 0] },
  spread: { color: "#ffad67", dash: [1, 0] },
  recorded: { color: "#80fff0", dash: [4, 2] },
};
export type Level = keyof typeof levels;
export const levelFor = (id: string): Level => (id === "p10" || id === "p50" || id === "p90" ? id : "spread");

export function style(): StyleSpecification {
  return {
    version: 8,
    sources: {
      state: { type: "geojson", data: state },
      counties: { type: "geojson", data: counties },
      dark: tiles(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        osm,
      ),
      labels: tiles(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        osm,
      ),
      satellite: tiles(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        esri,
      ),
      terrain: tiles(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        esri,
      ),
      radar: tiles(
        radarTile,
        '<a href="https://mesonet.agron.iastate.edu/ogc/">Iowa Environmental Mesonet</a>',
        10,
      ),
      drought: {
        ...data,
        attribution: '<a href="https://droughtmonitor.unl.edu/">U.S. Drought Monitor</a> via Esri',
      },
      fire: { ...data },
      monitors: { ...data },
      spots: { ...data },
    },
    layers: [
      { id: "water", type: "background", paint: { "background-color": "#0b202d" } },
      { id: "land", type: "fill", source: "state", paint: { "fill-color": "#2a4350" } },
      { id: "dark", type: "raster", source: "dark", paint: { "raster-opacity": 0.8 } },
      {
        id: "terrain",
        type: "raster",
        source: "terrain",
        layout: hidden,
        paint: { "raster-brightness-max": 0.76 },
      },
      { id: "satellite", type: "raster", source: "satellite", layout: hidden },
      { id: "radar", type: "raster", source: "radar", layout: hidden },
      {
        id: "drought",
        type: "fill",
        source: "drought",
        layout: hidden,
        paint: {
          "fill-color": [
            "match",
            ["get", "dm"],
            0,
            droughtColors[0],
            1,
            droughtColors[1],
            2,
            droughtColors[2],
            3,
            droughtColors[3],
            4,
            droughtColors[4],
            "transparent",
          ],
        },
      },
      {
        id: "counties",
        type: "line",
        source: "counties",
        paint: { "line-color": "#cce9ed", "line-width": 0.7, "line-opacity": 0.32 },
      },
      {
        id: "coast",
        type: "line",
        source: "state",
        paint: { "line-color": "#d9f1eb", "line-width": 1.25, "line-opacity": 0.74 },
      },
      {
        id: "monitor-fill",
        type: "fill",
        source: "monitors",
        paint: { "fill-color": "#6fffd8", "fill-opacity": 0.06 },
      },
      {
        id: "monitor-lines",
        type: "line",
        source: "monitors",
        paint: { "line-color": "#6fffd8", "line-dasharray": [3, 2] },
      },
      {
        id: "fire-fill",
        type: "fill",
        source: "fire",
        paint: { "fill-color": ["get", "fill"], "fill-opacity": ["get", "opacity"] },
      },
      {
        id: "fire-edge",
        type: "line",
        source: "fire",
        paint: { "line-color": "#200f13", "line-width": 3.5, "line-opacity": 0.58 },
      },
      ...(Object.keys(levels) as Level[]).map((level) => ({
        id: "fire-" + level,
        type: "line" as const,
        source: "fire",
        filter: ["==", "level", level] as ["==", string, string],
        paint: {
          "line-color": levels[level].color,
          "line-width": 2,
          ...(levels[level].dash[1] ? { "line-dasharray": levels[level].dash } : {}),
        },
      })),
      {
        id: "spots",
        type: "line",
        source: "spots",
        filter: ["==", "$type", "LineString"],
        paint: { "line-color": "#ffdf8c", "line-width": 1.5, "line-dasharray": [2, 2] },
      },
      {
        id: "embers",
        type: "circle",
        source: "spots",
        filter: ["==", "$type", "Point"],
        paint: {
          "circle-radius": 3.5,
          "circle-color": "#ff8a36",
          "circle-stroke-color": "#fff6df",
          "circle-stroke-width": 1,
        },
      },
      { id: "labels", type: "raster", source: "labels", paint: { "raster-contrast": 0.46 } },
    ],
  };
}

export function monitorRings(monitors: MonitoredAddress[]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: monitors
      .filter((m) => m.enabled)
      .map((m) => {
        const d = (m.wildfire_radius_miles * 1.609344) / 111.32;
        const coords = Array.from({ length: 64 }, (_, i) => {
          const a = (i * Math.PI) / 32;
          return [
            m.longitude + (d * Math.cos(a)) / Math.cos((m.latitude * Math.PI) / 180),
            m.latitude + d * Math.sin(a),
          ];
        });
        return {
          type: "Feature",
          properties: {},
          geometry: { type: "Polygon", coordinates: [[...coords, coords[0]]] },
        };
      }),
  };
}
export function spotFeatures(spots: SpotFire[]): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (const s of spots) {
    const point = [s.lon, s.lat];
    features.push(
      { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: point } },
      {
        type: "Feature",
        properties: {},
        geometry: { type: "LineString", coordinates: [[s.src_lon, s.src_lat], point] },
      },
    );
  }
  return { type: "FeatureCollection", features };
}

export interface FireLayer {
  id: string;
  data: GeoJSON.Feature<GeoJSON.Geometry | null> | null;
  fill: string;
  stroke: string;
  opacity: number;
}
export function fireFeatures(
  layers: FireLayer[],
  observed?: GeoJSON.FeatureCollection,
): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (const { id, data, fill, opacity } of layers) {
    if (data?.geometry)
      features.push({
        type: "Feature",
        geometry: data.geometry,
        properties: { level: levelFor(id), fill, opacity },
      });
  }
  for (const f of observed?.features ?? []) {
    if (f.geometry)
      features.push({ ...f, properties: { level: "recorded", fill: levels.recorded.color, opacity: 0.08 } });
  }
  return { type: "FeatureCollection", features };
}

export function fit(
  map: Map,
  collection: GeoJSON.FeatureCollection,
  origin: [number, number],
  duration: number,
) {
  let [west, south] = origin,
    [east, north] = origin;
  const update = ([x, y]: GeoJSON.Position) => {
    west = Math.min(west, x);
    south = Math.min(south, y);
    east = Math.max(east, x);
    north = Math.max(north, y);
  };
  for (const f of collection.features) {
    const g = f.geometry;
    if (g.type === "Polygon") g.coordinates[0]?.forEach(update);
    if (g.type === "MultiPolygon") g.coordinates.forEach((rings) => rings[0]?.forEach(update));
  }
  const small = map.getContainer().clientWidth < 520;
  map.fitBounds(
    [
      [west, south],
      [east, north],
    ],
    {
      padding: {
        left: small ? 24 : 64,
        right: small ? 48 : 64,
        top: small ? 66 : 86,
        bottom: small ? 104 : 120,
      },
      maxZoom: 14,
      duration,
    },
  );
}

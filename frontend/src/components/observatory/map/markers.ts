import { useEffect } from "react";
import maplibregl from "maplibre-gl";
import type { CalFireIncident, MonitoredAddress, Station } from "@/lib/api";
import { monitorRings } from "./style";

type Point = { latitude: number; longitude: number };
const cities: [string, number, number][] = [
  ["Eureka", -124.163, 40.802],
  ["Redding", -122.391, 40.586],
  ["Sacramento", -121.495, 38.58],
  ["San Francisco", -122.42, 37.77],
  ["Fresno", -119.787, 36.738],
  ["Bakersfield", -119.02, 35.373],
  ["Los Angeles", -118.244, 34.052],
  ["San Diego", -117.161, 32.716],
];

export function useMarkers(
  map: maplibregl.Map | null,
  stations: Station[],
  incidents: CalFireIncident[],
  monitors: MonitoredAddress[],
  fallbackLabels: boolean,
  imperial: boolean,
  select: (lat: number, lon: number) => void,
) {
  useEffect(() => {
    if (!map) return;
    map.getSource<maplibregl.GeoJSONSource>("monitors")!.setData(monitorRings(monitors));
    const markers: maplibregl.Marker[] = [];
    const dot = (p: Point, name: string, css: string) => {
      if (!Number.isFinite(p.latitude) || !Number.isFinite(p.longitude)) return;
      const el = document.createElement("button");
      el.type = "button";
      el.title = name;
      el.className = "wx-dot " + css;
      el.setAttribute("aria-label", name);
      el.onclick = (e) => {
        e.stopPropagation();
        select(p.latitude, p.longitude);
      };
      markers.push(new maplibregl.Marker({ element: el }).setLngLat([p.longitude, p.latitude]).addTo(map));
    };
    for (const st of stations) dot(st, `${st.station_id} · ${st.name}`, "wx-station");
    for (const f of incidents) {
      const area =
        f.acres == null
          ? "area unknown"
          : imperial
            ? Math.round(f.acres) + " ac"
            : Math.round(f.acres * 0.404686) + " ha";
      const containment =
        f.percent_contained == null ? "containment unknown" : f.percent_contained + "% contained";
      dot(f, `CAL FIRE · ${f.name} · ${f.county} · ${area} · ${containment}`, "wx-incident");
    }
    for (const m of monitors)
      if (m.enabled) dot(m, `${m.label} · ${m.wildfire_radius_miles} mi fire radius`, "wx-monitor");
    if (fallbackLabels)
      for (const [name, x, y] of cities) {
        const element = document.createElement("span");
        element.className = "wx-city";
        element.textContent = name;
        markers.push(
          new maplibregl.Marker({ element, anchor: "bottom", offset: [0, -10] }).setLngLat([x, y]).addTo(map),
        );
      }
    return () => markers.forEach((m) => m.remove());
  }, [map, stations, incidents, monitors, fallbackLabels, imperial, select]);
}

export function usePin(
  map: maplibregl.Map | null,
  lon: number,
  lat: number,
  showWind: boolean,
  direction: number | null,
  speed: number | null,
  imperial: boolean,
) {
  useEffect(() => {
    if (!map) return;
    const el = document.createElement("div");
    el.className = "wx-pin";
    const pin = new maplibregl.Marker({ element: el }).setLngLat([lon, lat]).addTo(map);
    let arrow: maplibregl.Marker | undefined;
    if (showWind && speed != null && speed > 0 && direction != null) {
      const a = document.createElement("div");
      a.className = "wx-arrow";
      a.title = `Point wind from ${Math.round(direction)}° · ${imperial ? Math.round(speed * 2.23694) + " mph" : speed + " m/s"}`;
      a.setAttribute("aria-label", a.title);
      arrow = new maplibregl.Marker({
        element: a,
        rotation: (direction + 180) % 360,
        rotationAlignment: "map",
        pitchAlignment: "map",
      })
        .setLngLat([lon, lat])
        .addTo(map);
    }
    return () => {
      pin.remove();
      arrow?.remove();
    };
  }, [map, lon, lat, showWind, direction, speed, imperial]);
}

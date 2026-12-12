import { useEffect, useState } from "react";
import type { Map, GeoJSONSource, RasterTileSource, CanvasSource } from "maplibre-gl";
import { Field, Metric, W, H, canvas, corners, pixel } from "./fields";
import { radarTile } from "./style";

// One permanent canvas: swipe comparison does not double the basemap, or
// briefly blend maps with different units while remote tiles are pending.
export function attachField(map: Map) {
  map.addSource("weather", { type: "canvas", canvas: canvas(), coordinates: corners, animate: false });
  map.addLayer(
    { type: "raster", id: "weather", source: "weather", paint: { "raster-fade-duration": 0 } },
    "counties",
  );
}
export function useField(
  map: Map | null,
  left: Field | null,
  right: Field | null,
  split: number,
  compare: boolean,
) {
  useEffect(() => {
    if (!map) return;
    const source = map.getSource<CanvasSource>("weather")!;
    const ctx = source.getCanvas().getContext("2d")!;
    const draw = () => {
      ctx.clearRect(0, 0, W, H);
      if (left?.image) ctx.drawImage(left.image, 0, 0);
      if (compare) {
        const { clientWidth: w, clientHeight: h } = map.getContainer();
        ctx.save();
        ctx.beginPath();
        // Project a screen-space half-plane onto the canvas. This also handles rotation and pitch.
        for (const p of [
          [(split * w) / 100, 0],
          [w, 0],
          [w, h],
          [(split * w) / 100, h],
        ] as [number, number][]) {
          const { lng, lat } = map.unproject(p);
          const [x, y] = pixel(lng, lat);
          ctx.lineTo(x, y);
        }
        ctx.closePath();
        ctx.clip();
        ctx.clearRect(0, 0, W, H);
        if (right?.image) ctx.drawImage(right.image, 0, 0);
        ctx.restore();
      }
      source.play();
      source.pause();
    };
    draw();
    if (compare) {
      map.on("move", draw);
      map.on("resize", draw);
    }
    return () => {
      map.off("move", draw);
      map.off("resize", draw);
    };
  }, [map, left, right, split, compare]);
}

const usdm =
  "https://services9.arcgis.com/RHVPKKiFTONKtxq3/arcgis/rest/services/US_Drought_Intensity_v1/FeatureServer/3/query?where=1%3D1&geometry=-124.7,32.3,-113.9,42.1&geometryType=esriGeometryEnvelope&inSR=4326&outSR=4326&outFields=dm,period&f=geojson&maxAllowableOffset=0.005&geometryPrecision=4";
export function useExternalLayers(map: Map | null, metric: Metric) {
  const [issue, setIssue] = useState("");
  useEffect(() => {
    if (!map) return;
    const radar = metric === "radar";
    map.setLayoutProperty("radar", "visibility", radar ? "visible" : "none");
    map.setLayoutProperty("drought", "visibility", "none");
    setIssue("");
    if (radar) {
      const source = map.getSource<RasterTileSource>("radar")!;
      const refresh = () => source.setTiles([radarTile + "?frame=" + Math.floor(Date.now() / 300000)]);
      refresh();
      const timer = window.setInterval(refresh, 300000);
      return () => window.clearInterval(timer);
    }
    if (metric !== "drought") return;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15000);
    let active = true;
    fetch(usdm, { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw Error();
        return res.json();
      })
      .then((data) => {
        if (!active) return;
        if (data?.type !== "FeatureCollection" || data.exceededTransferLimit) throw Error();
        const period = data.features[0]?.properties?.period;
        setIssue(period ? period.replace(/^(....)(..)(..)$/, "$1-$2-$3") : "No reports");
        map.getSource<GeoJSONSource>("drought")!.setData(data);
        map.setLayoutProperty("drought", "visibility", "visible");
      })
      .catch(() => {
        if (active) setIssue("Unavailable");
      })
      .finally(() => window.clearTimeout(timeout));
    return () => {
      active = false;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [map, metric]);
  return issue;
}

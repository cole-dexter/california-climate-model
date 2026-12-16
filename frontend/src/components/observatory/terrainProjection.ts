// Local orthographic projection in cell units. X is east, Z is south.
// Render the static mesh once per camera change and animate wind separately.
export type Terrain = {
  dimension: number;
  cell_size_m: number;
  elevation_m: (number | null)[];
  fuel: (number | null)[];
  fuel_classes: string[];
  elevation_source: string | null;
  fuel_source: string | null;
  elevation_coverage_pct: number;
  fuel_coverage_pct: number;
  status: string;
};

export type Camera = { yaw: number; pitch: number; vertical: number };
export type Layer = "Elevation" | "Fuels" | "Coverage";
export const ramp = ["#225267", "#308583", "#7db579", "#d9c07b", "#e09462", "#ffecbb"];
export const fuelColors: Record<string, string> = {
  nonburnable: "#8f9bad",
  agricultural: "#ffce78",
  grassland: "#c9d773",
  desert_shrub: "#ea8d65",
  chaparral: "#67c7a4",
  oak_woodland: "#3ba6ca",
  coniferous_forest: "#2a6c65",
};
export const coverage = [
  ["Neither", "#5e5168"],
  ["Elevation only", "#f4b466"],
  ["Fuels only", "#9a91ee"],
  ["Both", "#43dabb"],
] as const;
export const radians = (degrees: number) => (degrees * Math.PI) / 180;
export const limits = (tile: Terrain) => {
  const data = tile.elevation_m.filter((h): h is number => h !== null);
  return data.length ? [Math.min(...data), Math.max(...data)] : [0, 0];
};

// Keep roughly ten isolines across the measured relief.
export function contourInterval(low: number, high: number) {
  return [5, 10, 20, 50, 100, 200, 500].find((step) => high - low <= 12 * step) ?? 500;
}
type Vec = [number, number];
export function prepare(canvas: HTMLCanvasElement) {
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(canvas.clientWidth * ratio);
  canvas.height = Math.round(canvas.clientHeight * ratio);
  const ctx = canvas.getContext("2d")!;
  ctx.scale(ratio, ratio);
  return ctx;
}

const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const gradient = ramp.map(rgb);
function shade(frac: number, light: number, solid?: string) {
  const f = Math.max(0, Math.min(1, frac)) * (gradient.length - 1);
  const index = Math.min(gradient.length - 2, Math.floor(f));
  const color = solid
    ? rgb(solid)
    : gradient[index].map((v, k) => v + (gradient[index + 1][k] - v) * (f - index));
  return "rgb(" + color.map((n) => Math.round(n * light)).join(",") + ")";
}

export function renderMesh(canvas: HTMLCanvasElement, tile: Terrain, camera: Camera, layer: Layer, burn?:number[], members?:number) {
  const ctx = prepare(canvas);
  const { dimension: n, elevation_m: heights, cell_size_m: cell } = tile;
  const [lo, hi] = limits(tile);
  const { yaw, pitch, vertical } = camera;
  const sin = Math.sin(radians(yaw)),
    cos = Math.cos(radians(yaw));
  const tilt = Math.sin(radians(pitch)),
    lift = Math.cos(radians(pitch));
  const width = canvas.clientWidth,
    height = canvas.clientHeight;
  const span = n * (Math.abs(cos) + Math.abs(sin));
  // Fit to actual peaks instead of assuming a maximum-height cliff at every edge.
  let top = (-span * tilt) / 2;
  const bottom = (span * tilt) / 2 + 2.2 * lift;
  heights.forEach((value, i) => {
    if (value === null) return;
    const z = Math.floor(i / n) - (n - 1) / 2,
      x = (i % n) - (n - 1) / 2;
    top = Math.min(top, (z * cos - x * sin) * tilt - ((value - lo) * vertical * lift) / cell);
  });
  const scale = Math.min((width * 0.93) / span, (height - 74) / (bottom - top + 1));
  const interval = contourInterval(lo, hi);
  function project(x: number, z: number, y: number): Vec {
    return [
      width / 2 + scale * (x * cos + z * sin),
      height / 2 + 8 + scale * ((z * cos - x * sin) * tilt - y * lift - (top + bottom) / 2),
    ];
  }

  // Adjacent cells share corner heights. Masked cells have no terrain face.
  const at = (r: number, c: number) => (r >= 0 && c >= 0 && r < n && c < n ? heights[r * n + c] : null);
  const coords = (i: number) => i - n / 2;
  const corners = Array.from({ length: n + 1 }, (_, r) =>
    Array.from({ length: n + 1 }, (_, c) => {
      const values = [at(r - 1, c - 1), at(r - 1, c), at(r, c - 1), at(r, c)].filter(
        (v): v is number => v !== null,
      );
      const h = values.length ? values.reduce((a, b) => a + b, 0) / values.length : lo;
      return {
        top: project(coords(c), coords(r), ((h - lo) * vertical) / cell),
        base: project(coords(c), coords(r), -2.2),
        h,
      };
    }),
  );

  function face(points: Vec[], color: string) {
    ctx.beginPath();
    for (const [x, y] of points) ctx.lineTo(x, y);
    ctx.closePath();
    ctx.fillStyle = ctx.strokeStyle = color;
    ctx.lineWidth = 0.7;
    ctx.stroke();
    ctx.fill();
  }

  // Subtle surveying grid behind the cutaway.
  ctx.lineWidth = 0.7;
  ctx.strokeStyle = "#6ca0ae2b";
  ctx.beginPath();
  for (let p = -80; p <= 80; p += 5) {
    ctx.moveTo(...project(-80, p, -2.6));
    ctx.lineTo(...project(80, p, -2.6));
    ctx.moveTo(...project(p, -80, -2.6));
    ctx.lineTo(...project(p, 80, -2.6));
  }
  ctx.stroke();
  const outline = [corners[0][0], corners[0][n], corners[n][n], corners[n][0]];
  ctx.shadowBlur = 26;
  ctx.shadowColor = "#020a12";
  ctx.shadowOffsetY = 12;
  face(
    outline.map((v) => v.base),
    "#223643",
  );
  ctx.shadowBlur = ctx.shadowOffsetY = 0;

  const depth = (i: number) => Math.floor(i / n) * cos - (i % n) * sin;
  const cells = heights.map((_, i) => i).sort((i, j) => depth(i) - depth(j));
  const probes: (Vec | undefined)[] = [];
  for (const i of cells) {
    const r = Math.floor(i / n),
      c = i % n;
    const [a, b, d, e] = [corners[r][c], corners[r][c + 1], corners[r + 1][c + 1], corners[r + 1][c]];
    const h = heights[i],
      fuel = tile.fuel[i];
    const valid = h !== null;
    const points = [a, b, d, e].map((v) => (valid ? v.top : v.base));
    if (!valid && layer === "Elevation") continue;
    if (valid) {
      // Only outward-facing edges make up the cutaway skirt.
      if (cos > 0 ? r === n - 1 : r === 0) {
        const [u, v] = cos > 0 ? [d, e] : [a, b];
        face([u.top, v.top, v.base, u.base], "#284a50");
      }
      if (sin > 0 ? c === 0 : c === n - 1) {
        const [u, v] = sin > 0 ? [a, e] : [b, d];
        face([u.top, v.top, v.base, u.base], "#19343f");
      }
    }
    const dx = (b.h + d.h - a.h - e.h) / (cell * 2);
    const dz = (e.h + d.h - a.h - b.h) / (cell * 2);
    // Northwest hillshade uses physical gradients independent of the height slider.
    const light = (0.8 + 0.47 * dx + 0.4 * dz) / Math.hypot(1, dx, dz);
    const fill = burn?.[i] && layer !== "Coverage" ? (burn[i] === members ? "#f44939" : "#ffa12e") :
      layer === "Coverage"
        ? coverage[Number(valid) + (fuel === null ? 0 : 2)][1]
        : layer === "Fuels"
          ? fuel === null
            ? coverage[0][1]
            : fuelColors[tile.fuel_classes[fuel]]
          : undefined;
    const contrast = layer === "Elevation" ? 1 : 0.4;
    face(points, shade(((h ?? lo) - lo) / (hi - lo || 1), valid ? 1 + contrast * (light - 0.8) : 1, fill));
    if (layer === "Elevation" && valid) {
      const verts = [a, b, d, e];
      const lower = Math.min(a.h, b.h, d.h, e.h),
        upper = Math.max(a.h, b.h, d.h, e.h);
      for (let level = Math.ceil(lower / interval) * interval; level < upper; level += interval) {
        ctx.beginPath();
        let crossings = 0;
        for (let edge = 0; edge < 4; edge++) {
          const u = verts[edge],
            v = verts[(edge + 1) % 4];
          if (u.h > level === v.h > level) continue;
          const t = (level - u.h) / (v.h - u.h);
          const sx = u.top[0] + t * (v.top[0] - u.top[0]),
            sy = u.top[1] + t * (v.top[1] - u.top[1]);
          if (crossings++ % 2) ctx.lineTo(sx, sy);
          else ctx.moveTo(sx, sy);
        }
        ctx.strokeStyle = "#122f396e";
        ctx.lineWidth = 0.75;
        ctx.stroke();
      }
    }
    probes[i] = [(points[0][0] + points[2][0]) / 2, (points[0][1] + points[2][1]) / 2];
  }
  return { probes, cells, scale, project, lo };
}

export type Mesh = ReturnType<typeof renderMesh>;

// Illustrative tracers of a single meteorological "from" vector. The surface
// changes the height of their display, never the speed or bearing of the wind.
export function paintWind(
  ctx: CanvasRenderingContext2D,
  mesh: Mesh,
  tile: Terrain,
  camera: Camera,
  degrees: number,
  speed: number,
  seconds: number,
) {
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  const dx = -Math.sin(radians(degrees)),
    dz = Math.cos(radians(degrees));
  const n = tile.dimension;
  const shift = seconds * Math.min(10, speed * 0.32);
  const wrap = (v: number) => ((v % n) + n) % n;
  const offset = (v: number) => v - Math.floor(v);
  const origin = mesh.project(0, 0, 0),
    step = mesh.project(dx, dz, 0);
  const vx = step[0] - origin[0],
    vy = step[1] - origin[1];
  const norm = Math.hypot(vx, vy);
  const ux = vx / norm,
    uy = vy / norm;
  const length = Math.min(5, 1.6 + speed * 0.15);
  ctx.lineCap = "round";
  for (let i = 1; i <= 102; i++) {
    const x = wrap(offset(i * 0.618034) * n + shift * dx);
    const z = wrap(offset(i * 0.414214) * n + shift * dz);
    const c = Math.floor(x),
      r = Math.floor(z);
    const val = tile.elevation_m[r * n + c];
    if (val === null) continue;
    const right = c + 1 < n ? c + 1 : c,
      below = r + 1 < n ? r + 1 : r;
    const lerp = (row: number) =>
      (tile.elevation_m[row * n + c] ?? val) * (1 - offset(x)) +
      (tile.elevation_m[row * n + right] ?? val) * offset(x);
    const h = lerp(r) * (1 - offset(z)) + lerp(below) * offset(z);
    const [px, py] = mesh.project(
      x - n / 2 + 0.5,
      z - n / 2 + 0.5,
      ((h - mesh.lo) * camera.vertical) / tile.cell_size_m + 2.2,
    );
    const opacity = Math.min(1, x / 5, z / 5, (n - x) / 5, (n - z) / 5);
    if (i % 6 === 0 && norm * length > 10) {
      ctx.fillStyle = "rgba(232,255,255," + opacity * 0.94 + ")";
      ctx.beginPath();
      ctx.moveTo(px + ux * 2, py + uy * 2);
      ctx.lineTo(px - ux * 4 + uy * 3, py - uy * 4 - ux * 3);
      ctx.lineTo(px - ux * 4 - uy * 3, py - uy * 4 + ux * 3);
      ctx.fill();
    }
    for (let j = 0; j < 3; j++) {
      const t = (length * j) / 3;
      ctx.strokeStyle = "rgba(226,252,255," + opacity * [0.9, 0.56, 0.26][j] + ")";
      ctx.lineWidth = 1.8 - j * 0.4;
      ctx.beginPath();
      ctx.moveTo(px - vx * t, py - vy * t);
      ctx.lineTo(px - vx * (t + length / 3), py - vy * (t + length / 3));
      ctx.stroke();
    }
  }
}

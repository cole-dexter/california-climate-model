import { useEffect, useRef } from "react";
import type { Map } from "maplibre-gl";
import { Field, H, W, pixel } from "./fields";

// Project sampled vectors into screen space once per viewport change. Particle
// motion is intentionally schematic. Its direction and relative speed follow
// the local vector field, including when a user rotates or tilts the map.
export function WindField({
  map,
  left,
  right,
  split,
  still,
}: {
  map: Map;
  left: Field | null;
  right: Field | null;
  split: number;
  still: boolean;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current,
      ctx = c?.getContext("2d");
    if (!ctx || !c || !left?.hasWind) return;
    let frame = 0,
      last = 0;
    const step = still ? 28 : 18;
    function draw() {
      cancelAnimationFrame(frame);
      const width = (c!.width = c!.clientWidth),
        height = (c!.height = c!.clientHeight);
      const cols = Math.ceil(width / step),
        rows = Math.ceil(height / step);
      const cells: { x: number; y: number; dx: number; dy: number }[] = [];
      const grid = new Array<(typeof cells)[number]>(cols * rows);
      for (let j = 0; j < rows; j++)
        for (let i = 0; i < cols; i++) {
          const x = (i + 0.5) * step,
            y = (j + 0.5) * step;
          const { lng, lat } = map.unproject([x, y]);
          const [gx, gy] = pixel(lng, lat);
          if (gx < 0 || gx >= W || gy < 0 || gy >= H) continue;
          const f = x > (width * split) / 100 ? right : left;
          if (!f) continue;
          const k = Math.floor(gy) * W + Math.floor(gx);
          const u = f.u[k],
            v = f.v[k],
            speed = Math.hypot(u, v);
          if (speed < 0.25) continue;
          const p = map.project([lng + (u * 0.0001) / Math.cos((lat * Math.PI) / 180), lat - v * 0.0001]);
          const scale = Math.min(95, speed * 5 + 13) / Math.max(0.00001, Math.hypot(p.x - x, p.y - y));
          const cell = { x, y, dx: (p.x - x) * scale, dy: (p.y - y) * scale };
          grid[j * cols + i] = cell;
          cells.push(cell);
        }
      if (!cells.length) return;
      const spawn = () => {
        const cell = cells[Math.floor(Math.random() * cells.length)];
        return {
          x: cell.x + step * (Math.random() - 0.5),
          y: cell.y + step * (Math.random() - 0.5),
          life: 0.4 + Math.random() * 1.8,
        };
      };
      const particles = Array.from(
        { length: Math.min(map.getZoom() >= 9 ? 145 : 350, Math.ceil(cells.length * 0.45)) },
        spawn,
      );
      const pen = ctx!;
      pen.strokeStyle = map.getZoom() >= 9 ? "rgba(229,250,255,.36)" : "rgba(229,250,255,.54)";
      pen.lineWidth = 1.25;
      const tick = (now: number) => {
        frame = requestAnimationFrame(tick);
        if (now - last < 32) return;
        const elapsed = Math.min(0.07, (now - last) / 1000);
        last = now;
        pen.globalCompositeOperation = "destination-in";
        pen.fillStyle = "rgba(0,0,0,.84)";
        pen.fillRect(0, 0, width, height);
        pen.globalCompositeOperation = "source-over";
        pen.beginPath();
        for (const p of particles) {
          const cell = grid[Math.floor(p.x / step) + Math.floor(p.y / step) * cols];
          if (!cell || p.life < 0 || p.x < 0 || p.x > width || p.y < 0 || p.y > height) {
            Object.assign(p, spawn());
            continue;
          }
          pen.moveTo(p.x, p.y);
          p.x += cell.dx * elapsed;
          p.y += cell.dy * elapsed;
          p.life -= elapsed;
          pen.lineTo(p.x, p.y);
        }
        pen.stroke();
      };
      if (still) {
        pen.beginPath();
        for (const { x, y, dx, dy } of cells) {
          const a = Math.atan2(dy, dx);
          pen.moveTo(x - dx * 0.09, y - dy * 0.09);
          pen.lineTo(x, y);
          for (const side of [-0.6, 0.6]) {
            pen.moveTo(x, y);
            pen.lineTo(x - 3 * Math.cos(a + side), y - 3 * Math.sin(a + side));
          }
        }
        pen.stroke();
      } else frame = requestAnimationFrame(tick);
    }
    const clear = () => {
      cancelAnimationFrame(frame);
      ctx.clearRect(0, 0, c.width, c.height);
    };
    draw();
    map.on("movestart", clear);
    map.on("moveend", draw);
    map.on("resize", draw);
    return () => {
      clear();
      map.off("movestart", clear);
      map.off("moveend", draw);
      map.off("resize", draw);
    };
  }, [map, left, right, split, still]);
  return <canvas aria-hidden ref={ref} className="wx-wind" />;
}

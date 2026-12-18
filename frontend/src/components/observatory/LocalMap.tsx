import { useMemo, useState } from "react";
import { Crosshair, Layers, MoveUpRight, Plus } from "lucide-react";
import { Context, distance, Origin } from "@/lib/local";

const shades = [
  "#163345",
  "#1b4553",
  "#1c555d",
  "#1b6867",
  "#257c70",
  "#419376",
  "#7ea97a",
  "#c4bb7d",
  "#e5a85e",
  "#fb8751",
];
const covers = [
  "#9e82ac",
  "#337d79",
  "#b28756",
  "#a8ad6a",
  "#cc9956",
  "#346393",
  "#967e6e",
  "#c8e1ee",
  "#244553",
];
const titles = ["Report concentration", "Terrain", "Fuel groups"] as const;
type Layer = (typeof titles)[number];
const cell = (n: number) => Math.max(0, Math.min(19, Math.floor(n)));
const letter = (n: number) => String.fromCharCode(65 + n);
const cellName = (x: number, y: number) => letter(x) + (y + 1);

export function LocalMap({
  context,
  onPick,
  imperial,
}: {
  context: Context;
  onPick: (name: string, p: Origin) => void;
  imperial: boolean;
}) {
  const g = context.map;
  const [layer, setLayer] = useState<Layer>("Report concentration");
  const [x0, y0] = g.point;
  const [selected, select] = useState([cell(x0), cell(y0)]);
  const [x, y] = selected;
  const pct = g.percentile[y][x];
  const missing = pct === 255;
  const range = Math.hypot(x + 0.5 - x0, y + 0.5 - y0);
  const tooClose = range <= 1 + 0.25 / Math.SQRT2;
  const outside = range > 10;
  const elevation = g.height_20m[y][x] * 20;
  const rank = missing
    ? "Outside mask"
    : pct >= 90
      ? "Highest tenth"
      : pct <= 10
        ? "Lowest tenth"
        : `Percentile ${pct}`;
  const cover = g.covers[g.cover[y][x]];
  const pixels = useMemo(
    () =>
      g.percentile.map((row, i) =>
        row.map((rank, j) => {
          if (rank === 255) return null;
          const z = g.height_20m[i][j];
          const left = g.height_20m[i][Math.max(0, j - 1)];
          const top = g.height_20m[Math.max(0, i - 1)][j];
          const relief = Math.max(
            -11,
            Math.min(11, (2 * z - (left === 255 ? z : left) - (top === 255 ? z : top)) * 1.25),
          );
          const altitude = `hsl(${186 - z * 0.45} 25% ${Math.min(80, 24 + z * 0.22 + relief)}%)`;
          const color =
            layer === "Report concentration"
              ? shades[Math.min(9, Math.floor(rank / 10))]
              : layer === "Terrain"
                ? altitude
                : covers[g.cover[i][j]];
          return (
            <rect key={i * 20 + j} x={j * 16} y={i * 16} width={15.7} height={15.7} rx={0.6} fill={color} />
          );
        }),
      ),
    [layer, g],
  );
  return (
    <section className="lc-panel lc-map">
      <div className="lc-line">
        <h2>
          <Layers /> Within this area
        </h2>
        <select aria-label="Map layer" value={layer} onChange={(e) => setLayer(e.target.value as Layer)}>
          {titles.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </div>
      <div className="lc-chart-map">
        <div className="lc-raster">
          <svg
            tabIndex={0}
            viewBox="0 0 320 320"
            role="group"
            aria-label="Explore 1 km cells with arrow keys"
            aria-describedby="lc-map-info"
            onClick={(e) => {
              const box = e.currentTarget.getBoundingClientRect();
              select([
                cell(((e.clientX - box.left) * 20) / box.width),
                cell(((e.clientY - box.top) * 20) / box.height),
              ]);
            }}
            onKeyDown={(e) => {
              const step = (
                { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] } as Record<
                  string,
                  number[]
                >
              )[e.key];
              if (step) {
                e.preventDefault();
                select([cell(x + step[0]), cell(y + step[1])]);
              }
            }}
          >
            <rect width="320" height="320" fill="#071b26" />
            {pixels}
            {[80, 160, 240].map((k) => (
              <path key={k} d={`M0 ${k}H320 M${k} 0V320`} stroke="#021724" strokeWidth="1" opacity=".56" />
            ))}
            {g.roads.map((row, i) =>
              row.map(
                (road, j) =>
                  road === 1 && (
                    <circle
                      key={i * 20 + j}
                      cx={j * 16 + 8}
                      cy={i * 16 + 8}
                      r="1.6"
                      fill="#fffff0"
                      opacity=".85"
                    />
                  ),
              ),
            )}
            <rect
              x={16 * x + 1}
              y={16 * y + 1}
              width="14"
              height="14"
              fill="none"
              stroke="white"
              strokeWidth="2"
            />
            <g transform={`translate(${x0 * 16},${y0 * 16})`}>
              <circle r={7} fill="#0e2233" stroke="white" strokeWidth="1.5" />
              <circle r={3} fill="#52f9dc" />
            </g>
          </svg>
          <span aria-hidden="true" className="lc-north">
            ↑ N
          </span>
          <span aria-hidden="true" className="lc-scale">
            5 km
          </span>
        </div>
        <div className="lc-readout" id="lc-map-info">
          <span className="lc-eyebrow">1 km cells</span>
          {layer !== "Fuel groups" ? (
            <div className="lc-scale-key">
              <div
                style={{
                  background:
                    layer === "Terrain"
                      ? "linear-gradient(90deg,#294d51,#c1d9ac)"
                      : `linear-gradient(90deg,${shades.join(",")})`,
                }}
              />
              <span>Lower</span>
              <span>Higher</span>
            </div>
          ) : (
            <div className="lc-fuels">
              {g.covers.map((c, i) => (
                <span key={c}>
                  <i style={{ background: covers[i] }} />
                  {c}
                </span>
              ))}
            </div>
          )}
          <p className="lc-keys">
            <span>
              <Crosshair /> Location
            </span>
            <span>
              <i /> Main road
            </span>
          </p>
          <div aria-live="polite">
            <div className="lc-eyebrow">Cell {cellName(x, y)}</div>
            <h3>{rank}</h3>
            {!missing && (
              <span className="lc-cover">
                {cover} · {imperial ? Math.round(elevation * 3.28084) + " ft" : elevation + " m"}
              </span>
            )}
          </div>
          <button
            className="lc-plain"
            disabled={missing || tooClose || outside}
            onClick={() => onPick("Cell " + cellName(x, y), { row: y, column: x })}
          >
            <Plus /> Test a start
          </button>
          {!missing && (
            <span className="lc-range">
              {tooClose
                ? "Choose a cell beyond the neighborhood."
                : outside
                  ? `Choose a cell within ${distance(10, imperial)}.`
                  : `${distance(range, imperial)} from pin`}
            </span>
          )}
          <button className="lc-link" onClick={() => select([cell(x0), cell(y0)])}>
            <MoveUpRight /> Return to pin
          </button>
        </div>
      </div>
      <p className="lc-caption">
        Select a cell to inspect it. Rank shows where reports tend to cluster inside this square. It does not
        change with today’s weather or estimate risk to a home.
      </p>
      <details>
        <summary>Map sources</summary>
        <p>
          California Albers grid north · square {context.tile} · center {context.center[0].toFixed(3)},{" "}
          {context.center[1].toFixed(3)}. Terrain from Mapzen, 2016 LANDFIRE fuel groups and 2020 Census
          primary and secondary roads. Dots mark road cells. Fuel groups simplify the dominant sampled type.
          The dark margin is outside the state mask.
        </p>
      </details>
    </section>
  );
}

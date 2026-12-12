import { Info } from "lucide-react";
import type { HazardField } from "@/lib/api";
import { clock, type Snapshot } from "@/lib/observatory";
import {
  Metric,
  metrics,
  isGrid,
  isHazard,
  hasHazard,
  hazardDescriptions,
  droughtColors,
  radarColors,
  legend,
} from "./fields";
import { levels, Level } from "./style";

type Props = {
  metric: Metric;
  imperial: boolean;
  unavailable: boolean;
  settingsOpen: boolean;
  toggleSettings: () => void;
  radarFailed: boolean;
  drought: string;
  source?: string;
  time?: string;
  fire: Level[];
  hours: number[];
  observation?: string;
  noContours?: boolean;
};
export function Legend({
  metric,
  imperial,
  unavailable,
  settingsOpen,
  toggleSettings,
  radarFailed,
  drought,
  source,
  time,
  fire,
  hours,
  observation,
  noContours,
}: Props) {
  const ramp = isGrid(metric)
    ? legend(metric, imperial)
    : metric === "radar"
      ? { colors: radarColors, ticks: [0, 35, 70], unit: "dBZ" }
      : metric === "drought"
        ? { colors: droughtColors, ticks: ["D0", "D1", "D2", "D3", "D4"], unit: "" }
        : null;
  const origin =
    source === "California scenario model"
      ? "Simulation"
      : source?.includes("Open-Meteo")
        ? "Open-Meteo"
        : source;
  const provider =
    metric === "drought"
      ? "USDM · " + (drought || "Loading…")
      : metric === "radar"
        ? "IEM NEXRAD · " + (radarFailed ? "Tile errors" : "Latest mosaic")
        : [origin, time && clock(time, true) + " PT"].filter(Boolean).join(" · ");
  const missing =
    metric === "drought"
      ? !drought || ["No reports", "Unavailable"].includes(drought)
      : metric === "radar"
        ? radarFailed
        : unavailable;
  if (!ramp && !fire.length && !noContours) return null;
  const title = (
    <b>
      {metrics[metric]} {ramp?.unit && !metrics[metric].endsWith(ramp.unit) && <span>· {ramp.unit}</span>}
    </b>
  );
  const labels: Record<Level, string> = {
    p10: "10%",
    p50: "50%",
    p90: "90%",
    spread: hours.length
      ? "Modeled spread · " + (hours.length > 1 ? Math.min(...hours) + "–" : "") + Math.max(...hours) + " h"
      : "Modeled spread",
    recorded: "CAL FIRE · final",
  };
  return (
    <div className="wx-key wx-glass">
      {ramp && (
        <div className="wx-scale">
          {isHazard(metric) ? (
            <button
              className="wx-about"
              aria-expanded={settingsOpen}
              aria-label={"About " + metrics[metric] + " layer"}
              title={hazardDescriptions[metric](imperial)}
              onClick={toggleSettings}
            >
              {title}
              <Info size={15} />
            </button>
          ) : (
            title
          )}
          {!missing ? (
            <>
              <div
                className="wx-ramp"
                style={{
                  background:
                    metric === "drought" ? undefined : "linear-gradient(90deg," + ramp.colors.join(",") + ")",
                }}
              >
                {metric === "drought" && droughtColors.map((c) => <i key={c} style={{ background: c }} />)}
              </div>
              <div className="wx-ticks">
                {ramp.ticks.map((t) => (
                  <span key={t}>{t}</span>
                ))}
              </div>
            </>
          ) : (
            isGrid(metric) && <small role="status">No grid data</small>
          )}
          {provider && <small title={provider}>{provider}</small>}
        </div>
      )}
      {(noContours || fire.length > 0) && (
        <div className="wx-fire">
          {noContours ? (
            <small>No modeled contour</small>
          ) : fire.some((l) => l.startsWith("p")) ? (
            <b>Burn probability</b>
          ) : null}
          <div>
            {fire.map((l) => (
              <span key={l} title={l === "recorded" ? observation : undefined}>
                <i
                  style={{
                    borderColor: levels[l].color,
                    borderTopStyle: l === "p10" ? "dotted" : levels[l].dash[1] ? "dashed" : "solid",
                  }}
                />
                {labels[l]}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

type HazardInfoProps = {
  metric: HazardField;
  imperial: boolean;
  snapshot?: Snapshot;
  comparison?: Snapshot;
  labels?: [string, string];
};

function calculation(snapshot: Snapshot | undefined, metric: HazardField) {
  if (!snapshot?.points?.length || snapshot.status === "unavailable" || !hasHazard(snapshot, metric)) {
    return "No grid data";
  }
  const engine = snapshot.hazard_engine;
  const count = snapshot.points.filter((point) => Number.isFinite(point[metric])).length;
  if (!count) return "No grid data";
  const duration = snapshot.hazard_compute_ms;
  return [
    count + " of " + snapshot.points.length + " grid points",
    engine === "rust-rayon" ? "Rust (Rayon)" : engine === "python" ? "Python" : null,
    duration != null && Number.isFinite(duration)
      ? (duration < 0.01 ? "<0.01" : duration.toFixed(2)) + " ms"
      : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function HazardInfo({ metric, imperial, snapshot, comparison, labels }: HazardInfoProps) {
  const grids = labels ? [snapshot, comparison] : [snapshot];
  return (
    <section className="wx-hazard" aria-label="Layer details">
      <b>{metrics[metric]}</b>
      <p>{hazardDescriptions[metric](imperial)}</p>
      {grids.map((grid, i) => (
        <small key={i}>
          {labels && <strong>{labels[i]} · </strong>}
          {calculation(grid, metric)}
        </small>
      ))}
      {grids.some((g) => g?.hazard_compute_ms != null && g.hazard_engine !== "unavailable") && (
        <small>Timing covers the hazard calculations and Python data transfer only.</small>
      )}
    </section>
  );
}

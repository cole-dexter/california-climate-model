import { AlertTriangle, Cpu } from "lucide-react";
import { elevation, round, type Spread } from "@/lib/observatory";

function solverName(engine: string) {
  switch (engine) {
    case "rust_pyo3_rayon":
      return "Rust · Rayon";
    case "rust_pyo3":
      return "Rust";
    case "python":
      return "Python";
    default:
      return engine.replaceAll("_", " ");
  }
}

function computeTime(ms: number) {
  if (ms < 0.01) return "<0.01 ms";
  return ms < 1000 ? round(ms, 2) + " ms" : round(ms / 1000, 2) + " s";
}

function coverage(percent: number) {
  if (percent > 0 && percent < 1) return "<1%";
  if (percent > 99 && percent < 100) return ">99%";
  return round(percent, 0) + "%";
}

export function SpreadStatus({ spread, us }: { spread: Spread; us: boolean }) {
  const { grid_status: grid, landscape: land, engine, compute_time_ms: ms } = spread;
  const physics = spread.physics;
  const history = physics?.moisture_history;
  const final = history?.[history.length - 1];
  const size = spread.grid_dimension ?? (grid && 2 * grid.final_radius_cells + 1);
  const showStarts =
    grid &&
    grid.ignitions_used > 1 &&
    !(grid.ignitions_duplicate || grid.ignitions_nonburnable || grid.ignitions_outside_grid);
  const treatments = grid?.treated_cells ?? 0;
  const timed = ms != null && Number.isFinite(ms) && ms >= 0;
  if (!engine && !timed && !grid && !land) return null;
  return (
    <div className="solver-info sub">
      {(engine || timed) && (
        <div className="section-line" role="group" aria-label="Spread computation">
          {engine && (
            <span>
              <Cpu size={14} />
              {solverName(engine)} solver
            </span>
          )}
          {timed && (
            <span title="Server compute time for the full spread run. Excludes initial terrain lookup and network transfer.">
              {computeTime(ms)} compute
            </span>
          )}
        </div>
      )}
      {!!size && (
        <p>
          {grid?.expanded ? "Grid expanded" : "Grid"} · {size} × {size}
          {spread.cell_size_m != null && " · " + elevation(spread.cell_size_m, us) + " cells"}
        </p>
      )}
      {grid?.adaptive_resolution && <p>Adaptive grid · {grid.resolution_change?.replaceAll("_", " ")}</p>}
      {grid?.resumed_from_hour != null && <p>Reused spread through hour {round(grid.resumed_from_hour)}</p>}
      {physics?.dynamic_moisture && final && <p>End moisture · {round(final.dead_pct)}% dead · {round(final.live_pct)}% live</p>}
      {physics?.terrain_wind && <p>Local terrain wind adjustment</p>}
      {physics?.physical_spotting && <p>Distance-based spotting · {physics.spots_outside_grid} beyond grid</p>}
      {(showStarts || treatments > 0) && (
        <p>
          {showStarts && round(grid.ignitions_used) + " starts used"}
          {showStarts && treatments > 0 && " · "}
          {treatments > 0 && round(treatments) + (treatments === 1 ? " cell treated" : " cells treated")}
        </p>
      )}
      {land && land.status !== "unavailable" && (
        <p>
          USGS 3DEP {coverage(land.elevation_coverage_pct)} · LANDFIRE {coverage(land.fuel_coverage_pct)}
          {land.dominant_vegetation && " · " + land.dominant_vegetation.replaceAll("_", " ")}
          {land.status !== "available" && " · Estimates fill gaps"}
        </p>
      )}
    </div>
  );
}

// Keep omitted starts and clipping visible even when the phone inspector is collapsed.
export function SpreadLimits({
  spread,
  hasBreaks,
  review,
}: {
  spread: Spread;
  hasBreaks: boolean;
  review: () => void;
}) {
  const { grid_status: grid, landscape: land } = spread;
  const notes: string[] = [];
  if (land?.status === "unavailable") notes.push("Mapped terrain unavailable. This run uses estimates.");
  if (land?.ignition_burnable === false) notes.push("Nonburnable ignition cell at the selected point.");
  if (grid) {
    const {
      ignitions_used: used,
      ignitions_outside_grid: outside,
      ignitions_duplicate: duplicates,
      ignitions_nonburnable: blocked,
      first_boundary_hour: hour,
    } = grid;
    const omitted = outside + duplicates + blocked;
    if (omitted && (used + omitted > 1 || land?.ignition_burnable !== false)) {
      const reasons = [
        outside && outside + " outside grid",
        blocked && blocked + " nonburnable",
        duplicates && duplicates + (duplicates === 1 ? " duplicate" : " duplicates"),
      ].filter(Boolean);
      const count = used + omitted;
      notes.push(
        count === 1
          ? "No start used · " + reasons.join(" · ") + "."
          : used + " of " + count + " starts used · " + reasons.join(" · ") + ".",
      );
    }
    if (hasBreaks && grid.treated_cells === 0) notes.push("Fuel breaks removed no burnable cells.");
    if (grid.boundary_reached) {
      const contact = spread.ensemble_members ? "At least one run reaches" : "Spread reaches";
      const when = hour == null ? "" : " at hour " + hour;
      notes.push(contact + " the grid edge" + when + ". Spread beyond this edge is missing.");
    }
    if (grid.stop_reason === "landscape_limit") notes.push("Expansion stopped at the mapped terrain limit.");
    if (grid.stop_reason === "radius_cap") notes.push("The grid is at its maximum width.");
    if (grid.stop_reason === "disabled") notes.push("Automatic expansion is off.");
  }
  if (!notes.length) return null;
  return (
    <div role="status" className="notice spread-limits">
      <AlertTriangle size={16} aria-hidden />
      <div>
        {notes.map((note) => (
          <p key={note}>{note}</p>
        ))}
        <button type="button" onClick={review}>
          Review settings
        </button>
      </div>
    </div>
  );
}

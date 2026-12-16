import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { postJson } from "@/lib/api";
import { area, cardinal, type Hour } from "@/lib/observatory";
import { downloadJson } from "@/lib/utils";

export type Trial = {
  counts: number[][];
  members: number;
  engine: string;
  surface: "ellipse" | "drift";
  ember_path: "advected" | "straight" | "off";
  growth_threshold_ha_h: number | null;
  cell: number;
  clipped: boolean;
  history: {
    cells: number;
    min_cells: number;
    median_cells: number;
    max_cells: number;
    edge_members: number;
    ensemble_off_grid_landings: number;
    spots: number;
    pending_embers: number;
    growth_ha_h: number;
    median_growth_ha_h: number;
    threshold_members: number | null;
    max_advance_m: number;
    advance_bearing_deg: number | null;
    crown_cells: number;
    consumed_equivalent_cells: number;
  }[];
  missing_fuel: number;
  source: string;
  layer_age_hours: Record<string, number>;
};
type Water = {
  series: {
    soil_mm: number;
    snow_mm: number;
    discharge_cms: number;
    peak_cms: number;
    cumulative_m3: number;
    rain_on_snow_mm: number;
    rain_mm: number;
    snowfall_mm: number;
    melt_mm: number;
    deficit_mm: number;
  }[];
};
type Settings = {
  spotting: boolean;
  wind_following: boolean;
  elliptical: boolean;
  growth_threshold_ha_h: number | null;
  feedback: boolean;
  spatial: boolean;
  mapped_inputs: boolean;
  dead_pct: number;
};
const initial: Settings = {
  spotting: true,
  wind_following: false,
  elliptical: false,
  growth_threshold_ha_h: null,
  feedback: false,
  spatial: false,
  mapped_inputs: false,
  dead_pct: 6,
};
export function useStudy(
  lat: number,
  lon: number,
  year: number,
  rows?: Hour[],
) {
  const [options, change] = useState(initial);
  const [soil, setSoil] = useState(50);
  const [snow, setSnow] = useState(0);
  const [mix, setMix] = useState(false);
  const [travel, setTravel] = useState(3);
  const timeline = rows?.slice(0, -1).slice(0, 12);
  const basinInputs = {
    latitude: lat,
    longitude: lon,
    timeline: rows?.slice(1, 13),
    area_km2: 1,
    storage_mm: 100,
    travel_h: travel,
    environment: {
      soil_saturation_pct: soil,
      snow_water_equivalent_mm: snow,
      mixed_precipitation: mix,
    },
  };
  const payload = {
    latitude: lat,
    longitude: lon,
    year,
    timeline,
    ...options,
    members: options.spotting ? 5 : 1,
  };
  const [selected, select] = useState("");
  const key = JSON.stringify([payload, basinInputs]);
  const active = selected === key;
  const fire = useQuery({
    queryKey: ["front", payload],
    enabled: active,
    retry: false,
    staleTime: Infinity,
    queryFn: ({ signal }) =>
      postJson<Trial>("/api/v1/terrain/front", payload, signal),
  });
  const water = useQuery({
    queryKey: ["basin", basinInputs],
    enabled: active,
    retry: false,
    staleTime: Infinity,
    queryFn: ({ signal }) =>
      postJson<Water>("/api/v1/terrain/basin", basinInputs, signal),
  });
  return {
    basinInputs,
    soil,
    snow,
    setSoil,
    setSnow,
    mix,
    setMix,
    travel,
    setTravel,
    options,
    change,
    active,
    run: () => select(active ? "" : key),
    fire,
    water,
    trial: active ? fire.data : undefined,
    payload,
  };
}

function GrowthProfile({
  trial,
  index,
  us,
}: {
  trial: Trial;
  index: number;
  us: boolean;
}) {
  const frame = trial.history[index - 1];
  const growth = trial.history.map((h) => h.median_growth_ha_h);
  const scale = Math.max(1, ...growth);
  const label = (ha: number) => area(ha / 0.404685642, us);
  const reach = us
    ? (frame.max_advance_m / 1609.344).toFixed(2) + " mi"
    : Math.round(frame.max_advance_m) + " m";
  const heading = frame.advance_bearing_deg;
  return (
    <div className="tr-growth">
      <strong>New area · hour {index}</strong>
      <p>
        {label(frame.median_growth_ha_h)} this hour
        {trial.members > 1 ? " · median" : ""}
      </p>
      <div
        className="tr-growth-bars"
        role="img"
        aria-label={growth
          .map((v, i) => `Hour ${i + 1}, ${label(v)}`)
          .join(". ")}
      >
        {growth.map((v, i) => (
          <span
            key={i}
            data-now={index === i + 1}
            title={`Hour ${i + 1} · ${label(v)}`}
            style={{ height: `${(100 * v) / scale}%` }}
          />
        ))}
      </div>
      <small>
        Hour 1 <span>Peak {label(Math.max(...growth))}/h</span> {growth.length}{" "}
        h
      </small>
      {frame.threshold_members !== null &&
        trial.growth_threshold_ha_h !== null && (
          <p>
            {frame.threshold_members} of {trial.members} runs reached your{" "}
            {label(trial.growth_threshold_ha_h)}/h marker.
          </p>
        )}
      <p>
        Farthest edge advance · {reach}
        {heading === null ? "" : " " + cardinal(heading)} · run 1
      </p>
    </div>
  );
}

export function FrontStudy({
  study,
  index,
  us,
}: {
  study: ReturnType<typeof useStudy>;
  index: number;
  us: boolean;
}) {
  const { options, change, active, run, fire, water, trial, payload } = study;
  const frame = trial?.history[index - 1],
    basin = water.data?.series[index - 1];
  return (
    <section className="tr-panel tr-study">
      <h3>Spread & runoff</h3>
      <p>
        Experimental · Ignite the center at hour zero. Follow up to 12 hours
        with the terrain clock.
      </p>
      <label>
        Dead fuel moisture · {options.dead_pct}%
        <input
          type="range"
          min="2"
          max="30"
          value={options.dead_pct}
          onChange={(e) => change({ ...options, dead_pct: +e.target.value })}
        />
      </label>
      {(
        [
          ["elliptical", "Elliptical surface spread"],
          ["spotting", "Five ember runs"],
          ["wind_following", "Track embers through changing winds"],
          ["feedback", "Heat-driven wind adjustment"],
          ["spatial", "Local HRRR archive"],
          ["mapped_inputs", "Local surface files"],
        ] as const
      ).map(([k, label]) => (
        <label key={k}>
          <input
            type="checkbox"
            checked={options[k]}
            disabled={k === "wind_following" && !options.spotting}
            onChange={(e) =>
              change({
                ...options,
                [k]: e.target.checked,
                ...(k === "spotting" && !e.target.checked
                  ? { wind_following: false }
                  : {}),
              })
            }
          />
          {label}
        </label>
      ))}
      <label>
        Growth marker ·{" "}
        {options.growth_threshold_ha_h === null
          ? "off"
          : area(options.growth_threshold_ha_h / 0.404685642, us) + "/h"}
        <input
          type="range"
          min="0"
          max="1000"
          step="10"
          value={options.growth_threshold_ha_h ?? 0}
          onChange={(e) =>
            change({
              ...options,
              growth_threshold_ha_h: +e.target.value || null,
            })
          }
        />
      </label>
      <label>
        Initial soil saturation · {study.soil}%
        <input
          type="range"
          min="0"
          max="100"
          value={study.soil}
          onChange={(e) => study.setSoil(+e.target.value)}
        />
      </label>
      <label>
        Initial snow water · {study.snow} mm
        <input
          type="range"
          min="0"
          max="1000"
          step="10"
          value={study.snow}
          onChange={(e) => study.setSnow(+e.target.value)}
        />
      </label>
      <label>
        <input
          type="checkbox"
          checked={study.mix}
          onChange={(e) => study.setMix(e.target.checked)}
        />
        Mix rain and snow from 0 to 2 °C
      </label>
      <label>
        Routing time · {study.travel} h
        <input
          type="range"
          min="1"
          max="48"
          value={study.travel}
          onChange={(e) => study.setTravel(+e.target.value)}
        />
      </label>
      <button className="control" onClick={run}>
        {active ? "Hide scenario" : "Run scenario"}
      </button>
      {active && (
        <>
          {fire.isFetching && <p role="status">Computing fire fronts…</p>}
          {fire.isError && (
            <p role="alert">
              Spread unavailable. Check for burnable center fuel, terrain and
              any selected local files.
            </p>
          )}
          {water.isError && <p role="alert">Basin calculation unavailable.</p>}
          {index === 0 && <p>Advance the clock to see the first hour.</p>}
          {index > 12 && <p>Return to hours 1–12 to see this scenario.</p>}
          {trial && frame && (
            <>
              <p>
                {trial.engine} · {trial.source} · {trial.members}{" "}
                {trial.members === 1 ? "run" : "runs"}
              </p>
              <p>
                {trial.surface === "ellipse"
                  ? "Elliptical spread"
                  : "Drift spread"}{" "}
                ·{" "}
                {trial.ember_path === "advected"
                  ? "wind-following embers"
                  : trial.ember_path === "straight"
                    ? "straight ember paths"
                    : "no embers"}
              </p>
              <strong>
                {area((frame.cells * trial.cell ** 2) / 4046.8564, us)} · first
                run
              </strong>
              <p>
                {frame.spots} ember starts · {frame.crown_cells} new crown cells
              </p>
              {frame.pending_embers > 0 && (
                <p>
                  {frame.pending_embers} embers still in flight or awaiting
                  ignition.
                </p>
              )}
              <GrowthProfile trial={trial} index={index} us={us} />
              <p>
                <b>Red</b> all runs · <em>Orange</em> some runs. Tap a terrain
                cell for counts. Coverage hides the overlay.
              </p>
              {trial.members > 1 && (
                <p>
                  Median area{" "}
                  {area((frame.median_cells * trial.cell ** 2) / 4046.8564, us)}{" "}
                  · range{" "}
                  {area((frame.min_cells * trial.cell ** 2) / 4046.8564, us)} to{" "}
                  {area((frame.max_cells * trial.cell ** 2) / 4046.8564, us)}
                </p>
              )}
              {frame.edge_members > 0 && (
                <p role="alert">
                  {frame.edge_members} of {trial.members} runs reached the grid
                  edge by this hour.
                </p>
              )}
              {frame.ensemble_off_grid_landings > 0 && (
                <p role="alert">
                  {frame.ensemble_off_grid_landings} potential ember landings
                  fell outside the grid across all runs.
                </p>
              )}
              {trial.missing_fuel > 0 && (
                <p>
                  {trial.missing_fuel} unknown fuel cells block surface spread.
                </p>
              )}
              {Object.entries(trial.layer_age_hours).map(([key, h]) => (
                <p key={key}>
                  {key} layer · {h} h old at start
                </p>
              ))}
            </>
          )}
          {basin && (
            <>
              <strong>{basin.discharge_cms.toFixed(3)} m³/s routed flow</strong>
              <p>
                {basin.deficit_mm.toFixed(1)} mm soil deficit ·{" "}
                {basin.snow_mm.toFixed(1)} mm snow water
              </p>
              <p>
                Peak so far {basin.peak_cms.toFixed(3)} m³/s ·{" "}
                {basin.cumulative_m3.toFixed(0)} m³ routed since start.
              </p>
              {study.mix && (
                <p>
                  Rain {basin.rain_mm.toFixed(1)} mm · snowfall water{" "}
                  {basin.snowfall_mm.toFixed(1)} mm · melt{" "}
                  {basin.melt_mm.toFixed(1)} mm
                </p>
              )}
              {basin.rain_on_snow_mm > 0 && (
                <p>
                  Rain on snow · {basin.rain_on_snow_mm.toFixed(1)} mm this hour
                </p>
              )}
              <p>
                Illustrative 1 km² basin · 100 mm soil storage · {study.travel}{" "}
                h routing · no baseflow.
              </p>
            </>
          )}
          {(trial || water.data) && (
            <button
              className="control"
              onClick={() =>
                downloadJson(
                  {
                    inputs: payload,
                    basinInputs: study.basinInputs,
                    fire: trial,
                    basin: water.data,
                  },
                  "terrain-scenario.json",
                )
              }
            >
              Export scenario
            </button>
          )}
          <p>
            Scenario frequencies are uncalibrated. Follow official warnings.
          </p>
        </>
      )}
    </section>
  );
}

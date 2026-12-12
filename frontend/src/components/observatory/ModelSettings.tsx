import { useEffect, useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import {
  ensemble,
  gridRows,
  models,
  Model,
  parseGridInputs,
  Point,
  Scene,
  Settings,
} from "@/lib/observatory";

function CoordinateList({
  title,
  hint,
  example,
  value,
  error,
  onChange,
}: {
  title: string;
  hint: string;
  example: string;
  value: string;
  error: string;
  onChange: (value: string) => void;
}) {
  const id = title.toLowerCase().replaceAll(" ", "-");
  return (
    <div className="mt-4">
      <div className="section-line">
        <label htmlFor={id}>{title}</label>
        {value && (
          <button
            type="button"
            className="text-xs text-primary"
            aria-label={`Clear ${title.toLowerCase()}`}
            onClick={() => onChange("")}
          >
            Clear
          </button>
        )}
      </div>
      <div className="my-1.5 text-xs text-muted-foreground" id={id + "-hint"}>
        {hint}
      </div>
      <textarea
        id={id}
        aria-describedby={id + "-hint " + id + "-error"}
        aria-invalid={!!error}
        rows={2}
        spellCheck={false}
        className="block w-full resize-y rounded-lg border border-[#2d4352] bg-[#112432] px-3 py-2 font-mono text-sm aria-invalid:border-orange-300"
        placeholder={example}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      <div className="mt-1 text-xs text-orange-200" id={id + "-error"} aria-live="polite">
        {error}
      </div>
    </div>
  );
}

export function ModelSettings({
  scene,
  point,
  initial,
  apply,
  close,
  download,
}: {
  download?: () => void;
  scene: Scene;
  point: Point;
  initial: Settings;
  apply: (next: Settings) => void;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const [s, set] = useState(initial);
  const [members, setMembers] = useState(String(initial.members));
  const replay = scene === "replay";
  const model = replay ? "2d" : s.model;
  const [starts, setStarts] = useState(() => gridRows(initial.additionalIgnitions));
  const [breaks, setBreaks] = useState(() => gridRows(initial.fuelBreaks));
  const [editing, setEditing] = useState(!!starts || !!breaks);
  const { additionalIgnitions, fuelBreaks, ignitionError, breakError } = parseGridInputs(starts, breaks);
  const invalid = model === "2d" && !!(ignitionError || breakError);
  const count = additionalIgnitions.length + fuelBreaks.length;
  function range(
    k: "dryDays" | "duration" | "moisture",
    title: string,
    min: number,
    max: number,
    units = "",
    step = 1,
  ) {
    return (
      <label>
        <span>
          {title}
          <strong>
            {s[k]}
            {units}
          </strong>
        </span>
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={s[k]}
          onChange={(e) => set({ ...s, [k]: +e.target.value })}
        />
      </label>
    );
  }
  return (
    <dialog
      ref={dialog}
      className="model-dialog"
      aria-labelledby="settings-heading"
      onCancel={close}
      onClick={(e) => {
        if (e.target === dialog.current) close();
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (invalid) return;
          if (model === "2d") apply({ ...s, additionalIgnitions, fuelBreaks });
          else if (model === "mc") apply({ ...s, members: Number(members) });
          else apply(s);
          close();
        }}
      >
        <div className="section-line">
          <h2 id="settings-heading">Model settings</h2>
          <button type="button" aria-label="Close" onClick={close}>
            <X size={20} />
          </button>
        </div>
        {replay ? (
          <p>2D terrain uses reconstructed hourly weather. The event clock controls elapsed spread.</p>
        ) : (
          <>
            <label>
              Spread model
              <select value={s.model} onChange={(e) => set({ ...s, model: e.target.value as Model })}>
                {Object.entries(models).map(([id, n]) => (
                  <option key={id} value={id}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            {range("duration", "Spread duration", 1, 24, " h")}
          </>
        )}
        {model !== "elliptical" && (
          <div>
            <label className="check">
              <input
                type="checkbox"
                checked={s.autoExpand}
                onChange={(e) => set({ ...s, autoExpand: e.target.checked })}
              />
              Expand grid automatically
            </label>
            <p>
              Widen the grid from {model === "mc" ? "8.55 to 18.15" : "7.8 to 24.12"} km if spread reaches an
              edge{model === "2d" && " or a start falls outside it"}.
            </p>
          </div>
        )}
        {model === "mc" && (
          <div>
            <div className="section-line">
              <label htmlFor="member-count">Ensemble members</label>
              <input
                id="member-count"
                type="number"
                required
                inputMode="numeric"
                min={ensemble.min}
                max={ensemble.max}
                value={members}
                aria-describedby="member-hint"
                onChange={(e) => setMembers(e.target.value)}
              />
            </div>
            <input
              aria-label="Ensemble members"
              type="range"
              min={ensemble.min}
              max={ensemble.max}
              value={members || ensemble.min}
              onChange={(e) => setMembers(e.target.value)}
            />
            <p id="member-hint">
              {ensemble.min}–{ensemble.max.toLocaleString("en-US")} runs. Larger ensembles take longer to
              compute.
            </p>
          </div>
        )}
        {model === "2d" && (
          <>
            {range("moisture", "Fuel moisture", 2, 30, "%", 0.5)}
            <label className="check">
              <input
                type="checkbox"
                checked={s.spotting}
                onChange={(e) => set({ ...s, spotting: e.target.checked })}
              />
              Ember spotting
            </label>
            <fieldset className="physics-options">
              <legend>Experimental spread settings</legend>
              {([
                ["dynamic_moisture", "Update live and dead fuel moisture"],
                ["terrain_wind", "Adjust winds for terrain"],
                ["physical_spotting", "Use distance-based ember travel"],
                ["adaptive_resolution", "Adapt cell size to the fire"],
                ["incremental", "Reuse unchanged portions of a run"],
              ] as const).map(([key, title]) => {
                const disabled = key === "physical_spotting" && !s.spotting;
                return <label className="check" key={key}>
                  <input type="checkbox" disabled={disabled} checked={!disabled && s[key]}
                    onChange={(e) => set({ ...s, [key]: e.target.checked })} />
                  {title}
                </label>;
              })}
              <p>For sensitivity studies. Check historical comparisons in Evidence before interpreting area changes.</p>
            </fieldset>
            <div className="min-w-0 rounded-xl border border-border p-3">
              <button
                type="button"
                className="section-line w-full gap-2 text-left"
                aria-expanded={editing}
                aria-controls="grid-inputs"
                onClick={() => setEditing(!editing)}
              >
                Ignitions and fuel breaks
                {invalid ? (
                  <span className="ml-auto text-xs text-orange-200">Check entries</span>
                ) : count > 0 ? (
                  <span className="ml-auto text-xs text-primary">{count} added</span>
                ) : null}
                <ChevronDown size={16} className={editing ? "rotate-180" : ""} />
              </button>
              <div id="grid-inputs" hidden={!editing}>
                <p>
                  The selected point ({point.lat.toFixed(4)}, {point.lon.toFixed(4)}) is the first start.
                  Enter one location per line. Shared links include these coordinates.
                </p>
                <CoordinateList
                  title="Additional ignitions"
                  hint="Latitude, longitude · Up to 128 additional starts"
                  example="34.1421, -118.8112"
                  value={starts}
                  error={ignitionError}
                  onChange={setStarts}
                />
                <p>Starts snap to 120 m cells. Duplicate, nonburnable and out-of-grid starts are skipped.</p>
                <CoordinateList
                  title="Fuel breaks"
                  hint="Latitude, longitude, radius in meters · Up to 32 circles"
                  example="34.1378, -118.8094, 250"
                  value={breaks}
                  error={breakError}
                  onChange={setBreaks}
                />
                <p>Fuel breaks remove surface fuels at cell centers. Embers can cross them.</p>
              </div>
            </div>
          </>
        )}
        {scene === "simulation" && (
          <>
            {range("dryDays", "Days since rain · weather indices", 0, 365)}
            <label className="section-line">
              Weather seed
              <input
                required
                type="number"
                min={0}
                max={999999}
                value={s.seed}
                onChange={(e) => set({ ...s, seed: +e.target.value })}
              />
            </label>
          </>
        )}
        {model !== "elliptical" && (
          <div>
            <label className="check">
              <input
                type="checkbox"
                checked={s.landscape}
                onChange={(e) => set({ ...s, landscape: e.target.checked })}
              />
              USGS 3DEP &amp; LANDFIRE {replay ? "2016" : "2025"}
            </label>
            <p>
              Use mapped terrain and fuels for spread. Unavailable cells use estimates. The first lookup may
              take a few seconds.
            </p>
          </div>
        )}
        <button type="button" className="control export-mobile" disabled={!download} onClick={download}>
          Download current GeoJSON
        </button>
        <div className="section-line">
          <button className="control" type="button" onClick={close}>
            Cancel
          </button>
          <button className="primary" type="submit" disabled={invalid}>
            Apply settings
          </button>
        </div>
      </form>
    </dialog>
  );
}

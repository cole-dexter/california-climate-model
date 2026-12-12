import { useEffect, useRef, useState } from "react";
import { Archive, FileUp, RotateCcw, X } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { postJson } from "@/lib/api";
import { area, clock, rain, round, speed, temp, type Spread } from "@/lib/observatory";
import { readStudy, type Study } from "@/lib/study";
import { WeatherTimeline } from "./WeatherTimeline";
import { hazardNames } from "./HazardsView";
import "./studyReader.css";

export function useStudyReader(restore: (query: string) => void, us: boolean, play: (v: boolean) => void) {
  const file = useRef<HTMLInputElement>(null);
  const [study, setStudy] = useState<Study>();
  const [error, fail] = useState("");
  const [busy, setBusy] = useState(false);
  async function open(input: File) {
    fail("");
    setBusy(true);
    try {
      const snapshot = await readStudy(input);
      play(false);
      setStudy(snapshot);
    } catch (error) {
      fail(error instanceof Error ? error.message : "Could not read this study.");
    } finally {
      setBusy(false);
    }
  }
  return {
    button: (
      <button className="control" disabled={busy} onClick={() => file.current?.click()}>
        <FileUp size={15} />
        {busy ? "Reading…" : "Import study"}
      </button>
    ),
    content: (
      <>
        <input
          type="file"
          ref={file}
          aria-label="Study JSON file"
          hidden
          accept="application/json,.json"
          onChange={(e) => {
            const upload = e.currentTarget.files?.[0];
            e.currentTarget.value = "";
            if (upload) void open(upload);
          }}
        />
        {error && (
          <div className="sr-error" role="alert">
            {error}
            <button aria-label="Dismiss import error" onClick={() => fail("")}>
              <X size={16} />
            </button>
          </div>
        )}
        {study && (
          <Reader
            study={study}
            us={us}
            close={() => setStudy(undefined)}
            load={() => {
              restore(study.controls);
              setStudy(undefined);
            }}
          />
        )}
      </>
    ),
  };
}

function Rerun({ study, us }: { study: Study; us: boolean }) {
  const { request, elapsed } = study;
  const rerun = useMutation({
    retry: false,
    mutationFn: async () => {
      if (!request?.payload) throw new Error();
      return postJson<Spread>("/api/v1/fire-risk/" + request.endpoint, request.payload);
    },
  });
  if (!request) return null;
  const spread = rerun.data;
  const acres =
    elapsed === 0
      ? 0
      : study.model === "2d"
        ? (spread?.isochrones?.find((r) => r.hour === elapsed)?.burned_acres ??
          (elapsed === study.duration ? spread?.burned_area_acres : undefined))
        : (spread?.burned_area_acres_stats?.p50_median ?? spread?.spread_area_acres);
  return (
    <div className="study-rerun">
      <p className="hz-note">
        Use the original weather and inputs with the current spread solver. Terrain and model versions can
        change.
      </p>
      <button className="control" disabled={rerun.isPending} onClick={() => rerun.mutate()}>
        <RotateCcw size={15} />
        {rerun.isPending ? "Computing…" : "Rerun with stored weather"}
      </button>
      {rerun.isError && (
        <p role="alert" className="hz-warn">
          Unable to run the solver. Check the server connection. The stored result is unchanged.
        </p>
      )}
      {spread && (
        <div role="status">
          <p>
            New result · {elapsed} h · {acres == null ? "Area unavailable" : area(acres, us)}
          </p>
          {spread.grid_status?.boundary_reached && (
            <p className="hz-warn">The new spread reaches the grid edge.</p>
          )}
          {spread.landscape && spread.landscape.status !== "available" && (
            <p className="hz-warn">Estimates fill missing terrain or fuel cells.</p>
          )}
        </div>
      )}
    </div>
  );
}

function Reader({
  study,
  us,
  close,
  load,
}: {
  study: Study;
  us: boolean;
  close: () => void;
  load: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [index, seek] = useState(study.index);
  const [playing, play] = useState(false);
  const { hours, settings, model } = study;
  const current = hours[index];
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => seek((index + 1) % hours.length), 1200);
    return () => clearTimeout(timer);
  }, [hours, index, playing]);

  return (
    <dialog ref={ref} aria-labelledby="study-title" className="study-dialog ws hz" onCancel={close}>
      <header className="hz-head">
        <div>
          <div className="eyebrow">
            <Archive size={14} /> Imported snapshot ·{" "}
            {study.version ? "v" + study.version : "Version unknown"}
          </div>
          <h2 id="study-title">{study.title}</h2>
          <p>
            {study.lat}° N · {Math.abs(study.lon)}° W · Saved {study.captured.slice(0, 10)} UTC
          </p>
        </div>
        <button className="control" onClick={close}>
          <X size={15} />
          Close study
        </button>
      </header>
      <div className="study-columns">
        <div className="ws-main">
          <div className="hz-head">
            <h3>Stored weather</h3>
            <span className="hz-note">{clock(current.timestamp, true)} PT</span>
          </div>
          <div className="ws-weather">
            {[
              ["Temperature", temp(current.temperature_c, us)],
              ["Humidity", round(current.humidity_pct) + "%"],
              ["Wind", speed(current.wind_speed_ms, us)],
              ["Rain", rain(current.precipitation_mm_hr, us) + "/h"],
              ["Canadian FWI", round(current.fwi)],
              ["Fosberg FFWI", round(current.fosberg_ffwi)],
            ].map(([label, value]) => (
              <div key={label}>
                {label}
                <strong>{value}</strong>
              </div>
            ))}
          </div>
          <WeatherTimeline
            rows={hours}
            index={index}
            onSeek={seek}
            imperial={us}
            replay={study.scene === "replay"}
            fireReplay={study.scene === "replay" && !!model}
            playing={playing}
            setPlaying={play}
          />
          <section className="hz-panel">
            <h3>Stored hazards · {clock(current.timestamp)} PT</h3>
            <div className="ws-levels">
              {study.hazards[index].map(({ name, level }) => (
                <div key={name}>
                  <i data-level={level} />
                  {Object.hasOwn(hazardNames, name) ? hazardNames[name] : name}
                  <span>{level === "unavailable" ? "No estimate" : level}</span>
                </div>
              ))}
            </div>
            <small className="hz-note">
              Scrubbing changes only the stored weather and hazards. Spread stays at the original run time.
            </small>
          </section>
        </div>
        <section className="hz-panel">
          <h3>Original result</h3>
          <p>
            {study.modelName} · {clock(hours[study.index].timestamp, true)} PT
          </p>
          {study.acres != null && (
            <>
              <div className="ws-area">{area(study.acres, us)}</div>
              <div className="hz-note">
                {study.elapsed} h {study.bounds ? "median" : "modeled"} area
                {study.engine && " · " + study.engine.replaceAll("_", " ")}
              </div>
              {study.bounds && (
                <p className="hz-note">
                  P10 – P90 · {area(study.bounds[0], us)} – {area(study.bounds[1], us)}
                </p>
              )}
              {study.clipped && <p className="hz-warn">Spread reached the grid edge. Area may be clipped.</p>}
              <dl>
                <div>
                  <dt>Duration</dt>
                  <dd>{study.duration} h</dd>
                </div>
                <div>
                  <dt>Seed</dt>
                  <dd>{settings.seed}</dd>
                </div>
                {model === "mc" && (
                  <div>
                    <dt>Members</dt>
                    <dd>{settings.members}</dd>
                  </div>
                )}
                {model === "2d" && (
                  <>
                    <div>
                      <dt>Fuel moisture</dt>
                      <dd>{settings.moisture}%</dd>
                    </div>
                    <div>
                      <dt>Extra starts / breaks</dt>
                      <dd>
                        {settings.additionalIgnitions.length} / {settings.fuelBreaks.length}
                      </dd>
                    </div>
                  </>
                )}
                {model !== "elliptical" && (
                  <div>
                    <dt>Mapped inputs</dt>
                    <dd>{settings.landscape ? "Requested" : "Off"}</dd>
                  </div>
                )}
              </dl>
            </>
          )}
          <details>
            <summary>Exact model inputs</summary>
            <pre>{JSON.stringify(study.request?.payload ?? settings, null, 2)}</pre>
          </details>
          <Rerun study={study} us={us} />
        </section>
      </div>
      <footer className="hz-head">
        <p>
          Loading controls returns to the original hour. The app recalculates with current data. Live weather
          and mapped terrain may change.
        </p>
        <button className="primary" onClick={load}>
          Load controls
        </button>
      </footer>
    </dialog>
  );
}

import { useEffect, useMemo, useState, useRef } from "react";
import { Flame, MapPin, Search, X } from "lucide-react";
import { elevation } from "@/lib/observatory";
import { Station } from "@/lib/api";

export interface JumpTarget {
  label: string;
  sub: string;
  lat: number;
  lon: number;
  kind: "station" | "corridor" | "replay";
  replayId?: string;
}

const PRESET_CORRIDORS: JumpTarget[] = [
  {
    label: "Palisades / Malibu Corridor",
    sub: "Santa Monica Mtns • Santa Ana WUI",
    lat: 34.072,
    lon: -118.542,
    kind: "corridor",
  },
  {
    label: "Paradise / Jarbo Gap (2018 Camp Fire)",
    sub: "Butte County • Diablo Wind Replay",
    lat: 39.8103,
    lon: -121.4358,
    kind: "replay",
    replayId: "camp_fire_2018",
  },
  {
    label: "Woolsey Corridor (2018 Woolsey Fire)",
    sub: "LA / Ventura • Chaparral Replay",
    lat: 34.235,
    lon: -118.701,
    kind: "replay",
    replayId: "woolsey_fire_2018",
  },
  {
    label: "Mendocino / August Complex (2020)",
    sub: "Coast Range • Heat Dome Replay",
    lat: 39.776,
    lon: -122.673,
    kind: "replay",
    replayId: "august_complex_2020",
  },
  {
    label: "Blue Canyon / Sierra (Jan 2023 AR4)",
    sub: "Sierra Nevada • Atmospheric River Replay",
    lat: 39.2774,
    lon: -120.7099,
    kind: "replay",
    replayId: "atmospheric_river_2023",
  },
  {
    label: "Death Valley (Badwater Basin)",
    sub: "Mojave Desert • Below sea level",
    lat: 36.25,
    lon: -116.82,
    kind: "corridor",
  },
  {
    label: "Lake Tahoe / Truckee",
    sub: "High Sierra Nevada • Alpine Conifer",
    lat: 39.32,
    lon: -120.1396,
    kind: "corridor",
  },
];

interface CommandPaletteProps {
  open: boolean;
  imperial: boolean;
  onClose: () => void;
  stations: Station[];
  onSelect: (target: JumpTarget) => void;
}

export function CommandPalette({ open, imperial, onClose, stations, onSelect }: CommandPaletteProps) {
  const [query, setQuery] = useState("");

  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open) dialog.current?.showModal();
    else setQuery("");
  }, [open]);
  function choose(item: JumpTarget) {
    onSelect(item);
    onClose();
  }

  const items = useMemo(() => {
    const stationItems: JumpTarget[] = stations.map((s) => ({
      label: `${s.station_id} — ${s.name}`,
      sub: `${s.climate_zone.replaceAll("_", " ")} • ${elevation(s.elevation, imperial)}`,
      lat: s.latitude,
      lon: s.longitude,
      kind: "station",
    }));
    const all = [...PRESET_CORRIDORS, ...stationItems];
    const q = query.trim().toLowerCase();
    if (!q) return all;
    return all.filter((i) => i.label.toLowerCase().includes(q) || i.sub.toLowerCase().includes(q));
  }, [stations, query, imperial]);

  if (!open) return null;

  return (
    <dialog
      ref={dialog}
      className="locations"
      aria-label="Find location"
      onCancel={onClose}
      onClick={(e) => {
        if (e.target === dialog.current) onClose();
      }}
    >
      <div
        className="w-full max-w-lg rounded-xl border border-border bg-card shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
          <Search className="h-4 w-4 text-muted-foreground" />
          <input
            autoFocus
            aria-label="Search locations"
            onKeyDown={(e) => {
              if (e.key === "Enter" && items.length) choose(items[0]);
            }}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Station, corridor or replay"
            className="min-w-0 flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground focus:outline-none"
          />
          <button
            aria-label="Close search"
            onClick={onClose}
            className="text-muted-foreground hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="max-h-80 overflow-y-auto p-1.5">
          {items.map((item) => (
            <button
              key={`${item.kind}-${item.label}`}
              onClick={() => choose(item)}
              className="flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-xs hover:bg-accent transition-colors"
            >
              <div className="flex items-center gap-2.5">
                {item.kind === "replay" ? (
                  <Flame className="h-3.5 w-3.5 text-orange-400 shrink-0" />
                ) : (
                  <MapPin className="h-3.5 w-3.5 text-sky-400 shrink-0" />
                )}
                <div>
                  <div className="font-medium text-foreground">{item.label}</div>
                  <div className="text-[11px] text-muted-foreground">{item.sub}</div>
                </div>
              </div>
              <span className="font-mono text-[10px] text-muted-foreground">
                {item.lat.toFixed(2)}, {item.lon.toFixed(2)}
              </span>
            </button>
          ))}
          {items.length === 0 && (
            <div className="py-6 text-center text-xs text-muted-foreground">No matching locations.</div>
          )}
        </div>
      </div>
    </dialog>
  );
}

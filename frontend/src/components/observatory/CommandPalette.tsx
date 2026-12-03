import { useEffect, useMemo, useState } from "react";
import { Flame, MapPin, Search, X } from "lucide-react";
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
  { label: "Palisades / Malibu Corridor", sub: "Santa Monica Mtns • Santa Ana WUI", lat: 34.072, lon: -118.542, kind: "corridor" },
  { label: "Paradise / Jarbo Gap (2018 Camp Fire)", sub: "Butte County • Diablo Wind Replay", lat: 39.8103, lon: -121.4358, kind: "replay", replayId: "camp_fire_2018" },
  { label: "Woolsey Corridor (2018 Woolsey Fire)", sub: "LA / Ventura • Chaparral Replay", lat: 34.235, lon: -118.701, kind: "replay", replayId: "woolsey_fire_2018" },
  { label: "Mendocino / August Complex (2020)", sub: "Coast Range • Heat Dome Replay", lat: 39.776, lon: -122.673, kind: "replay", replayId: "august_complex_2020" },
  { label: "Blue Canyon / Sierra (Jan 2023 AR4)", sub: "Sierra Nevada • Atmospheric River Replay", lat: 39.2774, lon: -120.7099, kind: "replay", replayId: "atmospheric_river_2023" },
  { label: "Death Valley (Badwater Basin)", sub: "Mojave Desert • -86 m Elevation", lat: 36.25, lon: -116.82, kind: "corridor" },
  { label: "Lake Tahoe / Truckee", sub: "High Sierra Nevada • Alpine Conifer", lat: 39.32, lon: -120.1396, kind: "corridor" },
];

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  stations: Station[];
  onSelect: (target: JumpTarget) => void;
}

export function CommandPalette({ open, onClose, stations, onSelect }: CommandPaletteProps) {
  const [query, setQuery] = useState("");

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (open) onClose();
      } else if (e.key === "Escape" && open) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const items = useMemo(() => {
    const stationItems: JumpTarget[] = stations.map((s) => ({
      label: `${s.station_id} — ${s.name}`,
      sub: `${s.climate_zone.replaceAll("_", " ")} • ${s.elevation} m`,
      lat: s.latitude,
      lon: s.longitude,
      kind: "station",
    }));
    const all = [...PRESET_CORRIDORS, ...stationItems];
    const q = query.trim().toLowerCase();
    if (!q) return all;
    return all.filter(
      (i) => i.label.toLowerCase().includes(q) || i.sub.toLowerCase().includes(q)
    );
  }, [stations, query]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 backdrop-blur-sm pt-24 px-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg rounded-xl border border-border bg-card shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
          <Search className="h-4 w-4 text-muted-foreground" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to California station, fire corridor, or historical replay..."
            className="flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground focus:outline-none"
          />
          <button onClick={onClose} className="text-muted-foreground hover:text-foreground">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="max-h-80 overflow-y-auto p-1.5">
          {items.map((item) => (
            <button
              key={`${item.kind}-${item.label}`}
              onClick={() => {
                onSelect(item);
                onClose();
                setQuery("");
              }}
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
    </div>
  );
}

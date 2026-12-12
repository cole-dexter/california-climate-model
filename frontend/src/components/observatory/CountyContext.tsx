import { useMemo, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { Button, Card } from "@/components/ui/primitives";
import { useFeed } from "@/lib/observatory";

export type Metric = "temperature_c" | "precipitation_mm" | "high_vpd_days";
type Values = Record<Metric, number>;
type Point = [number, number];
export interface County {
  fips: string;
  name: string;
  rings: Point[][]; // Longitude, latitude
  reference: string;
  reference_distance_km: number;
  climate_division: string;
  era5_cell: Point; // Latitude, longitude
  annual: (Values & { year: number; anomaly: Values })[];
  normal: Values;
  trend_per_decade: Values;
}
export interface History {
  first_year: number;
  last_year: number;
  noaa_version: string;
  counties: County[];
}

export function formatCountyValue(k: Metric, value: number, imperial: boolean, difference = false) {
  const [n, unit] =
    k === "temperature_c"
      ? imperial
        ? [value * 1.8 + (difference ? 0 : 32), "°F"]
        : [value, "°C"]
      : k === "precipitation_mm"
        ? imperial
          ? [value / 25.4, " in"]
          : [value, " mm"]
        : [value, " days"];
  return (
    n.toLocaleString("en-US", {
      maximumFractionDigits: 1,
      signDisplay: difference ? "exceptZero" : "auto",
    }) + unit
  );
}

// Approximate initial selection only. The user can select another county near a boundary.
function contains(ring: Point[], lat: number, lon: number) {
  let inside = false;
  for (let i = 1; i < ring.length; i++) {
    const [x0, y0] = ring[i - 1];
    const [x1, y1] = ring[i];
    if (y0 > lat !== y1 > lat && lon < x0 + ((lat - y0) * (x1 - x0)) / (y1 - y0)) inside = !inside;
  }
  return inside;
}

// The archive stores separate exterior rings for mainland and island polygons.
export function findCounty(counties: County[], lat: number, lon: number) {
  return counties.find((c) => c.rings.some((r) => contains(r, lat, lon)));
}

export function useCountyArchive() {
  return useFeed<History>("history/counties");
}

export function useCountyContext(lat: number, lon: number) {
  const { data, isPending, isError } = useCountyArchive();
  const county = useMemo(() => data && findCounty(data.counties, lat, lon), [data, lat, lon]);
  return { county, loading: isPending, error: isError };
}

const variables = {
  temperature_c: "Temperature",
  precipitation_mm: "Precipitation",
};
type Variable = keyof typeof variables;

export function CountyContext({
  county,
  us,
  open,
}: {
  county: County | undefined;
  us: boolean;
  open: () => void;
}) {
  const [metric, setMetric] = useState<Variable>("temperature_c");
  const last = county?.annual.at(-1);
  if (!county || !last)
    return (
      <Card className="space-y-2 p-3.5">
        <h3 className="font-semibold">County climate</h3>
        <p className="text-sm text-muted-foreground" role="status">
          County history unavailable for this point. Choose a county in Climate to explore the archive.
        </p>
        <Button variant="outline" onClick={open}>
          Browse counties <ArrowUpRight size={14} />
        </Button>
      </Card>
    );

  const first = county.annual[0].year;
  const change = (v: number) => formatCountyValue(metric, v, us, true);
  const limit = Math.max(...county.annual.map((r) => Math.abs(r.anomaly[metric]))) || 1;
  const width = county.annual.length * 10;
  return (
    <Card className="min-w-0 space-y-2 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <h3 className="text-sm font-semibold">{county.name} County</h3>
        <Button variant="ghost" className="px-1 text-primary" onClick={open}>
          Climate history <ArrowUpRight size={14} />
        </Button>
      </div>
      <div className="flex rounded-md border bg-background/60 p-0.5">
        {(Object.keys(variables) as Variable[]).map((key) => (
          <button
            key={key}
            className="min-h-8 flex-1 rounded px-1 text-xs font-medium text-muted-foreground hover:text-foreground aria-pressed:bg-secondary aria-pressed:text-primary"
            onClick={() => setMetric(key)}
            aria-pressed={metric === key}
          >
            {variables[key]}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-xs text-muted-foreground tabular-nums">
        <span>
          {last.year}{" "}
          <b className="ml-1 text-lg font-semibold text-foreground">{change(last.anomaly[metric])}</b>
        </span>
        <span>{change(county.trend_per_decade[metric])} / decade</span>
      </div>
      <figure>
        <svg
          role="img"
          aria-label={`${county.name} County annual ${variables[metric].toLowerCase()} change from the 1991–2020 average, ${first} to ${last.year}`}
          className="block h-14 w-full"
          viewBox={`0 -32 ${width} 64`}
          preserveAspectRatio="none"
        >
          <line x2={width} y1={0} y2={0} stroke="#56707e" />
          {county.annual.map(({ year, anomaly }, i) => {
            const value = anomaly[metric];
            const height = (Math.abs(value) / limit) * 31;
            const warmOrDry = metric === "temperature_c" ? value > 0 : value < 0;
            return (
              <rect
                key={year}
                x={i * 10 + 1}
                y={value > 0 ? -height : 0}
                width={8}
                height={height}
                rx={1.25}
                fill={warmOrDry ? "#ffae74" : "#65bce3"}
              >
                <title>
                  {year} · {change(value)}
                </title>
              </rect>
            );
          })}
        </svg>
        <figcaption className="mt-1 flex flex-wrap justify-between gap-x-2 text-xs text-muted-foreground">
          <span>{first}</span>
          <span>vs 1991–2020 average</span>
          <span>{last.year}</span>
        </figcaption>
      </figure>
    </Card>
  );
}

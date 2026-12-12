import { useMemo, useState } from "react";
import { CloudRain, Droplets, Thermometer } from "lucide-react";
import { Button, Card, Select } from "@/components/ui/primitives";
import {
  findCounty,
  useCountyArchive,
  formatCountyValue as format,
  type County,
  type History,
  type Metric,
} from "./CountyContext";
import { EChart } from "./EChart";

const metrics = {
  temperature_c: { name: "Mean temperature", scale: 2, icon: Thermometer },
  precipitation_mm: { name: "Annual precipitation", scale: 300, icon: CloudRain },
  high_vpd_days: { name: "High VPD days", scale: 25, icon: Droplets },
};

function pathFor(c: County) {
  // Local equirectangular projection with longitude scaled at 37° N.
  return c.rings
    .map(
      (ring) =>
        "M" +
        ring
          .map(([x, y]) => [((x + 124.6) * 32).toFixed(2), ((42.2 - y) * 40).toFixed(2)].join(","))
          .join("L") +
        "Z",
    )
    .join(" ");
}

const ramp = ["#3996c7", "#6ab4d7", "#98c7dd", "#bdd0d4", "#fbcc9e", "#f6935b", "#e55739"];
function swatch(metric: Metric, value: number) {
  const v = ((metric === "precipitation_mm" ? -1 : 1) * value) / metrics[metric].scale;
  return ramp[Math.round(3 * (1 + Math.max(-1, Math.min(1, v))))];
}

function AnomalyChart({
  county,
  metric,
  index,
  imperial,
  onSelect,
}: {
  county: County;
  metric: Metric;
  index: number;
  imperial: boolean;
  onSelect: (n: number) => void;
}) {
  const options = useMemo(() => {
    const coefficient = imperial
      ? { temperature_c: 1.8, precipitation_mm: 1 / 25.4, high_vpd_days: 1 }[metric]
      : 1;
    const unit = {
      temperature_c: imperial ? "°F" : "°C",
      precipitation_mm: imperial ? "in" : "mm",
      high_vpd_days: "days",
    }[metric];
    return {
      tooltip: {
        trigger: "axis",
        confine: true,
        backgroundColor: "#0c202b",
        borderColor: "#365561",
        textStyle: { color: "#edf8f8", fontSize: 13 },
        valueFormatter: (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 2 }) + " " + unit,
      },
      grid: { top: 26, left: 10, right: 12, bottom: 8, containLabel: true },
      xAxis: {
        type: "category",
        data: county.annual.map((row) => String(row.year)),
        axisLabel: { color: "#b1c4d1", fontSize: 12, hideOverlap: true, showMaxLabel: true },
        axisTick: { show: false },
        axisLine: { onZero: false, lineStyle: { color: "#4e6776" } },
      },
      yAxis: {
        type: "value",
        name: unit,
        nameGap: 8,
        nameTextStyle: { color: "#b1c4d1" },
        axisLabel: { color: "#b1c4d1", fontSize: 12 },
        splitLine: { lineStyle: { color: "#273e49" } },
      },
      series: [
        {
          name: "Anomaly",
          type: "bar",
          barMaxWidth: 22,
          data: county.annual.map((row, i) => ({
            value: row.anomaly[metric] * coefficient,
            itemStyle: {
              color: swatch(metric, row.anomaly[metric]),
              borderWidth: i === index ? 2 : 0,
              borderColor: "#fff",
            },
          })),
        },
      ],
    };
  }, [county, metric, imperial, index]);
  return <EChart option={options} className="h-56 w-full" onChartClick={(p) => onSelect(p.dataIndex)} />;
}

function CountyDetail({
  history,
  imperial,
  lat,
  lon,
}: {
  history: History;
  imperial: boolean;
  lat: number;
  lon: number;
}) {
  const { counties, first_year: first, last_year: last } = history;
  const [index, setIndex] = useState(last - first);
  const [metric, setMetric] = useState<Metric>("temperature_c");
  const [fips, setFips] = useState(() => findCounty(counties, lat, lon)?.fips ?? "");
  const [hover, setHover] = useState<County>();
  const shapes = useMemo(() => counties.map((c) => ({ ...c, path: pathFor(c) })), [counties]);
  const selected = shapes.find((c) => c.fips === fips);
  const reference = counties.find((c) => c.fips === selected?.reference);
  const row = selected?.annual[index];
  const scale = metrics[metric].scale * (metric === "precipitation_mm" ? -1 : 1);
  const inspected = hover || selected;
  const diff = (v: number) => format(metric, v, imperial, true);
  const unitKeys = Object.keys(metrics) as Metric[];

  return (
    <div className="mx-auto max-w-[1480px] space-y-4 pb-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">County climate history</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            California · {first}–{last} · Changes from the 1991–2020 average
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <label className="text-xs text-muted-foreground">
            County
            <Select
              aria-label="County"
              className="mt-1 block h-10 text-sm text-foreground"
              value={fips}
              onChange={(e) => setFips(e.target.value)}
            >
              {!selected && (
                <option value="" disabled>
                  Choose a county
                </option>
              )}
              {counties.map((c) => (
                <option key={c.fips} value={c.fips}>
                  {c.name}
                </option>
              ))}
            </Select>
          </label>
          <label className="text-xs text-muted-foreground">
            Calendar year
            <Select
              aria-label="Calendar year"
              className="mt-1 block h-10 w-full text-sm text-foreground"
              value={index}
              onChange={(e) => setIndex(Number(e.target.value))}
            >
              {Array.from({ length: last - first + 1 }, (_, i) => (
                <option key={i} value={i}>
                  {first + i}
                </option>
              ))}
            </Select>
          </label>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(300px,0.85fr)_minmax(0,1.5fr)]">
        <Card className="order-2 flex min-w-0 flex-col gap-3 p-4 lg:order-1">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-semibold">
              {metrics[metric].name} · {first + index}
            </h3>
            <span className="text-xs text-muted-foreground">{counties.length} counties</span>
          </div>
          <svg
            viewBox="-4 0 352 400"
            className="mx-auto min-h-72 w-full max-w-md flex-1"
            role="img"
            aria-label={`California, ${metrics[metric].name} anomalies. Use the county selector for exact values.`}
          >
            {shapes.map((c) => (
              <path
                key={c.fips}
                d={c.path}
                className="cursor-pointer hover:brightness-125"
                stroke="#142734"
                strokeWidth={0.9}
                fill={swatch(metric, c.annual[index].anomaly[metric])}
                onMouseEnter={() => setHover(c)}
                onMouseLeave={() => setHover(undefined)}
                onClick={() => setFips(c.fips)}
              >
                <title>
                  {c.name} · {diff(c.annual[index].anomaly[metric])}
                </title>
              </path>
            ))}
            {selected && (
              <>
                <path d={selected.path} fill="none" stroke="#172733" strokeWidth={4} pointerEvents="none" />
                <path d={selected.path} fill="none" stroke="#fff" strokeWidth={2} pointerEvents="none" />
              </>
            )}
          </svg>
          <div className="flex justify-between gap-2 text-sm">
            {inspected ? (
              <>
                <span>{inspected.name} County</span>
                <b className="font-mono text-primary">{diff(inspected.annual[index].anomaly[metric])}</b>
              </>
            ) : (
              <span>Select a county on the map or in the list.</span>
            )}
          </div>
          <div>
            <div className="flex gap-0.5">
              {ramp.map((color) => (
                <span className="h-2 flex-1" key={color} style={{ backgroundColor: color }} />
              ))}
            </div>
            <div className="mt-1 flex justify-between text-xs text-muted-foreground">
              <span>{diff(-scale)}</span>
              <span>Normal</span>
              <span>{diff(scale)}</span>
            </div>
          </div>
        </Card>

        {selected && reference && row ? (
          <div className="order-1 min-w-0 space-y-3 lg:order-2">
            <h3 className="font-semibold">
              {selected.name} County · {row.year}
            </h3>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {unitKeys.map((k) => {
                const Icon = metrics[k].icon;
                return (
                  <button
                    key={k}
                    aria-pressed={metric === k}
                    onClick={() => setMetric(k)}
                    className={`grid grid-cols-[1fr_auto] items-center gap-x-2 rounded-lg border p-3 text-left transition-colors sm:block hover:border-primary ${metric === k ? "border-primary bg-primary/10" : "bg-card"}`}
                  >
                    <span className="flex items-center gap-1.5 text-sm">
                      <Icon className="h-4 w-4 shrink-0 text-primary" />
                      {metrics[k].name}
                    </span>
                    <span className="block text-right text-lg font-semibold tabular-nums sm:mt-2 sm:text-left sm:text-xl">
                      {format(k, row[k], imperial)}
                    </span>
                    <span className="mt-1 block text-xs text-muted-foreground">
                      {format(k, row.anomaly[k], imperial, true)} vs normal
                    </span>
                    <span className="mt-1 block text-right text-xs text-muted-foreground sm:text-left">
                      {format(k, selected.trend_per_decade[k], imperial, true)} / decade
                    </span>
                  </button>
                );
              })}
            </div>
            <Card className="p-4">
              <div className="flex flex-wrap justify-between gap-x-3 gap-y-1">
                <h3 className="text-base font-semibold">{metrics[metric].name} anomaly</h3>
                <span className="text-sm text-muted-foreground">
                  Normal · {format(metric, selected.normal[metric], imperial)}
                </span>
              </div>
              <AnomalyChart
                county={selected}
                metric={metric}
                index={index}
                imperial={imperial}
                onSelect={setIndex}
              />
              <label className="mt-3 flex items-center gap-3 text-sm text-muted-foreground">
                <span>{first}</span>
                <input
                  className="h-8 min-w-0 flex-1 accent-teal-400"
                  type="range"
                  min={0}
                  max={last - first}
                  value={index}
                  aria-label="Select a year"
                  aria-valuetext={String(row.year)}
                  onChange={(e) => setIndex(Number(e.target.value))}
                />
                <span>{last}</span>
              </label>
            </Card>
            <p className="text-sm leading-relaxed text-muted-foreground">
              <b className="text-foreground">Fire weather</b> · High VPD days reach a vapor pressure deficit
              of 3 kPa or more. This tracks atmospheric drying at the {reference.name} ERA5 reference cell (
              {selected.era5_cell.join(", ")}).
              {selected.reference !== selected.fips && (
                <>
                  {" "}
                  {selected.name} shares this regional reference in NOAA division {selected.climate_division}.
                  County centers are about{" "}
                  {Math.round(selected.reference_distance_km * (imperial ? 0.621371 : 1))}{" "}
                  {imperial ? "mi" : "km"} apart.
                </>
              )}{" "}
              Fire danger also depends on wind, fuels and other conditions.
            </p>
          </div>
        ) : (
          <Card role="status" className="order-1 self-start p-4 lg:order-2">
            <h3 className="font-semibold">County history unavailable for this point</h3>
            <p className="mt-1 text-sm text-muted-foreground">
              The point falls outside the mapped county boundaries. Choose a county to explore its history.
            </p>
          </Card>
        )}
      </div>
      {selected && (
        <details className="rounded-lg border bg-card p-4">
          <summary className="cursor-pointer text-sm font-medium">
            All yearly readings for {selected.name} County
          </summary>
          <div className="mt-3 max-h-80 overflow-auto">
            <table className="w-full whitespace-nowrap text-right text-sm tabular-nums">
              <thead className="sticky top-0 bg-secondary">
                <tr>
                  <th className="p-2">Year</th>
                  {unitKeys.map((k) => (
                    <th className="p-2" key={k}>
                      {metrics[k].name} (change)
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {selected.annual.map((r, i) => (
                  <tr key={r.year} className={i === index ? "bg-primary/10" : ""}>
                    <th className="p-2" scope="row">
                      {r.year}
                    </th>
                    {unitKeys.map((k) => (
                      <td className="p-2" key={k}>
                        {format(k, r[k], imperial)}{" "}
                        <span className="text-muted-foreground">
                          ({format(k, r.anomaly[k], imperial, true)})
                        </span>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      <p className="text-xs leading-relaxed text-muted-foreground">
        <a className="underline" href="https://www.ncei.noaa.gov/pub/data/cirs/climdiv/county-readme.txt">
          NOAA nClimDiv
        </a>{" "}
        · County averages for temperature and precipitation, release{" "}
        {history.noaa_version.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3")}. VPD from ERA5 via{" "}
        <a href="https://open-meteo.com/en/docs/historical-weather-api" className="underline">
          Open-Meteo
        </a>{" "}
        (
        <a href="https://creativecommons.org/licenses/by/4.0/" className="underline">
          CC BY 4.0
        </a>
        ). Trends fit a straight line to all annual values. Simplified 2024 Census boundaries give approximate
        county selection near borders.
      </p>
    </div>
  );
}

export function ClimateView({ imperial, lat, lon }: { imperial: boolean; lat: number; lon: number }) {
  const history = useCountyArchive();
  if (history.isError)
    return (
      <div role="alert" className="p-4">
        County archive unavailable. <Button onClick={() => history.refetch()}>Retry</Button>
      </div>
    );
  if (!history.data)
    return (
      <p role="status" className="p-4">
        Loading county history…
      </p>
    );
  return (
    <CountyDetail key={`${lat},${lon}`} history={history.data} lat={lat} lon={lon} imperial={imperial} />
  );
}

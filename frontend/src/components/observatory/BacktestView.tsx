import { useMemo, useState } from "react";
import { BacktestFire, BacktestResponse } from "@/lib/api";
import { Badge, Card, CardContent, CardHeader } from "@/components/ui/primitives";
import { CalendarRange, Clock3, Flame, ScanLine, TrendingUp } from "lucide-react";
import { EChart } from "./EChart";
import { ResolutionStudy } from "./ResolutionStudy";
import { ReportTimingStudy } from "./ReportTimingStudy";
import "./backtest.css";
import { FireEvidence } from "./FireEvidence";
import { downloadJson } from "@/lib/utils";
import { area } from "@/lib/observatory";

const studies = [
  ["Growth", TrendingUp],
  ["Report timing", Clock3],
  ["Resolution", ScanLine],
  ["New reports", CalendarRange],
  ["Final size", Flame],
] as const;

const REGIME_COLORS: Record<string, string> = {
  offshore_wind_driven: "#ef4444",
  plume_dominated_timber: "#f97316",
  grass_fast_mover: "#eab308",
  coastal_brush: "#38bdf8",
  low_severity_control: "#22c55e",
};

function pretty(name: string) {
  return name.replaceAll("_", " ");
}

function compact(value: number) {
  return value >= 1000 ? `${value / 1000}k` : String(value);
}

interface BacktestViewProps {
  data: BacktestResponse | null;
  loading: boolean;
  imperial?: boolean;
  onSelectFire: (fire: BacktestFire) => void;
}

export function BacktestView({ data, loading, onSelectFire, imperial = true }: BacktestViewProps) {
  const [view, setView] = useState("Growth");
  const [controls, includeControls] = useState(false);
  const areaUnit = imperial ? "ac" : "ha";
  const [regimeFilter, setRegimeFilter] = useState<string>("all");

  const filtered = useMemo(() => {
    if (!data) return [];
    return data.benchmarks.filter(
      (b) => (controls || !b.is_control) && (regimeFilter === "all" || b.regime === regimeFilter),
    );
  }, [data, regimeFilter, controls]);

  const scatterOption = useMemo(() => {
    if (!data) return {};
    const regimes = Object.keys(data.regime_breakdown);
    const series: any[] = [
      // 1:1 perfect line
      {
        name: "1:1 Perfect",
        type: "line",
        data: [
          [1, 1],
          [300000, 300000],
        ],
        symbol: "none",
        lineStyle: { color: "#94a3b8", width: 1.5, type: "solid" },
        silent: true,
      },
      // 2x bounds
      {
        name: "±2× Band",
        type: "line",
        data: [
          [1, 2],
          [150000, 300000],
        ],
        symbol: "none",
        lineStyle: { color: "#38bdf8", width: 1, type: "dashed", opacity: 0.55 },
        silent: true,
      },
      {
        name: "±2× Lower",
        type: "line",
        data: [
          [2, 1],
          [300000, 150000],
        ],
        symbol: "none",
        lineStyle: { color: "#38bdf8", width: 1, type: "dashed", opacity: 0.55 },
        silent: true,
      },
    ];

    for (const reg of regimes) {
      const pts = filtered
        .filter((b) => b.regime === reg)
        .map((b) => ({
          value: [b.observed_acres, b.predicted_acres].map((v) => (imperial ? v : v * 0.404685642)),
          fire: b,
        }));
      series.push({
        name: reg.replaceAll("_", " "),
        type: "scatter",
        symbolSize: 13,
        itemStyle: { color: REGIME_COLORS[reg], borderColor: "#0b1120", borderWidth: 1.5 },
        data: pts,
      });
    }

    return {
      backgroundColor: "transparent",
      tooltip: {
        trigger: "item",
        confine: true,
        renderMode: "richText",
        backgroundColor: "#0f172a",
        borderColor: "#24324a",
        textStyle: { color: "#f1f5f9", fontSize: 12, lineHeight: 20 },
        formatter: (p: any) => {
          const f: BacktestFire | undefined = p.data?.fire;
          if (!f) return "";
          return [
            f.name.split(" (")[0] + " · " + f.date,
            `Target   ${area(f.observed_acres, imperial)} (${f.run_hours}h)`,
            `Predicted   ${area(f.predicted_acres, imperial)} (${f.pred_to_obs_ratio}×)`,
            `Risk   ${pretty(f.predicted_risk_level)}`,
          ].join("\n");
        },
      },
      grid: { left: 66, right: 22, top: 20, bottom: 52 },
      xAxis: {
        type: "log",
        name: `Target ${areaUnit} · log scale`,
        nameLocation: "middle",
        nameGap: 28,
        nameTextStyle: { color: "#94a3b8", fontSize: 12 },
        min: controls ? 1 : 100,
        max: 300000,
        axisLabel: { color: "#b5c9d8", fontSize: 12, hideOverlap: true, formatter: compact },
        splitLine: { lineStyle: { color: "rgba(36,50,74,0.5)" } },
      },
      yAxis: {
        type: "log",
        name: `Predicted ${areaUnit} · log scale`,
        nameLocation: "middle",
        nameGap: 46,
        nameTextStyle: { color: "#94a3b8", fontSize: 12 },
        min: controls ? 1 : 100,
        max: 300000,
        axisLabel: { color: "#b5c9d8", fontSize: 12, hideOverlap: true, formatter: compact },
        splitLine: { lineStyle: { color: "rgba(36,50,74,0.5)" } },
      },
      series,
    };
  }, [data, filtered, imperial, areaUnit, controls]);

  if (loading || !data) {
    return (
      <div role="status" className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        {loading ? "Reconstructing historical California fires…" : "The historical backtest is unavailable."}
      </div>
    );
  }

  const s = controls ? data.summary : data.fire_summary;
  const { counts, labels } = controls ? data.risk_confusion_matrix : data.fire_risk_confusion_matrix;
  const split = controls ? data.temporal_comparison : null;
  const weather = data.weather_comparison;
  const calibration = data.calibration;
  const exact = counts.reduce((total, row, i) => total + row[i], 0);
  const withinOne = counts.reduce(
    (total, row, i) => total + row.reduce((sum, count, j) => sum + (Math.abs(i - j) <= 1 ? count : 0), 0),
    0,
  );
  const withinThree = data.benchmarks.filter((b) => (controls || !b.is_control) && b.within_factor_3).length;
  const years = data.benchmarks.map((fire) => Number(fire.date.slice(0, 4)));

  return (
    <div className="mx-auto max-w-[1480px] space-y-4 pb-5">
      <div className="switcher bt-tabs" role="group" aria-label="Backtest study">
        {studies.map(([t, Icon]) => (
          <button key={t} aria-pressed={t === view} onClick={() => setView(t)}>
            <Icon size={15} aria-hidden />
            {t}
          </button>
        ))}
      </div>
      {view === "Growth" ? (
        <>
          <header className="hz-head">
            {" "}
            <div>
              <h2 className="text-xl font-semibold tracking-tight">Historical fire backtest</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                {s.total_fires_tested} California cases · {Math.min(...years)}–{Math.max(...years)} ·
                Retrospective reconstructions using archived inputs
              </p>
            </div>
            <div className="hz-tools">
              <label className="text-sm flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={controls}
                  onChange={(e) => {
                    includeControls(e.target.checked);
                    setRegimeFilter("all");
                  }}
                />{" "}
                Include 2 controls
              </label>
              <button className="control" onClick={() => downloadJson(data, "fire-validation.json")}>
                Download results
              </button>
            </div>
          </header>
          <Card className="p-4 text-sm space-y-3">
            <div className="section-line">
              <h3 className="font-semibold">Weather source sensitivity · wildfires only</h3>
              <button type="button" className="bt-link" onClick={() => setView("Report timing")}>
                Inspect report times →
              </button>
            </div>
            <div className="bt-growth">
              <div>
                <p>Median area error by reconstruction</p>
                {[
                  ["v2.4 · Constructed weather", data.legacy_v24?.fire_summary?.median_factor_error],
                  ["Corrected geometry", data.profile_fire_summary.median_factor_error],
                  ["Station weather", weather.observed.median_factor_error],
                ].map(([label, value]) => (
                  <div key={label} className="bt-source-row">
                    <span>{label}</span>
                    <strong>{value == null ? "—" : value + "×"}</strong>
                  </div>
                ))}
              </div>
              <div>
                <p>Same fires, different weather</p>
                {!!weather.forecast?.total_fires_tested && weather.same_cases_observed ? (
                  <>
                    <div className="bt-source-row">
                      <span>Station observations</span>
                      <strong>{weather.same_cases_observed.median_factor_error}×</strong>
                    </div>
                    <div className="bt-source-row">
                      <span>HRRR forecasts</span>
                      <strong>{weather.forecast.median_factor_error}×</strong>
                    </div>
                    <small>
                      Median error across {weather.forecast.total_fires_tested} matched fires. Closer to 1× is
                      better.
                    </small>
                  </>
                ) : (
                  <p className="hz-note">No paired forecasts available.</p>
                )}
              </div>
              <div>
                <p>Archive checks</p>
                <div className="bt-source-row">
                  <span>Documented starts</span>
                  <strong>
                    {weather.documented_start_count} of {weather.observed.total_fires_tested}
                  </strong>
                </div>
                <div className="bt-source-row">
                  <span>Area conflicts</span>
                  <strong>{data.target_counts.acreage_conflict}</strong>
                </div>
                <div className="bt-source-row">
                  <span>Date mismatches</span>
                  <strong>{data.target_counts.date_mismatch}</strong>
                </div>
              </div>
            </div>
            <p className="text-muted-foreground">
              These targets remain unverified. Where start times are missing, reconstructions may use a
              calendar window.
            </p>
            {!!calibration.interval_count && (
              <details>
                <summary className="cursor-pointer text-primary">
                  Earlier-year calibration and uncertainty
                </summary>
                <p className="mt-2">
                  Across {calibration.evaluation_count} later fires, raw error was{" "}
                  {calibration.raw.median_factor_error}×, the experimental adjustment gave{" "}
                  {calibration.adjusted.median_factor_error}× and the earlier median gave{" "}
                  {calibration.prior_median.median_factor_error}×. The {calibration.nominal_coverage_pct}%
                  intervals covered {calibration.coverage_pct}% of targets, with a median width of{" "}
                  {area(calibration.median_interval_width_acres, imperial)}. These adjustments are diagnostic
                  only.
                </p>
              </details>
            )}
          </Card>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
            {[
              {
                label: "Exact risk tier",
                val: `${s.risk_level_accuracy_pct}%`,
                sub: `${exact} of ${s.total_fires_tested} correct`,
              },
              {
                label: "Within one tier",
                val: `${s.risk_level_within_one_pct}%`,
                sub: `${withinOne} of ${s.total_fires_tested} cases`,
              },
              {
                label: "Majority baseline",
                val: `${s.majority_baseline_accuracy_pct}%`,
                sub: `Always predict ${pretty(s.majority_baseline_level)}`,
              },
              {
                label: "Median area error",
                val: `${s.median_factor_error}×`,
                sub: `${s.factor_of_2_accuracy_pct}% within 2×`,
              },
              {
                label: "Within 3× of area",
                val: `${s.factor_of_3_accuracy_pct}%`,
                sub: `${withinThree} of ${s.total_fires_tested} cases`,
              },
              { label: "Area R² · log₁₀", val: s.r2_log10_acres.toFixed(3), sub: `Log RMSE ${s.log10_rmse}` },
            ].map((k) => (
              <Card className="p-3" key={k.label}>
                <div className="text-sm">{k.label}</div>
                <div className="my-1 text-2xl font-semibold tabular-nums text-primary">{k.val}</div>
                <div className="text-xs text-muted-foreground">{k.sub}</div>
              </Card>
            ))}
          </div>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.3fr_minmax(420px,1fr)]">
            <Card className="min-w-0">
              <CardHeader>
                <h3 className="font-semibold">Initial burned area</h3>
                <span className="text-xs text-muted-foreground">{filtered.length} cases</span>
              </CardHeader>
              <CardContent className="p-3">
                <p className="text-sm text-muted-foreground">
                  Select a point or fire name to open its location. Dashed lines show half and twice the
                  archive target.
                </p>
                <EChart
                  option={scatterOption}
                  className="h-72 w-full"
                  onChartClick={(p) => {
                    if (p?.data?.fire) onSelectFire(p.data.fire);
                  }}
                />
                <div className="text-xs text-muted-foreground">
                  Pearson r {s.pearson_r_log10_acres} · Spearman ρ {s.spearman_rho} ·{" "}
                  {controls ? "All cases" : "Wildfires only"}
                </div>
              </CardContent>
            </Card>
            <Card className="min-w-0">
              <CardHeader>
                <h3 className="font-semibold">Risk tier agreement</h3>
              </CardHeader>
              <CardContent className="space-y-3">
                <p className="text-sm text-muted-foreground">
                  Rows show expected risk. Columns show model predictions for the selected sample.
                </p>
                <div className="overflow-x-auto">
                  <table
                    aria-label="Risk confusion matrix"
                    className="w-full table-fixed text-center text-xs tabular-nums"
                  >
                    <thead>
                      <tr>
                        <th className="w-14 py-1 text-left font-normal">Tier</th>
                        {labels.map((label) => (
                          <th className="py-1 font-normal capitalize" key={label} scope="col">
                            {pretty(label)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {counts.map((row, i) => (
                        <tr key={labels[i]}>
                          <th scope="row" className="py-2 text-left font-normal capitalize">
                            {pretty(labels[i])}
                          </th>
                          {row.map((count, j) => (
                            <td
                              key={labels[j]}
                              className={`border py-2 text-sm ${
                                i === j
                                  ? "bg-primary/15 font-bold text-primary"
                                  : count
                                    ? "bg-amber-500/10 font-bold text-amber-200"
                                    : "text-muted-foreground"
                              }`}
                            >
                              {count}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="text-sm">
                  <span className="text-primary">Diagonal · exact</span> &nbsp;{" "}
                  <span className="text-amber-200">Off diagonal · missed</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  Modeled fire-weather threshold matched the expected flag in {s.red_flag_accuracy_pct}% of
                  cases.
                </p>
              </CardContent>
            </Card>
          </div>
          {split && (
            <Card className="grid gap-3 p-4 sm:grid-cols-[1.5fr_1fr] sm:items-center">
              <div>
                <h3 className="font-semibold">Later cases · {split.split_year} onwards</h3>
                <p className="mt-1 text-sm text-muted-foreground">
                  Compare {split.later_count} later fires against two fixed estimates from{" "}
                  {split.earlier_count} earlier fires. The earlier majority tier was{" "}
                  {pretty(split.earlier_majority_level)} and the median was{" "}
                  {area(split.earlier_median_acres, imperial)}.
                </p>
              </div>
              <table aria-label="Later case performance" className="text-right text-sm tabular-nums">
                <thead className="text-xs text-muted-foreground">
                  <tr>
                    <th />
                    <th>Model</th>
                    <th>Earlier baseline</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <th className="py-1 text-left font-normal">Exact tier</th>
                    <td>{split.model_exact_pct}%</td>
                    <td>{split.baseline_exact_pct}%</td>
                  </tr>
                  <tr>
                    <th className="text-left font-normal">Median area error</th>
                    <td>{split.model_median_factor_error}×</td>
                    <td>{split.baseline_median_factor_error}×</td>
                  </tr>
                </tbody>
              </table>
            </Card>
          )}
          <div className="space-y-2">
            <h3 className="font-semibold">Filter the plot and records by fire regime</h3>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
              {Object.entries(data.regime_breakdown)
                .filter(([reg]) => controls || reg !== "low_severity_control")
                .map(([reg, st]) => (
                  <button
                    type="button"
                    key={reg}
                    aria-pressed={regimeFilter === reg}
                    onClick={() => setRegimeFilter(regimeFilter === reg ? "all" : reg)}
                    className={`rounded-lg border p-3 text-left hover:border-primary ${regimeFilter === reg ? "border-primary bg-primary/10" : "bg-card"}`}
                  >
                    <span className="flex items-center gap-2 text-sm font-medium capitalize">
                      <span
                        className="h-3 w-3 shrink-0 rounded-full"
                        style={{ background: REGIME_COLORS[reg] }}
                      />
                      {pretty(reg)} ({st.count})
                    </span>
                    <span className="mt-1 block text-xs text-muted-foreground">
                      Median error {st.median_factor_error}×
                    </span>
                    <span className="block text-xs text-muted-foreground">
                      {st.factor_of_2_pct}% within 2× · {st.factor_of_3_pct}% within 3×
                    </span>
                  </button>
                ))}
            </div>
          </div>
          <Card>
            <CardHeader>
              <h3 className="font-semibold">Fire records ({filtered.length})</h3>
              {regimeFilter !== "all" && (
                <button onClick={() => setRegimeFilter("all")} className="text-sm text-primary underline">
                  Reset filter
                </button>
              )}
            </CardHeader>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm tabular-nums">
                <thead className="border-b bg-secondary/40 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2">Fire</th>
                    <th className="px-3">Date</th>
                    <th className="px-3">Weather</th>
                    <th className="px-3">Timing check</th>
                    <th className="px-3 text-right">Target</th>
                    <th className="px-3 text-right">Predicted</th>
                    <th className="px-3 text-right">HRRR</th>
                    <th className="px-3 text-right">Ratio</th>
                    <th className="px-3">Expected tier</th>
                    <th className="px-3">Model tier</th>
                    <th className="px-3">Crown regime</th>
                    <th className="px-3">Haines / ERC</th>
                    <th className="px-3">PyroCb</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {filtered.map((b) => (
                    <tr key={b.id} className="hover:bg-accent/50">
                      <th scope="row" className="min-w-52 px-4 font-medium">
                        <button
                          type="button"
                          onClick={() => onSelectFire(b)}
                          className="min-h-11 py-2 text-left text-primary underline-offset-4 hover:underline focus-visible:underline"
                        >
                          {b.name}
                        </button>
                      </th>
                      <td className="whitespace-nowrap px-3 text-muted-foreground">{b.date}</td>
                      <td className="px-3 text-xs whitespace-nowrap">
                        {b.weather_source === "observed" ? (
                          <>
                            {b.weather.station} · {b.weather.distance_km} km
                            <br />
                            {pretty(b.weather.timing)}
                          </>
                        ) : (
                          "Constructed"
                        )}
                      </td>
                      <td className="px-3 text-xs">
                        {b.timing_audit ? (
                          <a
                            className="text-primary underline"
                            target="_blank"
                            rel="noreferrer"
                            href={b.timing_audit.incident_url}
                          >
                            {pretty(b.target_status)}
                          </a>
                        ) : (
                          pretty(b.target_status)
                        )}
                      </td>
                      <td className="px-3 text-right">{area(b.observed_acres, imperial)}</td>
                      <td className="px-3 text-right">{area(b.predicted_acres, imperial)}</td>
                      <td className="px-3 text-right">
                        {b.forecast_acres != null ? area(b.forecast_acres, imperial) : "—"}
                      </td>
                      <td
                        className={`px-3 text-right ${b.within_factor_2 ? "text-primary" : "text-amber-300"}`}
                      >
                        {b.pred_to_obs_ratio.toFixed(2)}×
                      </td>
                      <td className="px-3 capitalize">{pretty(b.expected_risk_level)}</td>
                      <td className="px-3 capitalize">{pretty(b.predicted_risk_level)}</td>
                      <td className="px-3 capitalize">{pretty(b.crown_fire_regime)}</td>
                      <td className="px-3">
                        H{b.peak_haines_index} / {b.peak_erc_index}
                      </td>
                      <td className="px-3">
                        {b.pyrocb_potential ? <Badge variant="destructive">PyroCb</Badge> : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      ) : view === "Report timing" ? (
        <ReportTimingStudy us={imperial} />
      ) : view === "Resolution" ? (
        <ResolutionStudy us={imperial} />
      ) : (
        <FireEvidence size={view === "Final size"} us={imperial} />
      )}
    </div>
  );
}

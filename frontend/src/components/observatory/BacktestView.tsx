import { useMemo, useState } from "react";
import { BacktestFire, BacktestResponse } from "@/lib/api";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { EChart } from "./EChart";

const REGIME_COLORS: Record<string, string> = {
  offshore_wind_driven: "#ef4444",
  plume_dominated_timber: "#f97316",
  grass_fast_mover: "#eab308",
  coastal_brush: "#38bdf8",
  low_severity_control: "#22c55e",
};

interface BacktestViewProps {
  data: BacktestResponse | null;
  loading: boolean;
  onSelectFire: (fire: BacktestFire) => void;
}

export function BacktestView({ data, loading, onSelectFire }: BacktestViewProps) {
  const [regimeFilter, setRegimeFilter] = useState<string>("all");

  const filtered = useMemo(() => {
    if (!data) return [];
    if (regimeFilter === "all") return data.benchmarks;
    return data.benchmarks.filter((b) => b.regime === regimeFilter);
  }, [data, regimeFilter]);

  const scatterOption = useMemo(() => {
    if (!data) return {};
    const regimes = Object.keys(REGIME_COLORS);
    const series: any[] = [
      // 1:1 perfect line
      {
        name: "1:1 Perfect",
        type: "line",
        data: [[10, 10], [300000, 300000]],
        symbol: "none",
        lineStyle: { color: "#94a3b8", width: 1.5, type: "solid" },
        silent: true,
      },
      // 2x bounds
      {
        name: "±2× Band",
        type: "line",
        data: [[10, 20], [150000, 300000]],
        symbol: "none",
        lineStyle: { color: "#38bdf8", width: 1, type: "dashed", opacity: 0.55 },
        silent: true,
      },
      {
        name: "±2× Lower",
        type: "line",
        data: [[20, 10], [300000, 150000]],
        symbol: "none",
        lineStyle: { color: "#38bdf8", width: 1, type: "dashed", opacity: 0.55 },
        silent: true,
      },
    ];

    for (const reg of regimes) {
      const pts = data.benchmarks
        .filter((b) => b.regime === reg)
        .map((b) => ({
          value: [b.observed_acres, b.predicted_acres],
          fire: b,
        }));
      series.push({
        name: reg.replaceAll("_", " "),
        type: "scatter",
        symbolSize: 11,
        itemStyle: { color: REGIME_COLORS[reg], borderColor: "#0b1120", borderWidth: 1.5 },
        data: pts,
      });
    }

    return {
      backgroundColor: "transparent",
      tooltip: {
        trigger: "item",
        backgroundColor: "#0f172a",
        borderColor: "#24324a",
        textStyle: { color: "#f1f5f9", fontSize: 12 },
        formatter: (p: any) => {
          const f: BacktestFire | undefined = p.data?.fire;
          if (!f) return "";
          return `<b>${f.name}</b> (${f.date})<br/>
            Observed: <b>${f.observed_acres.toLocaleString()} ac</b> (${f.run_hours}h)<br/>
            Predicted: <b>${f.predicted_acres.toLocaleString()} ac</b> (${f.pred_to_obs_ratio}×)<br/>
            Regime: ${f.crown_fire_regime} | Haines ${f.peak_haines_index} | ERC ${f.peak_erc_index}`;
        },
      },
      legend: {
        top: 4,
        textStyle: { color: "#94a3b8", fontSize: 11 },
        data: regimes.map((r) => r.replaceAll("_", " ")),
      },
      grid: { left: 64, right: 24, top: 38, bottom: 44 },
      xAxis: {
        type: "log",
        name: "Observed Initial-Run Acres (Log10)",
        nameLocation: "middle",
        nameGap: 28,
        nameTextStyle: { color: "#94a3b8", fontSize: 11 },
        min: 10,
        max: 300000,
        axisLabel: { color: "#94a3b8", fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(36,50,74,0.5)" } },
      },
      yAxis: {
        type: "log",
        name: "Predicted Acres (Log10)",
        nameLocation: "middle",
        nameGap: 46,
        nameTextStyle: { color: "#94a3b8", fontSize: 11 },
        min: 10,
        max: 300000,
        axisLabel: { color: "#94a3b8", fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(36,50,74,0.5)" } },
      },
      series,
    };
  }, [data]);

  if (loading || !data) {
    return (
      <div className="flex h-96 items-center justify-center text-sm text-muted-foreground">
        Running 24-fire historical California wildfire backtest (2003–2025)...
      </div>
    );
  }

  const s = data.summary;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        {[
          { label: "Log10 R²", val: s.r2_log10_acres.toFixed(3), sub: `Pearson r = ${s.pearson_r_log10_acres}` },
          { label: "Spearman ρ", val: s.spearman_rho.toFixed(3), sub: `Log10 RMSE ${s.log10_rmse}` },
          { label: "Median Error", val: `${s.median_factor_error}×`, sub: "Across 3.5 orders of mag." },
          { label: "Factor-of-2", val: `${s.factor_of_2_accuracy_pct}%`, sub: "Within 0.5×–2.0× obs." },
          { label: "Factor-of-3", val: `${s.factor_of_3_accuracy_pct}%`, sub: `${s.total_fires_tested}/${s.total_fires_tested} fires` },
          { label: "Risk / Red Flag", val: `${s.risk_level_accuracy_pct}%`, sub: `Red Flag ${s.red_flag_accuracy_pct}%` },
        ].map((k) => (
          <Card key={k.label}>
            <CardContent className="p-3">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{k.label}</div>
              <div className="mt-1 font-mono text-xl font-bold text-foreground">{k.val}</div>
              <div className="text-[11px] text-muted-foreground">{k.sub}</div>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Observed vs. Predicted Burned Area ({s.total_fires_tested} California Wildfires, 2003–2025)</CardTitle>
            <Badge variant="default">Click any fire to inspect on map</Badge>
          </CardHeader>
          <CardContent>
            <EChart
              option={scatterOption}
              className="h-80 w-full"
              onChartClick={(p) => {
                if (p?.data?.fire) onSelectFire(p.data.fire);
              }}
            />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Accuracy by California Fire Regime</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {Object.entries(data.regime_breakdown).map(([reg, st]) => (
              <button
                key={reg}
                onClick={() => setRegimeFilter(regimeFilter === reg ? "all" : reg)}
                className={`w-full rounded-md border p-2.5 text-left transition-colors ${
                  regimeFilter === reg ? "border-sky-500 bg-sky-500/10" : "border-border/70 bg-background/50 hover:bg-accent/60"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-2 text-xs font-semibold capitalize text-foreground">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: REGIME_COLORS[reg] }} />
                    {reg.replaceAll("_", " ")}
                  </span>
                  <span className="font-mono text-[11px] text-muted-foreground">{st.count} fires</span>
                </div>
                <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-muted-foreground">
                  <span>MdAFE: <b className="text-foreground">{st.median_factor_error}×</b></span>
                  <span>2×: <b className="text-sky-400">{st.factor_of_2_pct}%</b></span>
                  <span>3×: <b className="text-emerald-400">{st.factor_of_3_pct}%</b></span>
                </div>
              </button>
            ))}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Individual Historical Fire Benchmarks ({filtered.length})</CardTitle>
          {regimeFilter !== "all" && (
            <button onClick={() => setRegimeFilter("all")} className="text-xs text-sky-400 hover:underline">
              Reset filter
            </button>
          )}
        </CardHeader>
        <CardContent className="overflow-x-auto p-0">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border bg-secondary/40 text-[10px] uppercase tracking-wider text-muted-foreground">
              <tr>
                <th className="px-3.5 py-2">Fire</th>
                <th className="px-3 py-2">Date</th>
                <th className="px-3 py-2 text-right">Obs. Acres</th>
                <th className="px-3 py-2 text-right">Pred. Acres</th>
                <th className="px-3 py-2 text-right">Ratio</th>
                <th className="px-3 py-2">Crown Regime</th>
                <th className="px-3 py-2 text-center">Haines / ERC</th>
                <th className="px-3 py-2 text-center">PyroCb</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {filtered.map((b) => (
                <tr key={b.id} className="hover:bg-accent/50 transition-colors">
                  <td className="px-3.5 py-2 font-medium text-foreground">{b.name}</td>
                  <td className="px-3 py-2 font-mono text-muted-foreground">{b.date}</td>
                  <td className="px-3 py-2 text-right font-mono">{b.observed_acres.toLocaleString()}</td>
                  <td className="px-3 py-2 text-right font-mono text-sky-300">{b.predicted_acres.toLocaleString()}</td>
                  <td className="px-3 py-2 text-right font-mono">
                    <span className={b.within_factor_2 ? "text-emerald-400" : "text-amber-300"}>
                      {b.pred_to_obs_ratio.toFixed(2)}×
                    </span>
                  </td>
                  <td className="px-3 py-2 capitalize text-muted-foreground">{b.crown_fire_regime.replaceAll("_", " ")}</td>
                  <td className="px-3 py-2 text-center font-mono">H{b.peak_haines_index} / {b.peak_erc_index}</td>
                  <td className="px-3 py-2 text-center">
                    {b.pyrocb_potential ? <Badge variant="destructive">PyroCb</Badge> : <span className="text-muted-foreground">—</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

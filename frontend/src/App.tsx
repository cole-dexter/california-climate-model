import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Cpu,
  Download,
  Flame,
  Map as MapIcon,
  Pause,
  Play,
  Radio,
  Search,
  Server,
  Wind,
} from "lucide-react";
import {
  api,
  BacktestFire,
  BacktestResponse,
  CalFireIncident,
  MonitoredAddress,
  SnapshotPoint,
  Station,
} from "@/lib/api";
import { downloadJson, riskBadgeClass } from "@/lib/utils";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Select } from "@/components/ui/primitives";
import { EChart } from "@/components/observatory/EChart";
import { HeatmapMetric, ObservatoryMap } from "@/components/observatory/ObservatoryMap";
import { BacktestView } from "@/components/observatory/BacktestView";
import { ClusterView } from "@/components/observatory/ClusterView";
import { CommandPalette, JumpTarget } from "@/components/observatory/CommandPalette";

type ActiveTab = "observatory" | "backtest" | "cluster";
type SpreadMode = "mc" | "2d" | "elliptical";

export default function App() {
  // Initialize state from URL query params for bookmarkable homelab views
  const initialParams = new URLSearchParams(window.location.search);
  const [activeTab, setActiveTab] = useState<ActiveTab>("observatory");
  const [liveMode, setLiveMode] = useState<boolean>(initialParams.get("live") === "1");
  const [lat, setLat] = useState<number>(Number(initialParams.get("lat")) || 34.1408);
  const [lon, setLon] = useState<number>(Number(initialParams.get("lon")) || -118.8062);
  const [mapZoom, setMapZoom] = useState<number | undefined>(undefined);
  const [scenario, setScenario] = useState<string>(initialParams.get("scenario") || "santa_ana");
  const [month, setMonth] = useState<number>(Number(initialParams.get("month")) || 10);
  const [heatmapMetric, setHeatmapMetric] = useState<HeatmapMetric>("temperature_c");
  const [spreadMode, setSpreadMode] = useState<SpreadMode>((initialParams.get("mode") as SpreadMode) || "mc");
  const [hours, setHours] = useState<number>(6);
  const [timelapseIdx, setTimelapseIdx] = useState<number>(0);
  const [playing, setPlaying] = useState<boolean>(false);
  const [paletteOpen, setPaletteOpen] = useState<boolean>(false);
  const [replayId, setReplayId] = useState<string>("");

  const [kernelInfo, setKernelInfo] = useState<any>(null);
  const [stations, setStations] = useState<Station[]>([]);
  const [calfireIncidents, setCalfireIncidents] = useState<CalFireIncident[]>([]);
  const [monitoredAddresses, setMonitoredAddresses] = useState<MonitoredAddress[]>([]);
  const [snapshot, setSnapshot] = useState<SnapshotPoint[]>([]);
  const [diag, setDiag] = useState<any>(null);
  const [fwi, setFwi] = useState<any>(null);
  const [forecast, setForecast] = useState<any>(null);
  const [liveWeather, setLiveWeather] = useState<any>(null);
  const [airQuality, setAirQuality] = useState<any>(null);
  const [comparisons, setComparisons] = useState<any[]>([]);
  const [elevProfile, setElevProfile] = useState<any[]>([]);
  const [spreadData, setSpreadData] = useState<any>(null);
  const [replayData, setReplayData] = useState<any>(null);
  const [backtestData, setBacktestData] = useState<BacktestResponse | null>(null);
  const [backtestLoading, setBacktestLoading] = useState<boolean>(false);

  // Sync key state to URL query params
  useEffect(() => {
    const p = new URLSearchParams();
    p.set("lat", lat.toFixed(4));
    p.set("lon", lon.toFixed(4));
    p.set("scenario", scenario);
    p.set("month", String(month));
    p.set("mode", spreadMode);
    if (liveMode) p.set("live", "1");
    window.history.replaceState(null, "", `?${p.toString()}`);
  }, [lat, lon, scenario, month, spreadMode, liveMode]);

  // Global Cmd+K shortcut
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Load NOAA stations, monitored addresses & Rust kernel telemetry once
  useEffect(() => {
    api.stations().then((r) => setStations(r.stations)).catch(() => {});
    api.status().then((s) => setKernelInfo(s.physics_kernel)).catch(() => {});
    api.monitors().then((m) => setMonitoredAddresses(m.monitors || [])).catch(() => {});
  }, []);

  // Load live CAL FIRE incidents when Live Mode is active
  useEffect(() => {
    if (!liveMode) {
      setCalfireIncidents([]);
      return;
    }
    api.liveCalfireIncidents().then((r) => setCalfireIncidents(r.incidents || [])).catch(() => {});
  }, [liveMode]);

  // Load statewide heatmap snapshot when scenario/month changes
  useEffect(() => {
    api.statewideSnapshot(scenario, month).then((r) => setSnapshot(r.points)).catch(() => {});
  }, [scenario, month]);

  // Load 32-fire backtest lazily when tab is opened
  useEffect(() => {
    if (activeTab === "backtest" && !backtestData && !backtestLoading) {
      setBacktestLoading(true);
      api
        .backtest()
        .then((res) => setBacktestData(res))
        .finally(() => setBacktestLoading(false));
    }
  }, [activeTab, backtestData, backtestLoading]);

  // Core point analysis fetch
  const analyzePoint = useCallback(async () => {
    const [d, f, fc, cmp, aq] = await Promise.all([
      api.currentDiagnostics(lat, lon, scenario, month),
      api.fwi(lat, lon, scenario, month),
      api.forecast(lat, lon, scenario),
      api.compareScenarios(lat, lon, month),
      api.liveAirQuality(lat, lon).catch(() => null),
    ]);
    setDiag(d);
    setFwi(f);
    setForecast(fc);
    setComparisons(cmp.comparisons || []);
    setAirQuality(aq);

    let activeWeather = {
      temperature_c: f.simulated_weather.temperature_c,
      humidity_pct: f.simulated_weather.humidity_pct,
      wind_speed_ms: f.simulated_weather.wind_speed_ms,
      wind_direction_deg: f.simulated_weather.wind_direction_deg,
    };

    if (liveMode) {
      const lw = await api.livePointWeather(lat, lon).catch(() => null);
      setLiveWeather(lw);
      if (lw?.current) {
        activeWeather = {
          temperature_c: lw.current.temperature,
          humidity_pct: lw.current.humidity,
          wind_speed_ms: lw.current.wind_speed,
          wind_direction_deg: lw.current.wind_direction,
        };
      }
    } else {
      setLiveWeather(null);
    }

    const bearing = (activeWeather.wind_direction_deg + 180) % 360;
    api.elevationProfile(lat, lon, bearing).then((ep) => setElevProfile(ep.profile || [])).catch(() => {});

    const commonPayload = {
      ignition_latitude: lat,
      ignition_longitude: lon,
      temperature: activeWeather.temperature_c,
      humidity: activeWeather.humidity_pct,
      wind_speed: activeWeather.wind_speed_ms,
      wind_direction: activeWeather.wind_direction_deg,
      time_hours: hours,
    };

    if (spreadMode === "2d") {
      const sp = await api.spread2D({
        ...commonPayload,
        cell_size_m: 120,
        grid_radius_cells: 32,
        enable_spotting: true,
        diurnal_coupling: true,
      });
      setSpreadData(sp);
      setTimelapseIdx((sp.isochrones?.length || 1) - 1);
    } else if (spreadMode === "mc") {
      const mc = await api.spreadMonteCarlo({
        ...commonPayload,
        n_members: 48,
        cell_size_m: 150,
        grid_radius_cells: 28,
      });
      setSpreadData(mc);
    } else {
      const el = await api.spreadElliptical(commonPayload);
      setSpreadData(el);
    }
  }, [lat, lon, scenario, month, spreadMode, hours, liveMode]);

  useEffect(() => {
    analyzePoint().catch(() => {});
  }, [analyzePoint]);

  // Time-lapse Play/Pause loop for 2D isochrones
  useEffect(() => {
    if (!playing || spreadMode !== "2d" || !spreadData?.isochrones?.length) return;
    const timer = window.setInterval(() => {
      setTimelapseIdx((idx) => (idx + 1) % spreadData.isochrones.length);
    }, 900);
    return () => window.clearInterval(timer);
  }, [playing, spreadMode, spreadData]);

  // Replay handler
  const handleReplayChange = async (id: string) => {
    setReplayId(id);
    if (!id) {
      setReplayData(null);
      return;
    }
    setLiveMode(false);
    const r = await api.replay(id);
    setReplayData(r);
    setLat(r.location.latitude);
    setLon(r.location.longitude);
    setMapZoom(10.2);
    setSpreadMode("2d");
  };

  // Build MapLibre GeoJSON layers from active spread mode (including nested isochrone rings)
  const fireGeoJsonLayers = useMemo(() => {
    if (!spreadData) return [];
    if (spreadMode === "mc" && spreadData.probability_contours_geojson) {
      return [
        { id: "p10", data: spreadData.probability_contours_geojson.p10_outer, fill: "#eab308", stroke: "#facc15", opacity: 0.22 },
        { id: "p50", data: spreadData.probability_contours_geojson.p50_median, fill: "#f97316", stroke: "#fb923c", opacity: 0.38 },
        { id: "p90", data: spreadData.probability_contours_geojson.p90_core, fill: "#dc2626", stroke: "#f87171", opacity: 0.56 },
      ];
    }
    if (spreadMode === "2d" && spreadData.isochrones?.length) {
      const idx = Math.min(timelapseIdx, spreadData.isochrones.length - 1);
      const layers: Array<{ id: string; data: any; fill: string; stroke: string; opacity: number }> = [];
      // Render nested inner isochrones as subtle contour rings up to active hour
      for (let i = idx; i >= 0; i--) {
        const iso = spreadData.isochrones[i];
        const isActive = i === idx;
        layers.push({
          id: `2d-iso-${iso.hour}`,
          data: iso.geojson,
          fill: isActive ? "#ef4444" : "#f97316",
          stroke: isActive ? "#fb923c" : "rgba(253, 186, 116, 0.55)",
          opacity: isActive ? 0.42 : 0.12,
        });
      }
      return layers;
    }
    if (spreadData.perimeter_geojson) {
      return [{ id: "ell", data: spreadData.perimeter_geojson, fill: "#ef4444", stroke: "#fb923c", opacity: 0.42 }];
    }
    return [];
  }, [spreadData, spreadMode, timelapseIdx]);

  // ECharts Option 1: FWI + FFWI Dual Radial Gauge
  const gaugeOption = useMemo(() => {
    const fwiVal = Math.min(100, Math.round(fwi?.fire_indices?.fwi || 0));
    const ffwiVal = Math.round(fwi?.fire_indices?.fosberg_ffwi || 0);
    return {
      backgroundColor: "transparent",
      series: [
        {
          type: "gauge",
          center: ["27%", "58%"],
          radius: "82%",
          min: 0,
          max: 100,
          axisLine: {
            lineStyle: {
              width: 7,
              color: [[0.22, "#22c55e"], [0.45, "#eab308"], [0.7, "#f97316"], [1, "#ef4444"]],
            },
          },
          pointer: { length: "58%", width: 3, itemStyle: { color: "#f8fafc" } },
          axisTick: { show: false },
          splitLine: { show: false },
          axisLabel: { show: false },
          detail: { valueAnimation: true, fontSize: 16, fontFamily: "JetBrains Mono", color: "#f8fafc", offsetCenter: [0, "58%"] },
          title: { fontSize: 10, color: "#94a3b8", offsetCenter: [0, "86%"] },
          data: [{ value: fwiVal, name: "FWI (capped 100)" }],
        },
        {
          type: "gauge",
          center: ["73%", "58%"],
          radius: "82%",
          min: 0,
          max: 100,
          axisLine: {
            lineStyle: {
              width: 7,
              color: [[0.25, "#22c55e"], [0.5, "#eab308"], [0.75, "#f97316"], [1, "#ef4444"]],
            },
          },
          pointer: { length: "58%", width: 3, itemStyle: { color: "#f8fafc" } },
          axisTick: { show: false },
          splitLine: { show: false },
          axisLabel: { show: false },
          detail: { valueAnimation: true, fontSize: 16, fontFamily: "JetBrains Mono", color: "#f8fafc", offsetCenter: [0, "58%"] },
          title: { fontSize: 10, color: "#94a3b8", offsetCenter: [0, "86%"] },
          data: [{ value: ffwiVal, name: "Fosberg FFWI" }],
        },
      ],
    };
  }, [fwi]);

  // ECharts Option 2: 24h Forecast OR Historical Replay Timeline
  const mainChartOption = useMemo(() => {
    if (replayData) {
      return {
        backgroundColor: "transparent",
        tooltip: { trigger: "axis", backgroundColor: "#0f172a", borderColor: "#24324a", textStyle: { color: "#f1f5f9", fontSize: 11 } },
        legend: { top: 0, textStyle: { color: "#94a3b8", fontSize: 10 } },
        grid: { left: 36, right: 36, top: 28, bottom: 22 },
        xAxis: { type: "category", data: replayData.timeline.map((t: any) => `H${t.hour}`), axisLabel: { color: "#64748b", fontSize: 10 } },
        yAxis: [
          { type: "value", axisLabel: { color: "#ef4444", fontSize: 10 }, splitLine: { lineStyle: { color: "rgba(36,50,74,0.4)" } } },
          { type: "value", axisLabel: { color: "#38bdf8", fontSize: 10 }, splitLine: { show: false } },
        ],
        series: [
          { name: "FWI", type: "line", smooth: true, data: replayData.timeline.map((t: any) => t.fwi), itemStyle: { color: "#ef4444" }, areaStyle: { color: "rgba(239,68,68,0.16)" } },
          { name: "Wind m/s", type: "line", smooth: true, yAxisIndex: 1, data: replayData.timeline.map((t: any) => t.wind_speed_ms), itemStyle: { color: "#38bdf8" } },
          { name: "Flame m", type: "line", smooth: true, yAxisIndex: 1, data: replayData.timeline.map((t: any) => t.flame_length_m), lineStyle: { type: "dashed" }, itemStyle: { color: "#facc15" } },
        ],
      };
    }
    if (liveMode && liveWeather?.outlook_7d?.length) {
      const days = liveWeather.outlook_7d;
      return {
        backgroundColor: "transparent",
        tooltip: { trigger: "axis", backgroundColor: "#0f172a", borderColor: "#24324a", textStyle: { color: "#f1f5f9", fontSize: 11 } },
        legend: { top: 0, textStyle: { color: "#94a3b8", fontSize: 10 } },
        grid: { left: 34, right: 34, top: 28, bottom: 22 },
        xAxis: { type: "category", data: days.map((d: any) => String(d.date).slice(5)), axisLabel: { color: "#64748b", fontSize: 10 } },
        yAxis: [
          { type: "value", axisLabel: { color: "#f97316", fontSize: 10 }, splitLine: { lineStyle: { color: "rgba(36,50,74,0.4)" } } },
          { type: "value", axisLabel: { color: "#ef4444", fontSize: 10 }, splitLine: { show: false } },
        ],
        series: [
          { name: "Max °C", type: "line", smooth: true, data: days.map((d: any) => d.temp_max_c), itemStyle: { color: "#f97316" } },
          { name: "FWI", type: "bar", yAxisIndex: 1, barMaxWidth: 18, data: days.map((d: any) => d.fwi), itemStyle: { color: "rgba(239,68,68,0.65)", borderRadius: [3, 3, 0, 0] } },
        ],
      };
    }
    const conds = forecast?.conditions || [];
    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis", backgroundColor: "#0f172a", borderColor: "#24324a", textStyle: { color: "#f1f5f9", fontSize: 11 } },
      legend: { top: 0, textStyle: { color: "#94a3b8", fontSize: 10 } },
      grid: { left: 34, right: 34, top: 28, bottom: 22 },
      xAxis: { type: "category", data: conds.map((c: any) => `+${c.hour}h`), axisLabel: { color: "#64748b", fontSize: 10 } },
      yAxis: [
        { type: "value", axisLabel: { color: "#f97316", fontSize: 10 }, splitLine: { lineStyle: { color: "rgba(36,50,74,0.4)" } } },
        { type: "value", min: 0, max: 100, axisLabel: { color: "#38bdf8", fontSize: 10 }, splitLine: { show: false } },
      ],
      series: [
        { name: "Temp °C", type: "line", smooth: true, showSymbol: false, data: conds.map((c: any) => c.temperature), itemStyle: { color: "#f97316" }, areaStyle: { color: "rgba(249,115,22,0.14)" } },
        { name: "RH %", type: "line", smooth: true, showSymbol: false, yAxisIndex: 1, data: conds.map((c: any) => c.humidity), itemStyle: { color: "#38bdf8" } },
        { name: "VPD kPa", type: "line", smooth: true, showSymbol: false, data: conds.map((c: any) => c.vpd_kpa), lineStyle: { type: "dashed" }, itemStyle: { color: "#ef4444" } },
      ],
    };
  }, [forecast, replayData, liveMode, liveWeather]);

  // ECharts Option 3: Downwind Terrain Elevation Cross-Section
  const terrainOption = useMemo(() => ({
    backgroundColor: "transparent",
    tooltip: { trigger: "axis", backgroundColor: "#0f172a", borderColor: "#24324a", textStyle: { color: "#f1f5f9", fontSize: 11 } },
    grid: { left: 42, right: 12, top: 14, bottom: 22 },
    xAxis: {
      type: "category",
      data: elevProfile.map((p) => `${p.distance_km}km`),
      axisLabel: { color: "#64748b", fontSize: 9 },
    },
    yAxis: {
      type: "value",
      axisLabel: { color: "#94a3b8", fontSize: 9, formatter: "{value}m" },
      splitLine: { lineStyle: { color: "rgba(36,50,74,0.4)" } },
    },
    series: [
      {
        name: "Elevation (m)",
        type: "line",
        smooth: true,
        showSymbol: false,
        data: elevProfile.map((p) => p.elevation_m),
        itemStyle: { color: "#22c55e" },
        areaStyle: { color: "rgba(34,197,94,0.18)" },
      },
    ],
  }), [elevProfile]);

  const handleJump = (t: JumpTarget) => {
    setActiveTab("observatory");
    if (t.replayId) {
      handleReplayChange(t.replayId);
    } else {
      setReplayId("");
      setReplayData(null);
      setLat(t.lat);
      setLon(t.lon);
      setMapZoom(9.5);
    }
  };

  const handleBacktestFireClick = (fire: BacktestFire) => {
    setActiveTab("observatory");
    setReplayId("");
    setReplayData(null);
    setMapZoom(9.5);
    if (fire.id === "camp_fire_2018") { handleReplayChange("camp_fire_2018"); return; }
    if (fire.id === "woolsey_fire_2018") { handleReplayChange("woolsey_fire_2018"); return; }
  };

  const handleExportGeoJson = () => {
    const fc = {
      type: "FeatureCollection",
      features: fireGeoJsonLayers.map((l) => l.data).filter(Boolean),
    };
    downloadJson(fc, `california-fire-perimeter-${liveMode ? "live" : scenario}-${lat.toFixed(2)}_${lon.toFixed(2)}.geojson`);
  };

  const predictedAcresDisplay = useMemo(() => {
    if (!spreadData) return "—";
    if (spreadMode === "mc") return `${spreadData.burned_area_acres_stats?.p50_median?.toLocaleString() ?? "—"} ac`;
    if (spreadMode === "2d") {
      const iso = spreadData.isochrones?.[timelapseIdx];
      return `${(iso?.burned_acres ?? spreadData.burned_area_acres)?.toLocaleString() ?? "—"} ac`;
    }
    return `${spreadData.spread_area_acres?.toLocaleString() ?? "—"} ac`;
  }, [spreadData, spreadMode, timelapseIdx]);

  const displayedTemp = liveMode && liveWeather?.current ? liveWeather.current.temperature : fwi?.simulated_weather?.temperature_c;
  const displayedRh = liveMode && liveWeather?.current ? liveWeather.current.humidity : fwi?.simulated_weather?.humidity_pct;
  const displayedWind = liveMode && liveWeather?.current ? liveWeather.current.wind_speed : fwi?.simulated_weather?.wind_speed_ms;
  const displayedWindDir = liveMode && liveWeather?.current ? liveWeather.current.wind_direction : fwi?.simulated_weather?.wind_direction_deg;
  const displayedRedFlag = liveMode && liveWeather?.current ? liveWeather.current.red_flag_warning : fwi?.fire_indices?.red_flag_warning;

  return (
    <div className="min-h-screen bg-background text-foreground flex flex-col">
      {/* Top Navigation Bar */}
      <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-border bg-card/95 px-4 py-2.5 backdrop-blur-md">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500/15 text-sky-400 border border-sky-500/30">
            <Flame className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold tracking-tight text-foreground">
                California Climate &amp; Wildfire Observatory
              </h1>
              {kernelInfo && (
                <span
                  className="hidden sm:inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-300"
                  title={`Physics kernel: ${kernelInfo.engine} (${kernelInfo.rayon_threads} threads)`}
                >
                  <Cpu className="h-2.5 w-2.5" />
                  {kernelInfo.engine?.startsWith("rust") ? "Rust PyO3" : "Python"} · 16-dir
                  {spreadData?.compute_time_ms != null ? ` · ${spreadData.compute_time_ms}ms` : ""}
                </span>
              )}
            </div>
            <p className="text-[11px] text-muted-foreground">
              Rothermel Dead+Live • Van Wagner Crown Fire + 2D Spotting • 32-Fire Backtest
            </p>
          </div>
        </div>

        {/* Workspace Tabs */}
        <nav className="flex items-center gap-1 rounded-lg border border-border bg-background/70 p-1">
          {[
            { id: "observatory", label: "Live Observatory", icon: MapIcon },
            { id: "backtest", label: "32-Fire Backtest", icon: BarChart3 },
            { id: "cluster", label: "Homelab & Live Feeds", icon: Server },
          ].map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as ActiveTab)}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === tab.id
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <Icon className="h-3.5 w-3.5" /> {tab.label}
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <Button
            variant={liveMode ? "default" : "outline"}
            onClick={() => {
              setReplayId("");
              setReplayData(null);
              setLiveMode((v) => !v);
            }}
            title="Toggle Live Real-Time California Mode (Open-Meteo + CAL FIRE + Air Quality)"
          >
            <Radio className={`h-3.5 w-3.5 ${liveMode ? "animate-pulse" : ""}`} />
            {liveMode ? "Live CA: ON" : "Live CA"}
          </Button>
          <Button variant="secondary" onClick={() => setPaletteOpen(true)}>
            <Search className="h-3.5 w-3.5" /> Jump <kbd className="ml-1 rounded bg-background px-1 font-mono text-[10px]">⌘K</kbd>
          </Button>
          <Button variant="outline" onClick={handleExportGeoJson} title="Export Fire Perimeter GeoJSON">
            <Download className="h-3.5 w-3.5" /> GeoJSON
          </Button>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 p-3.5">
        {activeTab === "observatory" && (
          <div className="space-y-3">
            {/* Compact Control Strip */}
            <div className="flex flex-wrap items-center gap-2.5 rounded-lg border border-border bg-card px-3.5 py-2">
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-semibold uppercase text-muted-foreground">Scenario</span>
                <Select
                  value={scenario}
                  disabled={liveMode}
                  onChange={(e) => setScenario(e.target.value)}
                >
                  <option value="baseline">Baseline (1991–2020)</option>
                  <option value="santa_ana">Santa Ana Wind Event</option>
                  <option value="diablo_wind">Diablo Wind Event</option>
                  <option value="heat_dome">Summer Heat Dome</option>
                  <option value="atmospheric_river">Atmospheric River (AR4)</option>
                  <option value="marine_layer">Coastal Marine Layer</option>
                  <option value="ssp2_45_2050">CMIP6 SSP2-4.5 (2050)</option>
                  <option value="ssp5_85_2100">CMIP6 SSP5-8.5 (2100)</option>
                </Select>
              </div>

              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-semibold uppercase text-muted-foreground">Month</span>
                <Select value={month} disabled={liveMode} onChange={(e) => setMonth(Number(e.target.value))}>
                  <option value={1}>Jan</option>
                  <option value={4}>Apr</option>
                  <option value={7}>Jul</option>
                  <option value={10}>Oct (Peak)</option>
                </Select>
              </div>

              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-semibold uppercase text-muted-foreground">Heatmap</span>
                <Select value={heatmapMetric} onChange={(e) => setHeatmapMetric(e.target.value as HeatmapMetric)}>
                  <option value="temperature_c">Temperature (°C)</option>
                  <option value="vpd_kpa">VPD (kPa)</option>
                  <option value="humidity_pct">Humidity (%)</option>
                  <option value="off">Hidden</option>
                </Select>
              </div>

              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-semibold uppercase text-muted-foreground">Fire Model</span>
                <Select value={spreadMode} onChange={(e) => { setPlaying(false); setSpreadMode(e.target.value as SpreadMode); }}>
                  <option value="mc">Monte Carlo (48× Rayon)</option>
                  <option value="2d">2D Terrain + Spotting</option>
                  <option value="elliptical">Elliptical Rothermel</option>
                </Select>
              </div>

              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-semibold uppercase text-muted-foreground">Replay</span>
                <Select value={replayId} onChange={(e) => handleReplayChange(e.target.value)}>
                  <option value="">Live / Scenario</option>
                  <option value="camp_fire_2018">2018 Camp Fire</option>
                  <option value="woolsey_fire_2018">2018 Woolsey Fire</option>
                  <option value="august_complex_2020">2020 August Complex</option>
                  <option value="atmospheric_river_2023">2023 Atmospheric River</option>
                </Select>
              </div>

              {spreadMode === "2d" && spreadData?.isochrones?.length > 1 && (
                <div className="ml-auto flex items-center gap-2 rounded-md border border-border bg-background/70 px-2.5 py-1">
                  <Button size="sm" variant="secondary" onClick={() => setPlaying((p) => !p)}>
                    {playing ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
                    {playing ? "Pause" : "Play"}
                  </Button>
                  <input
                    type="range"
                    min={0}
                    max={spreadData.isochrones.length - 1}
                    value={timelapseIdx}
                    onChange={(e) => { setPlaying(false); setTimelapseIdx(Number(e.target.value)); }}
                    className="w-24 accent-sky-400"
                  />
                  <span className="font-mono text-[11px] text-sky-300">
                    {spreadData.isochrones[timelapseIdx]?.hour}h
                  </span>
                </div>
              )}

              {spreadMode !== "2d" && (
                <div className="ml-auto flex items-center gap-2">
                  <span className="text-[10px] font-semibold uppercase text-muted-foreground">Duration</span>
                  <input
                    type="range"
                    min={1}
                    max={12}
                    value={hours}
                    onChange={(e) => setHours(Number(e.target.value))}
                    className="w-20 accent-sky-400"
                  />
                  <span className="font-mono text-xs text-sky-300">{hours}h</span>
                </div>
              )}
            </div>

            {/* Red Flag Banner */}
            {displayedRedFlag && (
              <div className="flex items-center justify-between rounded-lg border border-red-500/60 bg-red-950/90 px-4 py-2 text-xs font-semibold text-red-100">
                <span className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-red-400" />
                  RED FLAG WARNING ACTIVE — Critical NWS California Fire Weather Thresholds Exceeded
                </span>
                <span className="font-mono text-[11px] text-red-200">
                  RH {displayedRh}% • Wind {displayedWind} m/s • VPD {fwi?.simulated_weather?.vpd_kpa ?? "—"} kPa
                </span>
              </div>
            )}

            {/* Map-First Workspace + Right Inspector Drawer */}
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
              <div className="h-[660px] lg:col-span-7 xl:col-span-8">
                <ObservatoryMap
                  lat={lat}
                  lon={lon}
                  zoom={mapZoom}
                  stations={stations}
                  snapshotPoints={snapshot}
                  heatmapMetric={heatmapMetric}
                  windSpeedMs={displayedWind || 5}
                  windDirDeg={displayedWindDir || 270}
                  fireGeoJsonLayers={fireGeoJsonLayers}
                  spotFires={spreadMode === "2d" ? spreadData?.spot_fires || [] : []}
                  calfireIncidents={calfireIncidents}
                  monitoredAddresses={monitoredAddresses}
                  onMapClick={(newLat, newLon) => {
                    setReplayId("");
                    setReplayData(null);
                    setMapZoom(undefined);
                    setLat(newLat);
                    setLon(newLon);
                  }}
                />
              </div>

              {/* Right Inspector */}
              <div className="flex flex-col gap-3 lg:col-span-5 xl:col-span-4">
                {/* Summary KPI + ECharts Radial Gauges + Live Air Quality */}
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-1.5">
                      <Activity className="h-3.5 w-3.5 text-sky-400" />
                      {diag?.location?.climate_zone?.replaceAll("_", " ") || "California"} ({lat.toFixed(2)}, {lon.toFixed(2)})
                    </CardTitle>
                    {fwi && (
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${riskBadgeClass(fwi.risk_level)}`}>
                        {fwi.risk_level} {(fwi.risk_score * 100).toFixed(0)}%
                      </span>
                    )}
                  </CardHeader>
                  <CardContent className="p-2.5">
                    <EChart option={gaugeOption} className="h-32 w-full" />
                    <div className="mt-1 grid grid-cols-3 gap-1.5 font-mono text-[11px]">
                      <div className="rounded bg-background/70 p-2">
                        <div className="text-[9px] uppercase text-muted-foreground">Temp / RH</div>
                        <div className="font-semibold text-foreground">
                          {displayedTemp ?? "—"}° / {displayedRh ?? "—"}%
                        </div>
                      </div>
                      <div className="rounded bg-background/70 p-2">
                        <div className="text-[9px] uppercase text-muted-foreground">Burn Area</div>
                        <div className="font-semibold text-orange-400">{predictedAcresDisplay}</div>
                      </div>
                      <div className="rounded bg-background/70 p-2">
                        <div className="text-[9px] uppercase text-muted-foreground">Elev / Slope</div>
                        <div className="font-semibold text-foreground">
                          {diag?.location?.elevation_m ?? "—"}m / {diag?.location?.slope_deg ?? "—"}°
                        </div>
                      </div>
                    </div>

                    {/* Live Smoke & Air Quality + Spotting Strip */}
                    <div className="mt-1.5 flex items-center justify-between rounded bg-background/70 px-2.5 py-1.5 font-mono text-[10px] text-muted-foreground">
                      <span className="flex items-center gap-1.5">
                        <Wind className="h-3 w-3 text-sky-400" />
                        US AQI <b className="text-foreground">{airQuality?.us_aqi ?? "—"}</b> ({airQuality?.category ?? "Good"}) • PM2.5 <b className="text-foreground">{airQuality?.pm2_5_ug_m3 ?? "—"}</b> µg/m³
                      </span>
                      {spreadMode === "2d" && (spreadData?.spot_fires?.length ?? 0) > 0 && (
                        <span className="text-amber-400 font-semibold">
                          {spreadData.spot_fires.length} spot jumps
                        </span>
                      )}
                    </div>
                  </CardContent>
                </Card>

                {/* Forecast / Replay / Live 7-Day Fire Outlook Chart */}
                <Card>
                  <CardHeader>
                    <CardTitle>
                      {replayData
                        ? `Replay: ${replayData.name}`
                        : liveMode
                        ? "7-Day Live Fire Danger Outlook"
                        : "24-Hour Atmospheric Forecast"}
                    </CardTitle>
                    <Badge variant={liveMode ? "default" : "secondary"}>
                      {replayData ? "Historical" : liveMode ? liveWeather?.status || "Live" : scenario}
                    </Badge>
                  </CardHeader>
                  <CardContent className="p-2.5">
                    <EChart option={mainChartOption} className="h-40 w-full" />
                  </CardContent>
                </Card>

                {/* Downwind Terrain Elevation Cross-Section */}
                <Card>
                  <CardHeader>
                    <CardTitle>Downwind Terrain Profile (12 km)</CardTitle>
                    <span className="font-mono text-[10px] text-muted-foreground">
                      Bearing {displayedWindDir != null ? `${((displayedWindDir + 180) % 360).toFixed(0)}°` : "—"}
                    </span>
                  </CardHeader>
                  <CardContent className="p-2.5">
                    <EChart option={terrainOption} className="h-28 w-full" />
                  </CardContent>
                </Card>

                {/* Scenario Comparison */}
                <Card>
                  <CardHeader>
                    <CardTitle>Scenario Comparison (Baseline vs CMIP6)</CardTitle>
                  </CardHeader>
                  <CardContent className="p-0">
                    <table className="w-full text-left text-[11px]">
                      <thead className="border-b border-border text-[9px] uppercase text-muted-foreground">
                        <tr>
                          <th className="px-3 py-1.5">Scenario</th>
                          <th className="px-2 py-1.5">Temp</th>
                          <th className="px-2 py-1.5">RH</th>
                          <th className="px-2 py-1.5 text-right">FWI</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40 font-mono">
                        {comparisons.map((c) => (
                          <tr
                            key={c.scenario}
                            className={c.scenario === scenario && !liveMode ? "bg-sky-500/10 font-semibold text-foreground" : "text-muted-foreground"}
                          >
                            <td className="px-3 py-1 font-sans">{c.label}</td>
                            <td className="px-2 py-1">{c.temperature_c}°C</td>
                            <td className="px-2 py-1">{c.humidity_pct}%</td>
                            <td className="px-2 py-1 text-right text-orange-300">{c.fwi}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </CardContent>
                </Card>
              </div>
            </div>
          </div>
        )}

        {activeTab === "backtest" && (
          <BacktestView
            data={backtestData}
            loading={backtestLoading}
            onSelectFire={handleBacktestFireClick}
          />
        )}

        {activeTab === "cluster" && (
          <ClusterView
            onMonitorsChanged={setMonitoredAddresses}
            onJumpToMonitor={(m) => {
              setActiveTab("observatory");
              setReplayId("");
              setReplayData(null);
              setLat(m.latitude);
              setLon(m.longitude);
              setMapZoom(9.2);
            }}
          />
        )}
      </main>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        stations={stations}
        onSelect={handleJump}
      />
    </div>
  );
}

import { useEffect, useState } from "react";
import { Bell, CheckCircle2, Cpu, MapPin, Plus, Radio, RefreshCw, ShieldAlert, Trash2 } from "lucide-react";
import { api, getJson, MonitoredAddress } from "@/lib/api";
import { useQuery } from "@tanstack/react-query";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Select } from "@/components/ui/primitives";

const riskOptions = ["low", "moderate", "high", "very_high", "extreme"].map((tier) => (
  <option key={tier} value={tier}>
    {tier.replace("_", " ")}
  </option>
));
const feedNames = {
  weather: "Open-Meteo weather",
  air_quality: "Open-Meteo AQI",
  nws: "NWS",
  calfire: "CAL FIRE",
  nifc: "NIFC",
};

function formatTime(iso: string) {
  return new Date(iso).toLocaleString("en-US", {
    timeZone: "America/Los_Angeles",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

interface ClusterViewProps {
  onMonitorsChanged?: (monitors: MonitoredAddress[]) => void;
  onJumpToMonitor?: (m: MonitoredAddress) => void;
  onOutlook?: (m: MonitoredAddress) => void;
  point?: { lat: number; lon: number };
}

export function ClusterView({ onMonitorsChanged, onJumpToMonitor, onOutlook, point }: ClusterViewProps) {
  const heartbeat = useQuery({
    queryKey: ["home-watch"],
    queryFn: ({ signal }) =>
      getJson<{
        status: string;
        last_check: string | null;
        evaluated: number;
        incomplete: number;
        suppressed: number;
        delivered: number;
        failed: number;
        notifications: boolean;
      }>("/api/v1/monitors/watch", signal),
    refetchInterval: 60000,
    staleTime: 15000,
  });
  const watch = heartbeat.isError ? undefined : heartbeat.data;
  const [modelInfo, setModelInfo] = useState<any>(null);
  const [alerts, setAlerts] = useState<any>(null);
  const [wildfires, setWildfires] = useState<any>(null);
  const [alertHist, setAlertHist] = useState<any[]>([]);
  const [channels, setChannels] = useState<any[]>([]);
  const [monitors, setMonitors] = useState<MonitoredAddress[]>([]);
  const [evalResults, setEvalResults] = useState<Record<number, any>>({});
  const [testMsg, setTestMsg] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  // New monitored address form (defaults match incident-specific recommendations)
  const [label, setLabel] = useState("");
  const [address, setAddress] = useState("");
  const [manual, setManual] = useState(false);
  const [latitude, setLatitude] = useState(String(point?.lat ?? ""));
  const [longitude, setLongitude] = useState(String(point?.lon ?? ""));
  const [wfRadius, setWfRadius] = useState(25);
  const [minRisk, setMinRisk] = useState("very_high");
  const [aqiThresh, setAqiThresh] = useState(100);
  const [formErr, setFormErr] = useState("");
  const [saving, setSaving] = useState(false);

  async function refresh() {
    void heartbeat.refetch();
    setLoading(true);
    setError("");
    try {
      const [mi, al, wf, ah, mons, ch] = await Promise.all([
        api.modelInfo(),
        api.liveAlerts().catch(() => ({ status: "unavailable" })),
        api.liveWildfires().catch(() => ({ status: "unavailable" })),
        api.alertHistory(),
        api.monitors(),
        api.alertChannels().catch(() => ({ channels: [] })),
      ]);
      setModelInfo(mi);
      setAlerts(al);
      setWildfires(wf);
      setAlertHist(ah.alerts || []);
      setChannels(ch.channels || []);
      const list = mons.monitors || [];
      setMonitors(list);
      onMonitorsChanged?.(list);
    } catch {
      setAlerts({ status: "unavailable" });
      setWildfires({ status: "unavailable" });
      setError("Refresh failed. Saved locations and history may be out of date.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function handleTestWebhook() {
    const res = await api.sendTestAlert();
    setTestMsg(`Status: ${res.status} (${new Date().toLocaleTimeString()})`);
    const ah = await api.alertHistory();
    setAlertHist(ah.alerts || []);
  }

  async function handleAddMonitor(e: React.FormEvent) {
    e.preventDefault();
    setFormErr("");
    if (!label.trim() || (manual ? !latitude || !longitude : !address.trim())) {
      setFormErr("Enter a location label and either both coordinates or an address.");
      return;
    }
    setSaving(true);
    try {
      await api.createMonitor({
        label: label.trim(),
        ...(manual
          ? { latitude: Number(latitude), longitude: Number(longitude) }
          : { address: address.trim() }),
        wildfire_radius_miles: wfRadius,
        min_fire_risk: minRisk,
        aqi_threshold: aqiThresh,
      });
      setLabel("");
      setAddress("");
      await refresh();
    } catch (err: any) {
      setFormErr("Could not save the location. Check its range or enter California coordinates directly.");
    } finally {
      setSaving(false);
    }
  }

  async function handleUpdate(m: MonitoredAddress, field: keyof MonitoredAddress, value: number | string) {
    if (m[field] === value) return;
    try {
      await api.updateMonitor(m.id, { [field]: value });
      setEvalResults((prev) => ({ ...prev, [m.id]: null }));
      await refresh();
    } catch {
      setError("Could not save the threshold. Check its range and try again.");
    }
  }

  async function handleToggleEnabled(m: MonitoredAddress) {
    await api.updateMonitor(m.id, { enabled: !m.enabled });
    await refresh();
  }

  async function handleDeleteMonitor(id: number) {
    await api.deleteMonitor(id);
    await refresh();
  }

  async function handleEvaluate(id: number, sendNotifications = false) {
    setEvalResults((prev) => ({ ...prev, [id]: { status: "checking" } }));
    try {
      const res = await api.evaluateMonitor(id, sendNotifications);
      setEvalResults((prev) => ({ ...prev, [id]: res }));
      if (sendNotifications) {
        api
          .alertHistory()
          .then((ah) => setAlertHist(ah.alerts || []))
          .catch(() => setError("Could not refresh notification history."));
      }
    } catch {
      setEvalResults((prev) => ({ ...prev, [id]: { status: "unavailable" } }));
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-foreground">Location alerts and data feeds</h2>
          <p className="text-xs text-muted-foreground">
            Check nearby wildfires, modeled fire danger, air quality and official NWS alerts for a California
            location.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={handleTestWebhook}>
            <Bell className="h-3.5 w-3.5" /> Send Test Webhook
          </Button>
          <Button onClick={refresh} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh Feeds
          </Button>
        </div>
      </div>

      {error && (
        <p role="alert" className="text-sm text-amber-300">
          {error}
        </p>
      )}
      {testMsg && (
        <div className="rounded-md border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">
          {testMsg}
        </div>
      )}

      <div
        className="rounded-md border border-border bg-card p-3 text-xs text-muted-foreground"
        role="status"
      >
        <strong className="text-foreground">Home watch · </strong>
        {!watch ? (
          heartbeat.isPending ? (
            "Checking…"
          ) : (
            "Status unavailable"
          )
        ) : !watch.last_check ? (
          "No polling checks recorded. Use Check Threats for a manual check or start the optional watch service."
        ) : (
          <>
            <span className={watch.status === "stale" ? "text-amber-300" : "text-foreground"}>
              {watch.status === "stale"
                ? "Last check overdue"
                : watch.status === "recent"
                  ? "Recent polling check"
                  : "One-time check"}
            </span>{" "}
            · {formatTime(watch.last_check)} · {watch.evaluated} locations · {watch.incomplete} incomplete
            {watch.notifications
              ? " · " +
                watch.delivered +
                " delivered · " +
                watch.suppressed +
                " withheld · " +
                watch.failed +
                " failed"
              : " · delivery off"}
          </>
        )}
      </div>
      {/* Notification Channels & Smart-Home Integrations */}
      <Card>
        <CardHeader className="flex-wrap gap-2">
          <CardTitle className="flex items-center gap-1.5">
            <Bell className="h-3.5 w-3.5 text-sky-400" />
            Notification Channels &amp; Smart-Home Integrations
          </CardTitle>
          <Badge variant="secondary">Configure via .env or Homebridge</Badge>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-2 p-3">
          {channels.map((ch) => (
            <div
              key={ch.id}
              className={`flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs ${
                ch.configured
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : "border-border/70 bg-background/50 text-muted-foreground"
              }`}
            >
              <span className={`h-2 w-2 rounded-full ${ch.configured ? "bg-emerald-400" : "bg-slate-600"}`} />
              <span className="font-medium">{ch.name}</span>
              <span className="font-mono text-xs">{ch.configured ? "Active" : "Not set"}</span>
            </div>
          ))}
          <div className="flex items-center gap-2 rounded-md border border-sky-500/30 bg-sky-500/10 px-2.5 py-1.5 text-xs text-sky-200">
            <span className="h-2 w-2 rounded-full bg-sky-400" />
            <span className="font-medium">Apple HomeKit (Homebridge Plugin)</span>
            <span className="font-mono text-xs">Optional</span>
          </div>
        </CardContent>
      </Card>

      {/* Monitored Addresses & Alert Ranges Card */}
      <Card>
        <CardHeader className="flex-wrap gap-2">
          <CardTitle className="flex items-center gap-1.5">
            <MapPin className="h-3.5 w-3.5 text-emerald-400" />
            Monitored Alert Addresses ({monitors.length})
          </CardTitle>
          <span className="text-xs text-muted-foreground">
            {manual
              ? "No geocoder is used. Point checks send coordinates to weather providers."
              : "Addresses are sent to OpenStreetMap for geocoding."}
          </span>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-xs text-muted-foreground">
            The radius applies to wildfire reports. NWS warnings, AQI and modeled fire danger are checked at
            the address.
          </p>
          <form
            onSubmit={handleAddMonitor}
            className="grid grid-cols-1 gap-3 rounded-md border border-border/70 bg-background/60 p-3 md:grid-cols-12"
          >
            <div className="md:col-span-12 flex flex-wrap gap-3 text-xs">
              <label className="flex items-center gap-2">
                <input type="radio" name="entry" checked={!manual} onChange={() => setManual(false)} />{" "}
                Address or city
              </label>
              <label className="flex items-center gap-2">
                <input type="radio" name="entry" checked={manual} onChange={() => setManual(true)} />{" "}
                Coordinates
              </label>
            </div>
            <div className="md:col-span-3">
              <label
                htmlFor="monitor-label"
                className="block text-xs font-semibold uppercase text-muted-foreground mb-1"
              >
                Location Label
              </label>
              <input
                id="monitor-label"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="Home, Tahoe Cabin..."
                className="w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-sky-500"
              />
            </div>
            {manual ? (
              <div className="md:col-span-5 grid grid-cols-2 gap-2 text-xs">
                <label>
                  Latitude
                  <input
                    className="block w-full mt-1 rounded border border-border bg-card p-2"
                    type="number"
                    step="any"
                    min={32}
                    max={42.5}
                    value={latitude}
                    required
                    onChange={(e) => setLatitude(e.target.value)}
                  />
                </label>
                <label>
                  Longitude
                  <input
                    className="block w-full mt-1 rounded border border-border bg-card p-2"
                    type="number"
                    step="any"
                    min={-125}
                    max={-113.5}
                    value={longitude}
                    required
                    onChange={(e) => setLongitude(e.target.value)}
                  />
                </label>
              </div>
            ) : (
              <div className="md:col-span-5">
                <label
                  htmlFor="monitor-address"
                  className="block text-xs font-semibold uppercase text-muted-foreground mb-1"
                >
                  California Street Address, City, or ZIP
                </label>
                <input
                  id="monitor-address"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  placeholder="e.g. Malibu, CA or 123 Main St, Paradise, CA"
                  className="w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-sky-500"
                />
              </div>
            )}
            <div className="md:col-span-4 flex items-end">
              <Button type="submit" disabled={saving} className="w-full">
                <Plus className="h-3.5 w-3.5" />{" "}
                {saving ? "Saving…" : manual ? "Save Coordinates" : "Add Monitored Address"}
              </Button>
            </div>

            {/* Incident-Specific Alert Radius Preferences */}
            <div className="md:col-span-12 grid grid-cols-1 gap-4 pt-1 sm:grid-cols-3">
              <div>
                <label
                  htmlFor="monitor-wfRadius"
                  className="flex justify-between text-xs text-muted-foreground"
                >
                  <span>Wildfire Range</span>
                  <span className="font-mono text-orange-300">{wfRadius} mi</span>
                </label>
                <input
                  id="monitor-wfRadius"
                  type="range"
                  min={1}
                  max={100}
                  value={wfRadius}
                  onChange={(e) => setWfRadius(Number(e.target.value))}
                  className="w-full accent-orange-400"
                />
              </div>
              <label className="flex flex-col gap-2 text-xs text-muted-foreground">
                Minimum modeled fire danger
                <Select value={minRisk} onChange={(e) => setMinRisk(e.target.value)}>
                  {riskOptions}
                </Select>
              </label>
              <div>
                <label
                  htmlFor="monitor-aqiThresh"
                  className="flex justify-between text-xs text-muted-foreground"
                >
                  <span>US AQI Trigger</span>
                  <span className="font-mono text-amber-300">≥ {aqiThresh}</span>
                </label>
                <input
                  id="monitor-aqiThresh"
                  type="range"
                  min={50}
                  max={250}
                  step={10}
                  value={aqiThresh}
                  onChange={(e) => setAqiThresh(Number(e.target.value))}
                  className="w-full accent-amber-400"
                />
              </div>
            </div>

            {formErr && <div className="md:col-span-12 text-xs text-red-400">{formErr}</div>}
          </form>

          {/* Saved Monitored Addresses List */}
          {monitors.length === 0 ? (
            <div className="rounded-md border border-dashed border-border py-5 text-center text-xs text-muted-foreground">
              No monitored addresses configured yet. Add an address above to display its alert radius on the
              map and trigger proximity notifications.
            </div>
          ) : (
            <div className="space-y-2">
              {monitors.map((m) => {
                const ev = evalResults[m.id];
                return (
                  <div
                    key={m.id}
                    className="rounded-md border border-border/80 bg-background/50 p-3 space-y-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-semibold text-foreground">{m.label}</span>
                          <Badge variant={m.enabled ? "default" : "secondary"}>
                            {m.enabled ? "Active" : "Paused"}
                          </Badge>
                          {ev && (
                            <Badge variant={ev.status === "alert" ? "destructive" : "secondary"}>
                              {ev.status === "alert" ? (
                                <span className="flex items-center gap-1">
                                  <ShieldAlert className="h-3 w-3" /> {ev.triggered_count} Alert(s)
                                </span>
                              ) : ev.status === "clear" && ev.coverage_complete ? (
                                <span className="flex items-center gap-1">
                                  <CheckCircle2 className="h-3 w-3 text-emerald-400" /> No alerts at last
                                  check
                                </span>
                              ) : (
                                <span className="text-amber-300">
                                  {ev.status === "checking"
                                    ? "Checking"
                                    : ev.status === "partial"
                                      ? "Partial coverage"
                                      : "Data unavailable"}
                                </span>
                              )}
                            </Badge>
                          )}
                        </div>
                        <div className="text-xs text-muted-foreground">
                          {m.address}{" "}
                          <span className="font-mono">
                            ({m.latitude.toFixed(4)}, {m.longitude.toFixed(4)})
                          </span>
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {onOutlook && (
                          <Button size="sm" variant="outline" onClick={() => onOutlook(m)}>
                            Local Outlook
                          </Button>
                        )}
                        {onJumpToMonitor && (
                          <Button size="sm" variant="outline" onClick={() => onJumpToMonitor(m)}>
                            View on Map
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="secondary"
                          disabled={ev?.status === "checking"}
                          onClick={() => handleEvaluate(m.id, false)}
                        >
                          Check Threats
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={ev?.status === "checking"}
                          onClick={() => handleEvaluate(m.id, true)}
                        >
                          Check &amp; Notify
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => handleToggleEnabled(m)}>
                          {m.enabled ? "Pause" : "Resume"}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => handleDeleteMonitor(m.id)}
                          title="Delete address"
                          aria-label={`Delete ${m.label}`}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-red-400" />
                        </Button>
                      </div>
                    </div>

                    {/* Inline editable ranges */}
                    <fieldset
                      disabled={ev?.status === "checking"}
                      className="flex flex-wrap items-center gap-4 font-mono text-xs text-muted-foreground"
                    >
                      <label className="flex items-center gap-1.5">
                        Wildfire:
                        <input
                          type="number"
                          min={1}
                          max={200}
                          defaultValue={m.wildfire_radius_miles}
                          onBlur={(e) => handleUpdate(m, "wildfire_radius_miles", Number(e.target.value))}
                          className="w-14 rounded border border-border bg-card px-1.5 py-0.5 text-orange-300"
                        />
                        mi
                      </label>
                      <label className="flex items-center gap-1.5">
                        Minimum danger
                        <Select
                          value={m.min_fire_risk}
                          onChange={(e) => handleUpdate(m, "min_fire_risk", e.target.value)}
                        >
                          {riskOptions}
                        </Select>
                      </label>
                      <label className="flex items-center gap-1.5">
                        AQI ≥
                        <input
                          type="number"
                          min={25}
                          max={350}
                          defaultValue={m.aqi_threshold}
                          onBlur={(e) => handleUpdate(m, "aqi_threshold", Number(e.target.value))}
                          className="w-14 rounded border border-border bg-card px-1.5 py-0.5 text-amber-300"
                        />
                      </label>
                    </fieldset>

                    {ev && (
                      <div
                        role="status"
                        className="space-y-2 rounded bg-card/80 p-3 text-xs text-muted-foreground"
                      >
                        {ev.status === "checking" ? (
                          <div>Checking feeds…</div>
                        ) : (
                          <>
                            <div>
                              {ev.evaluated_at
                                ? `Last check ${formatTime(ev.evaluated_at)}`
                                : "Check failed. Try again."}
                            </div>
                            {ev.triggered_alerts?.map((al: any, idx: number) => (
                              <div key={idx} className="text-amber-300">
                                {al.message}{" "}
                                {al.url && (
                                  <a href={al.url} className="underline">
                                    NWS bulletin
                                  </a>
                                )}
                              </div>
                            ))}
                            {ev.feeds && (
                              <>
                                <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-foreground">
                                  <span>
                                    Temp{" "}
                                    {ev.current_weather?.temperature != null
                                      ? `${ev.current_weather.temperature}°C`
                                      : "—"}
                                  </span>
                                  <span>
                                    RH{" "}
                                    {ev.current_weather?.humidity != null
                                      ? `${ev.current_weather.humidity}%`
                                      : "—"}
                                  </span>
                                  <span>FWI {ev.current_weather?.fwi ?? "—"}</span>
                                  <span>
                                    US AQI {ev.air_quality?.us_aqi ?? "—"} {ev.air_quality?.category}
                                  </span>
                                  <span>
                                    Fires in range{" "}
                                    {ev.nearby_wildfires?.length ||
                                      (ev.feeds.calfire?.status === "live" && ev.feeds.nifc?.status === "live"
                                        ? 0
                                        : "—")}
                                  </span>
                                </div>
                                <ul className="flex flex-wrap gap-x-4 gap-y-1">
                                  {Object.entries(feedNames).map(([key, name]) => {
                                    const feed = ev.feeds[key];
                                    const time = feed?.observed_at ?? feed?.fetched_at;
                                    return (
                                      <li
                                        key={key}
                                        className={feed?.status === "live" ? "" : "text-amber-300"}
                                      >
                                        {name} ·{" "}
                                        {feed?.status === "live"
                                          ? feed.observed_at
                                            ? "valid"
                                            : feed.supplemental
                                              ? "backup feed"
                                              : "checked"
                                          : "unavailable"}
                                        {time && <time dateTime={time}> {formatTime(time)}</time>}
                                      </li>
                                    );
                                  })}
                                </ul>
                                {!!ev.older_candidates?.length && (
                                  <p className="text-amber-300">
                                    {ev.older_candidates.length} older or undated candidate reports are
                                    excluded from nearby fire counts.
                                  </p>
                                )}
                                {!!ev.notifications_suppressed?.length && (
                                  <p>
                                    {ev.notifications_suppressed.length} duplicate deliveries were withheld.
                                  </p>
                                )}
                                {ev.notifications_dispatched?.map((s: any, i: number) => (
                                  <p key={i} className={s.delivered ? "" : "text-amber-300"}>
                                    {s.channel} · {s.delivered ? "Delivered" : "Delivery failed"}
                                  </p>
                                ))}
                                {!ev.coverage_complete && (
                                  <p className="text-amber-300">
                                    Coverage is incomplete. This check cannot rule out other hazards.
                                  </p>
                                )}
                              </>
                            )}
                          </>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <Card>
          <CardHeader className="flex-wrap gap-2">
            <CardTitle className="flex items-center gap-1.5">
              <Cpu className="h-3.5 w-3.5" /> ML Fire Ensemble
            </CardTitle>
            <Badge variant="secondary">{modelInfo ? "Synthetic data" : "Unavailable"}</Badge>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="text-muted-foreground">
              {modelInfo?.ensemble || (loading ? "Loading…" : "Model details unavailable")}
            </div>
            {modelInfo?.validation_metrics && (
              <div className="grid grid-cols-2 gap-2 pt-1 font-mono">
                <div className="rounded bg-background/70 p-2">
                  <div className="text-xs text-muted-foreground">Synthetic R²</div>
                  <div className="text-base font-bold text-emerald-400">
                    {modelInfo.validation_metrics.r2}
                  </div>
                </div>
                <div className="rounded bg-background/70 p-2">
                  <div className="text-xs text-muted-foreground">RMSE</div>
                  <div className="text-base font-bold text-sky-300">{modelInfo.validation_metrics.rmse}</div>
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-wrap gap-2">
            <CardTitle className="flex items-center gap-1.5">
              <Radio className="h-3.5 w-3.5" /> NWS alerts (CA)
            </CardTitle>
            <Badge variant={alerts?.red_flag_warnings > 0 ? "destructive" : "secondary"}>
              {alerts?.status || "loading"}
            </Badge>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs">
            {alerts?.fetched_at && (
              <div className="text-muted-foreground">Checked {formatTime(alerts.fetched_at)}</div>
            )}
            <div className="font-mono">
              Total Active: <b>{alerts?.total_alerts ?? "—"}</b> • Red Flag:{" "}
              <b className="text-red-400">{alerts?.red_flag_warnings ?? "—"}</b>
            </div>
            <ul className="max-h-36 space-y-1 overflow-y-auto text-xs text-muted-foreground">
              {(alerts?.alerts || []).slice(0, 6).map((a: any, i: number) => (
                <li key={i}>
                  <a href={a.url} className="text-sky-300 underline">
                    {a.event}
                  </a>{" "}
                  · {a.area_desc} · until {formatTime(a.expires)}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-wrap gap-2">
            <CardTitle>NIFC wildfires (CA)</CardTitle>
            <Badge variant="secondary">{wildfires?.status || "loading"}</Badge>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs">
            {wildfires?.fetched_at && (
              <div className="text-muted-foreground">Checked {formatTime(wildfires.fetched_at)}</div>
            )}
            <div className="font-mono">
              Active Incidents: <b>{wildfires?.active_incidents ?? "—"}</b>
            </div>
            <ul className="max-h-36 space-y-1 overflow-y-auto text-xs text-muted-foreground">
              {(wildfires?.incidents || []).slice(0, 6).map((f: any, i: number) => (
                <li key={i}>
                  • <b>{f.name}</b> ({f.county || "CA"}) —{" "}
                  {f.acres != null ? `${f.acres} ac` : "Area unknown"}
                </li>
              ))}
              {wildfires?.status === "live" && wildfires.active_incidents === 0 && (
                <li>No active WFIGS incidents reported.</li>
              )}
            </ul>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex-wrap gap-2">
          <CardTitle>Persisted Homelab Alert Audit Log ({alertHist.length})</CardTitle>
        </CardHeader>
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border bg-secondary/40 text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3.5 py-2">Time</th>
                <th className="px-3 py-2">Target</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Severity</th>
                <th className="px-3 py-2">Channel</th>
                <th className="px-3 py-2">Message</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {alertHist.slice(0, 15).map((a) => (
                <tr key={a.id}>
                  <td className="px-3.5 py-2 font-mono text-muted-foreground">
                    {a.created_at.slice(0, 19).replace("T", " ")}
                  </td>
                  <td className="px-3 py-2 font-mono font-semibold">{a.station_id}</td>
                  <td className="px-3 py-2">{a.alert_type}</td>
                  <td className="px-3 py-2">
                    <Badge>{a.severity}</Badge>
                  </td>
                  <td className="px-3 py-2 font-mono text-muted-foreground">{a.channel || "—"}</td>
                  <td className="px-3 py-2 text-muted-foreground truncate max-w-md">{a.message}</td>
                </tr>
              ))}
              {alertHist.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-3.5 py-6 text-center text-muted-foreground">
                    No alert events recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

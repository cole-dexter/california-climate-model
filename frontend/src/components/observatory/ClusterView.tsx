import { useEffect, useState } from "react";
import {
  Bell,
  CheckCircle2,
  Cpu,
  MapPin,
  Plus,
  Radio,
  RefreshCw,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { api, MonitoredAddress } from "@/lib/api";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";

interface ClusterViewProps {
  onMonitorsChanged?: (monitors: MonitoredAddress[]) => void;
  onJumpToMonitor?: (m: MonitoredAddress) => void;
}

export function ClusterView({ onMonitorsChanged, onJumpToMonitor }: ClusterViewProps) {
  const [modelInfo, setModelInfo] = useState<any>(null);
  const [alerts, setAlerts] = useState<any>(null);
  const [wildfires, setWildfires] = useState<any>(null);
  const [alertHist, setAlertHist] = useState<any[]>([]);
  const [channels, setChannels] = useState<any[]>([]);
  const [monitors, setMonitors] = useState<MonitoredAddress[]>([]);
  const [evalResults, setEvalResults] = useState<Record<number, any>>({});
  const [testMsg, setTestMsg] = useState<string>("");
  const [loading, setLoading] = useState(false);

  // New monitored address form (defaults match incident-specific recommendations)
  const [label, setLabel] = useState("");
  const [address, setAddress] = useState("");
  const [wfRadius, setWfRadius] = useState(25);
  const [rfRadius, setRfRadius] = useState(35);
  const [smokeRadius, setSmokeRadius] = useState(50);
  const [hfRadius, setHfRadius] = useState(30);
  const [aqiThresh, setAqiThresh] = useState(100);
  const [formErr, setFormErr] = useState("");
  const [saving, setSaving] = useState(false);

  async function refresh() {
    setLoading(true);
    try {
      const [mi, al, wf, ah, mons, ch] = await Promise.all([
        api.modelInfo(),
        api.liveAlerts(),
        api.liveWildfires(),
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
    if (!label.trim() || !address.trim()) {
      setFormErr("Please enter both a label (e.g. Home) and a California address or city.");
      return;
    }
    setSaving(true);
    try {
      await api.createMonitor({
        label: label.trim(),
        address: address.trim(),
        wildfire_radius_miles: wfRadius,
        red_flag_radius_miles: rfRadius,
        smoke_radius_miles: smokeRadius,
        heat_flood_radius_miles: hfRadius,
        aqi_threshold: aqiThresh,
      });
      setLabel("");
      setAddress("");
      await refresh();
    } catch (err: any) {
      setFormErr(err?.message || "Failed to geocode or save address.");
    } finally {
      setSaving(false);
    }
  }

  async function handleUpdateRadius(m: MonitoredAddress, field: string, value: number) {
    await api.updateMonitor(m.id, { [field]: value });
    await refresh();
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
    const res = await api.evaluateMonitor(id, sendNotifications);
    setEvalResults((prev) => ({ ...prev, [id]: res }));
    if (sendNotifications) {
      const ah = await api.alertHistory();
      setAlertHist(ah.alerts || []);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-foreground">
            Monitored Alert Addresses, Homelab Cluster &amp; Live Feeds
          </h2>
          <p className="text-xs text-muted-foreground">
            Monitor custom California addresses with incident-aware radii (Wildfire 25 mi · Red Flag 35 mi · Smoke 50 mi · Heat/Flood 30 mi) via zero-key geocoding &amp; webhooks.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={handleTestWebhook}>
            <Bell className="h-3.5 w-3.5" /> Send Test Webhook
          </Button>
          <Button onClick={refresh} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh Feeds
          </Button>
        </div>
      </div>

      {testMsg && (
        <div className="rounded-md border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">
          {testMsg}
        </div>
      )}

      {/* Notification Channels & Smart-Home Integrations */}
      <Card>
        <CardHeader>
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
              <span
                className={`h-2 w-2 rounded-full ${
                  ch.configured ? "bg-emerald-400" : "bg-slate-600"
                }`}
              />
              <span className="font-medium">{ch.name}</span>
              <span className="font-mono text-[10px]">
                {ch.configured ? "Active" : "Not set"}
              </span>
            </div>
          ))}
          <div className="flex items-center gap-2 rounded-md border border-sky-500/30 bg-sky-500/10 px-2.5 py-1.5 text-xs text-sky-200">
            <span className="h-2 w-2 rounded-full bg-sky-400" />
            <span className="font-medium">Apple HomeKit (Homebridge Plugin)</span>
            <span className="font-mono text-[10px]">Ready</span>
          </div>
        </CardContent>
      </Card>

      {/* Monitored Addresses & Alert Ranges Card */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-1.5">
            <MapPin className="h-3.5 w-3.5 text-emerald-400" />
            Monitored Alert Addresses ({monitors.length})
          </CardTitle>
          <Badge variant="secondary">Zero-Key OpenStreetMap Nominatim Geocoding</Badge>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={handleAddMonitor} className="grid grid-cols-1 gap-3 rounded-md border border-border/70 bg-background/60 p-3 md:grid-cols-12">
            <div className="md:col-span-3">
              <label className="block text-[10px] font-semibold uppercase text-muted-foreground mb-1">
                Location Label
              </label>
              <input
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="Home, Tahoe Cabin..."
                className="w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-sky-500"
              />
            </div>
            <div className="md:col-span-5">
              <label className="block text-[10px] font-semibold uppercase text-muted-foreground mb-1">
                California Street Address, City, or ZIP
              </label>
              <input
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="e.g. Malibu, CA or 123 Main St, Paradise, CA"
                className="w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-sky-500"
              />
            </div>
            <div className="md:col-span-4 flex items-end">
              <Button type="submit" disabled={saving} className="w-full">
                <Plus className="h-3.5 w-3.5" /> {saving ? "Geocoding..." : "Add Monitored Address"}
              </Button>
            </div>

            {/* Incident-Specific Alert Radius Preferences */}
            <div className="md:col-span-12 grid grid-cols-2 gap-3 pt-1 sm:grid-cols-5">
              <div>
                <label className="flex justify-between text-[10px] text-muted-foreground">
                  <span>Wildfire Range</span>
                  <span className="font-mono text-orange-300">{wfRadius} mi</span>
                </label>
                <input
                  type="range"
                  min={1}
                  max={100}
                  value={wfRadius}
                  onChange={(e) => setWfRadius(Number(e.target.value))}
                  className="w-full accent-orange-400"
                />
              </div>
              <div>
                <label className="flex justify-between text-[10px] text-muted-foreground">
                  <span>Red Flag Range</span>
                  <span className="font-mono text-red-300">{rfRadius} mi</span>
                </label>
                <input
                  type="range"
                  min={5}
                  max={120}
                  value={rfRadius}
                  onChange={(e) => setRfRadius(Number(e.target.value))}
                  className="w-full accent-red-400"
                />
              </div>
              <div>
                <label className="flex justify-between text-[10px] text-muted-foreground">
                  <span>Smoke Plume</span>
                  <span className="font-mono text-sky-300">{smokeRadius} mi</span>
                </label>
                <input
                  type="range"
                  min={5}
                  max={150}
                  value={smokeRadius}
                  onChange={(e) => setSmokeRadius(Number(e.target.value))}
                  className="w-full accent-sky-400"
                />
              </div>
              <div>
                <label className="flex justify-between text-[10px] text-muted-foreground">
                  <span>Heat / Flood</span>
                  <span className="font-mono text-emerald-300">{hfRadius} mi</span>
                </label>
                <input
                  type="range"
                  min={5}
                  max={100}
                  value={hfRadius}
                  onChange={(e) => setHfRadius(Number(e.target.value))}
                  className="w-full accent-emerald-400"
                />
              </div>
              <div>
                <label className="flex justify-between text-[10px] text-muted-foreground">
                  <span>US AQI Trigger</span>
                  <span className="font-mono text-amber-300">≥ {aqiThresh}</span>
                </label>
                <input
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

            {formErr && (
              <div className="md:col-span-12 text-xs text-red-400">{formErr}</div>
            )}
          </form>

          {/* Saved Monitored Addresses List */}
          {monitors.length === 0 ? (
            <div className="rounded-md border border-dashed border-border py-5 text-center text-xs text-muted-foreground">
              No monitored addresses configured yet. Add an address above to display its alert radius on the map and trigger proximity notifications.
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
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-semibold text-foreground">{m.label}</span>
                          <Badge variant={m.enabled ? "default" : "secondary"}>
                            {m.enabled ? "Active" : "Paused"}
                          </Badge>
                          {ev && (
                            <Badge variant={ev.status === "alert" ? "destructive" : "secondary"}>
                              {ev.status === "alert" ? (
                                <span className="flex items-center gap-1"><ShieldAlert className="h-3 w-3" /> {ev.triggered_count} Alert(s)</span>
                              ) : (
                                <span className="flex items-center gap-1"><CheckCircle2 className="h-3 w-3 text-emerald-400" /> Clear</span>
                              )}
                            </Badge>
                          )}
                        </div>
                        <div className="text-[11px] text-muted-foreground">
                          {m.address} <span className="font-mono">({m.latitude.toFixed(4)}, {m.longitude.toFixed(4)})</span>
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {onJumpToMonitor && (
                          <Button size="sm" variant="outline" onClick={() => onJumpToMonitor(m)}>
                            View on Map
                          </Button>
                        )}
                        <Button size="sm" variant="secondary" onClick={() => handleEvaluate(m.id, false)}>
                          Check Threats
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => handleEvaluate(m.id, true)}>
                          Check &amp; Notify
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => handleToggleEnabled(m)}>
                          {m.enabled ? "Pause" : "Resume"}
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => handleDeleteMonitor(m.id)} title="Delete address">
                          <Trash2 className="h-3.5 w-3.5 text-red-400" />
                        </Button>
                      </div>
                    </div>

                    {/* Inline editable ranges */}
                    <div className="flex flex-wrap items-center gap-4 font-mono text-[11px] text-muted-foreground">
                      <label className="flex items-center gap-1.5">
                        Wildfire:
                        <input
                          type="number"
                          min={1}
                          max={200}
                          defaultValue={m.wildfire_radius_miles}
                          onBlur={(e) => handleUpdateRadius(m, "wildfire_radius_miles", Number(e.target.value))}
                          className="w-14 rounded border border-border bg-card px-1.5 py-0.5 text-orange-300"
                        />
                        mi
                      </label>
                      <label className="flex items-center gap-1.5">
                        Red Flag:
                        <input
                          type="number"
                          min={5}
                          max={200}
                          defaultValue={m.red_flag_radius_miles}
                          onBlur={(e) => handleUpdateRadius(m, "red_flag_radius_miles", Number(e.target.value))}
                          className="w-14 rounded border border-border bg-card px-1.5 py-0.5 text-red-300"
                        />
                        mi
                      </label>
                      <label className="flex items-center gap-1.5">
                        Smoke:
                        <input
                          type="number"
                          min={5}
                          max={250}
                          defaultValue={m.smoke_radius_miles}
                          onBlur={(e) => handleUpdateRadius(m, "smoke_radius_miles", Number(e.target.value))}
                          className="w-14 rounded border border-border bg-card px-1.5 py-0.5 text-sky-300"
                        />
                        mi
                      </label>
                      <label className="flex items-center gap-1.5">
                        AQI ≥
                        <input
                          type="number"
                          min={25}
                          max={350}
                          defaultValue={m.aqi_threshold}
                          onBlur={(e) => handleUpdateRadius(m, "aqi_threshold", Number(e.target.value))}
                          className="w-14 rounded border border-border bg-card px-1.5 py-0.5 text-amber-300"
                        />
                      </label>
                    </div>

                    {ev && (
                      <div className="rounded bg-card/80 px-2.5 py-1.5 text-[11px] text-muted-foreground space-y-1">
                        <div className="font-mono">
                          Live Weather: <b className="text-foreground">{ev.current_weather?.temperature}°C</b> · RH <b className="text-foreground">{ev.current_weather?.humidity}%</b> · FWI <b className="text-orange-300">{ev.current_weather?.fwi}</b> · US AQI <b className="text-foreground">{ev.air_quality?.us_aqi}</b> ({ev.air_quality?.category}) · Fires in range: <b className="text-red-300">{ev.nearby_wildfires?.length ?? 0}</b>
                        </div>
                        {ev.triggered_alerts?.map((al: any, idx: number) => (
                          <div key={idx} className="text-amber-300">• {al.message}</div>
                        ))}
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
          <CardHeader>
            <CardTitle className="flex items-center gap-1.5"><Cpu className="h-3.5 w-3.5" /> ML Fire Ensemble</CardTitle>
            <Badge variant="default">Active</Badge>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <div className="text-muted-foreground">{modelInfo?.ensemble || "Loading..."}</div>
            {modelInfo?.validation_metrics && (
              <div className="grid grid-cols-2 gap-2 pt-1 font-mono">
                <div className="rounded bg-background/70 p-2">
                  <div className="text-[10px] text-muted-foreground">Held-Out R²</div>
                  <div className="text-base font-bold text-emerald-400">{modelInfo.validation_metrics.r2}</div>
                </div>
                <div className="rounded bg-background/70 p-2">
                  <div className="text-[10px] text-muted-foreground">RMSE</div>
                  <div className="text-base font-bold text-sky-300">{modelInfo.validation_metrics.rmse}</div>
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-1.5"><Radio className="h-3.5 w-3.5" /> Live NWS Alerts (CA)</CardTitle>
            <Badge variant={alerts?.red_flag_warnings > 0 ? "destructive" : "secondary"}>
              {alerts?.status || "loading"}
            </Badge>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs">
            <div className="font-mono">
              Total Active: <b>{alerts?.total_alerts ?? "—"}</b> • Red Flag:{" "}
              <b className="text-red-400">{alerts?.red_flag_warnings ?? "—"}</b>
            </div>
            <ul className="max-h-36 space-y-1 overflow-y-auto text-[11px] text-muted-foreground">
              {(alerts?.alerts || []).slice(0, 6).map((a: any, i: number) => (
                <li key={i} className="truncate">• [{a.severity}] {a.event} — {a.area_desc}</li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Live NIFC Active CA Wildfires</CardTitle>
            <Badge variant="secondary">{wildfires?.status || "loading"}</Badge>
          </CardHeader>
          <CardContent className="space-y-1.5 text-xs">
            <div className="font-mono">Active Incidents: <b>{wildfires?.active_incidents ?? "—"}</b></div>
            <ul className="max-h-36 space-y-1 overflow-y-auto text-[11px] text-muted-foreground">
              {(wildfires?.incidents || []).slice(0, 6).map((f: any, i: number) => (
                <li key={i}>• <b>{f.name}</b> ({f.county || "CA"}) — {f.acres} ac</li>
              ))}
              {wildfires && wildfires.active_incidents === 0 && <li>No active WFIGS incidents reported.</li>}
            </ul>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Persisted Homelab Alert Audit Log ({alertHist.length})</CardTitle>
        </CardHeader>
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border bg-secondary/40 text-[10px] uppercase text-muted-foreground">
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
                  <td className="px-3.5 py-2 font-mono text-muted-foreground">{a.created_at.slice(0, 19).replace("T", " ")}</td>
                  <td className="px-3 py-2 font-mono font-semibold">{a.station_id}</td>
                  <td className="px-3 py-2">{a.alert_type}</td>
                  <td className="px-3 py-2"><Badge>{a.severity}</Badge></td>
                  <td className="px-3 py-2 font-mono text-muted-foreground">{a.channel || "—"}</td>
                  <td className="px-3 py-2 text-muted-foreground truncate max-w-md">{a.message}</td>
                </tr>
              ))}
              {alertHist.length === 0 && (
                <tr><td colSpan={6} className="px-3.5 py-6 text-center text-muted-foreground">No alert events recorded yet.</td></tr>
              )}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

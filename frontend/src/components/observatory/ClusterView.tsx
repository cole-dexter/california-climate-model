import { useEffect, useState } from "react";
import { Bell, Cpu, Radio, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";

export function ClusterView() {
  const [modelInfo, setModelInfo] = useState<any>(null);
  const [alerts, setAlerts] = useState<any>(null);
  const [wildfires, setWildfires] = useState<any>(null);
  const [alertHist, setAlertHist] = useState<any[]>([]);
  const [testMsg, setTestMsg] = useState<string>("");
  const [loading, setLoading] = useState(false);

  async function refresh() {
    setLoading(true);
    try {
      const [mi, al, wf, ah] = await Promise.all([
        api.modelInfo(),
        api.liveAlerts(),
        api.liveWildfires(),
        api.alertHistory(),
      ]);
      setModelInfo(mi);
      setAlerts(al);
      setWildfires(wf);
      setAlertHist(ah.alerts || []);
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

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-foreground">Homelab Cluster Telemetry &amp; Live Government Feeds</h2>
          <p className="text-xs text-muted-foreground">
            Zero-API-key NOAA/NWS alerts, NIFC active wildfires, ML ensemble metrics, and ntfy/Discord/Home Assistant webhooks.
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
                <th className="px-3 py-2">Station</th>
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

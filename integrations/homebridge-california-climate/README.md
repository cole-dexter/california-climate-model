# Homebridge Plugin for Apple HomeKit (`homebridge-california-climate`)

Expose every **Monitored Address** from your California Climate & Wildfire Observatory directly inside the native **Apple Home** app (iPhone, iPad, Apple Watch, HomePod, and Siri).

## Exposed HomeKit Sensors (per Monitored Address)
- **Smoke Sensor** — Triggers native Apple HomeKit critical push alerts when an active CAL FIRE/NIFC wildfire is within your configured radius or smoke exceeds your US AQI threshold.
- **Air Quality Sensor** — Live HomeKit Air Quality (Excellent → Poor) + **PM2.5 (µg/m³)**.
- **Temperature & Humidity Sensors** — Real-time Open-Meteo conditions at your address.
- **Red Flag Warning Sensor** — Contact sensor (`Open` = Red Flag active) for triggering HomeKit scenes, flashing smart lights, or HomePod intercom announcements.

## Quick Install on Your Homelab Homebridge
```bash
# Install directly from this repo's subfolder
npm install -g /path/to/california-climate-model/integrations/homebridge-california-climate
```

Add to your Homebridge `config.json` under `"platforms"`:
```json
{
  "platform": "CaliforniaClimate",
  "name": "California Climate",
  "apiUrl": "http://192.168.1.50:8000",
  "pollIntervalSeconds": 300
}
```

Restart Homebridge — all enabled monitored addresses configured in `/dashboard` → **Homelab & Live Feeds** will appear automatically in Apple Home!

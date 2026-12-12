# California Climate for Homebridge

The plugin adds one Apple Home accessory for each enabled address in the California Climate & Wildfire Observatory. It polls `POST /api/v1/monitors/evaluate-all` every five minutes by default. It does not request server-side notifications.

## What the sensors mean

| Apple Home sensor | Input and interpretation |
| --- | --- |
| Wildfire & Smoke | A reported CAL FIRE or NIFC incident within your wildfire radius, or US AQI reaching your threshold, triggers this virtual smoke sensor. |
| Air Quality | Open-Meteo US AQI mapped to HomeKit’s scale, with PM2.5 in µg/m³ when available. |
| Temperature and Humidity | Open-Meteo conditions for the location at the current hour. |
| Red Flag Warning | The contact opens only for a point-matched National Weather Service Red Flag Warning with an issuer and a future expiry. Modeled fire danger cannot open it. |

**The virtual smoke sensor cannot detect smoke at your home.** Poor air quality can have many causes. Keep physical smoke alarms in service and follow official emergency guidance.

## Missing data and recovery

Each sensor reports a HomeKit fault when its required data is unavailable. A failed poll faults the cached accessories and leaves them registered. The next successful poll restores readings for the feeds that recovered. The plugin requires a provider check within the last 15 minutes and weather and AQI timestamps within three hours. Keep the clocks on Homebridge and the API server synchronized.

If one fire feed is down, another feed can still report a nearby incident. The smoke sensor can signal that alert during partial coverage. It only reports a negative result after both fire feeds and AQI have responded successfully. An unavailable NWS feed leaves the warning contact in a fault state. HomeKit clients can retain the last reading until they refresh, so check fault status before relying on a sensor value in an automation.

## Install

Use Node.js 18 or later and Homebridge 1.6 or later. Update the Observatory API alongside this plugin. Older API responses without per-feed coverage and timestamps will produce faults.

```bash
npm install -g /path/to/california-climate-model/integrations/homebridge-california-climate
```

Add this object to the `platforms` array in your Homebridge `config.json`. Replace the API URL with your server address.

```json
{
  "platform": "CaliforniaClimate",
  "name": "California Climate",
  "apiUrl": "http://192.168.1.50:8000",
  "pollIntervalSeconds": 300
}
```

Restart Homebridge. Create or enable a monitored address in the Observatory dashboard and allow one polling interval for the accessory to appear.

## Test

Run `npm test` in this directory. The tests use mock HomeKit services and local responses, with no network requests or notifications.

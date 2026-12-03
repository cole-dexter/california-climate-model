/**
 * Homebridge Dynamic Platform Plugin for California Climate & Wildfire Observatory.
 *
 * Polls `/api/v1/monitors/evaluate-all` on your homelab server and exposes every
 * enabled Monitored Address to Apple Home (HomeKit) as:
 *   1. SmokeSensor        — Triggers native Apple HomeKit Critical Smoke Alert when
 *                           an active wildfire is within your configured radius OR
 *                           US AQI exceeds your smoke threshold.
 *   2. AirQualitySensor   — Native HomeKit Air Quality (1-5) + PM2.5 Density (µg/m³).
 *   3. TemperatureSensor  — Live Open-Meteo temperature (°C).
 *   4. HumiditySensor     — Live relative humidity (%).
 *   5. ContactSensor      — "Open" when an NWS Red Flag Warning is active (great for
 *                           HomeKit automations & HomePod announcements).
 *
 * Zero external npm dependencies (uses Node 18+ built-in fetch).
 */

const PLUGIN_NAME = "homebridge-california-climate";
const PLATFORM_NAME = "CaliforniaClimate";

function usAqiToHomeKit(aqi) {
  if (aqi == null || Number.isNaN(aqi)) return 0; // UNKNOWN
  if (aqi <= 50) return 1;  // EXCELLENT
  if (aqi <= 100) return 2; // GOOD
  if (aqi <= 150) return 3; // FAIR
  if (aqi <= 200) return 4; // INFERIOR
  return 5;                 // POOR
}

class CaliforniaClimatePlatform {
  constructor(log, config, api) {
    this.log = log;
    this.config = config || {};
    this.api = api;
    this.Service = api.hap.Service;
    this.Characteristic = api.hap.Characteristic;
    this.accessories = new Map();

    this.apiUrl = (this.config.apiUrl || "http://localhost:8000").replace(/\/+$/, "");
    this.pollIntervalMs = Math.max(60, Number(this.config.pollIntervalSeconds || 300)) * 1000;

    this.api.on("didFinishLaunching", () => {
      this.log.info(`Starting California Climate HomeKit sync from ${this.apiUrl}`);
      this.pollAndSync();
      setInterval(() => this.pollAndSync(), this.pollIntervalMs);
    });
  }

  configureAccessory(accessory) {
    this.accessories.set(accessory.UUID, accessory);
  }

  async pollAndSync() {
    try {
      const res = await fetch(`${this.apiUrl}/api/v1/monitors/evaluate-all`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });
      if (!res.ok) {
        this.log.warn(`Observatory API returned HTTP ${res.status}`);
        return;
      }
      const payload = await res.json();
      const results = payload.results || [];
      const activeUuids = new Set();

      for (const mon of results) {
        const uuid = this.api.hap.uuid.generate(`ca-climate-monitor-${mon.monitor_id}`);
        activeUuids.add(uuid);

        let accessory = this.accessories.get(uuid);
        if (!accessory) {
          accessory = new this.api.platformAccessory(`${mon.label} Climate`, uuid);
          this.accessories.set(uuid, accessory);
          this.api.registerPlatformAccessories(PLUGIN_NAME, PLATFORM_NAME, [accessory]);
          this.log.info(`Registered Apple HomeKit accessory: ${mon.label} Climate`);
        }

        this.updateAccessoryServices(accessory, mon);
      }

      // Remove accessories for deleted/disabled monitors
      for (const [uuid, acc] of this.accessories.entries()) {
        if (!activeUuids.has(uuid)) {
          this.api.unregisterPlatformAccessories(PLUGIN_NAME, PLATFORM_NAME, [acc]);
          this.accessories.delete(uuid);
          this.log.info(`Removed HomeKit accessory: ${acc.displayName}`);
        }
      }
    } catch (err) {
      this.log.error(`Failed to poll California Climate Observatory: ${err.message}`);
    }
  }

  updateAccessoryServices(accessory, mon) {
    const { Service, Characteristic } = this;
    const weather = mon.current_weather || {};
    const aq = mon.air_quality || {};
    const alerts = mon.triggered_alerts || [];

    const hasWildfireOrSmoke = alerts.some(
      (a) => a.type === "wildfire_proximity" || a.type === "smoke_aqi"
    );
    const hasRedFlag = Boolean(weather.red_flag_warning) || alerts.some(
      (a) => a.type === "red_flag_warning"
    );

    // Accessory Information
    const info = accessory.getService(Service.AccessoryInformation);
    if (info) {
      info
        .setCharacteristic(Characteristic.Manufacturer, "California Climate Observatory")
        .setCharacteristic(Characteristic.Model, "Wildfire & Air Quality Monitor")
        .setCharacteristic(Characteristic.SerialNumber, `CA-MON-${mon.monitor_id}`);
    }

    // 1. Wildfire / Smoke Sensor (triggers native iOS Critical HomeKit Alert)
    const smokeSvc =
      accessory.getService(Service.SmokeSensor) ||
      accessory.addService(Service.SmokeSensor, `${mon.label} Wildfire & Smoke`);
    smokeSvc.updateCharacteristic(
      Characteristic.SmokeDetected,
      hasWildfireOrSmoke
        ? Characteristic.SmokeDetected.SMOKE_DETECTED
        : Characteristic.SmokeDetected.SMOKE_NOT_DETECTED
    );

    // 2. Air Quality Sensor (US AQI + PM2.5)
    const aqSvc =
      accessory.getService(Service.AirQualitySensor) ||
      accessory.addService(Service.AirQualitySensor, `${mon.label} Air Quality`);
    aqSvc.updateCharacteristic(Characteristic.AirQuality, usAqiToHomeKit(aq.us_aqi));
    if (typeof aq.pm2_5_ug_m3 === "number") {
      aqSvc.updateCharacteristic(Characteristic.PM2_5Density, Math.max(0, Math.min(1000, aq.pm2_5_ug_m3)));
    }

    // 3. Temperature Sensor
    if (typeof weather.temperature === "number") {
      const tempSvc =
        accessory.getService(Service.TemperatureSensor) ||
        accessory.addService(Service.TemperatureSensor, `${mon.label} Temperature`);
      tempSvc.updateCharacteristic(Characteristic.CurrentTemperature, weather.temperature);
    }

    // 4. Relative Humidity Sensor
    if (typeof weather.humidity === "number") {
      const humSvc =
        accessory.getService(Service.HumiditySensor) ||
        accessory.addService(Service.HumiditySensor, `${mon.label} Humidity`);
      humSvc.updateCharacteristic(
        Characteristic.CurrentRelativeHumidity,
        Math.max(0, Math.min(100, weather.humidity))
      );
    }

    // 5. Red Flag Warning Contact Sensor (Open = Red Flag Active)
    const rfSvc =
      accessory.getService(Service.ContactSensor) ||
      accessory.addService(Service.ContactSensor, `${mon.label} Red Flag Warning`);
    rfSvc.updateCharacteristic(
      Characteristic.ContactSensorState,
      hasRedFlag
        ? Characteristic.ContactSensorState.CONTACT_NOT_DETECTED
        : Characteristic.ContactSensorState.CONTACT_DETECTED
    );
  }
}

module.exports = (api) => {
  api.registerPlatform(PLUGIN_NAME, PLATFORM_NAME, CaliforniaClimatePlatform);
};

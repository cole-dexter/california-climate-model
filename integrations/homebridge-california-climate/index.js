/**
 * Dynamic Homebridge platform. Each sensor uses the coverage of its own feeds.
 * The SmokeSensor is a remote proximity/AQI proxy, never a physical smoke reading.
 */
const PLUGIN_NAME = "homebridge-california-climate";
const PLATFORM_NAME = "CaliforniaClimate";

function usAqiToHomeKit(aqi) {
  if (aqi <= 50) return 1;
  if (aqi <= 100) return 2;
  if (aqi <= 150) return 3;
  if (aqi <= 200) return 4;
  return 5;
}

function recent(timestamp, maxMinutes) {
  const age = Date.now() - Date.parse(timestamp);
  return age >= -15 * 60_000 && age <= maxMinutes * 60_000;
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
    // A cached reading is unverified until the first successful poll.
    this.updateAccessoryServices(accessory);
  }

  async pollAndSync() {
    if (this.polling) return;
    this.polling = true;
    try {
      const res = await fetch(`${this.apiUrl}/api/v1/monitors/evaluate-all`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: AbortSignal.timeout(Math.min(this.pollIntervalMs - 1000, 120_000)),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const { results, evaluated } = await res.json();
      // Only an explicit, complete inventory can remove cached accessories.
      if (!Array.isArray(results) || evaluated !== results.length ||
          !results.every((mon) => Number.isInteger(mon?.monitor_id) && mon.label) ||
          new Set(results.map((mon) => mon.monitor_id)).size !== evaluated) {
        throw new Error("Invalid monitor inventory");
      }
      const activeUuids = new Set();

      for (const mon of results) {
        const uuid = this.api.hap.uuid.generate(`ca-climate-monitor-${mon.monitor_id}`);
        activeUuids.add(uuid);

        let accessory = this.accessories.get(uuid);
        if (!accessory) {
          accessory = new this.api.platformAccessory(`${mon.label} Climate`, uuid);
          this.updateAccessoryServices(accessory, mon);
          this.accessories.set(uuid, accessory);
          this.api.registerPlatformAccessories(PLUGIN_NAME, PLATFORM_NAME, [accessory]);
          this.log.info(`Registered Apple HomeKit accessory: ${mon.label} Climate`);
        } else {
          this.updateAccessoryServices(accessory, mon);
        }
      }

      for (const [uuid, acc] of this.accessories.entries()) {
        if (!activeUuids.has(uuid)) {
          this.api.unregisterPlatformAccessories(PLUGIN_NAME, PLATFORM_NAME, [acc]);
          this.accessories.delete(uuid);
          this.log.info(`Removed HomeKit accessory: ${acc.displayName}`);
        }
      }
    } catch (err) {
      this.log.error(`Failed to poll California Climate Observatory: ${err.message}`);
      for (const accessory of this.accessories.values()) this.updateAccessoryServices(accessory);
    } finally {
      this.polling = false;
    }
  }

  updateAccessoryServices(accessory, mon = {}) {
    const { Service, Characteristic: C } = this;
    const info = accessory.getService(Service.AccessoryInformation);
    if (info && mon.monitor_id) {
      info
        .setCharacteristic(C.Manufacturer, "California Climate Observatory")
        .setCharacteristic(C.Model, "Wildfire & Air Quality Monitor")
        .setCharacteristic(C.SerialNumber, `CA-MON-${mon.monitor_id}`);
    }

    const publish = (type, title, values, incomplete = false) => {
      let service = accessory.getService(type);
      if (!service && mon.label) service = accessory.addService(type, `${mon.label} ${title}`);
      if (!service) return;
      const fault = incomplete || values.some(([, value]) => value == null);
      service.updateCharacteristic(C.StatusFault, fault ? C.StatusFault.GENERAL_FAULT : C.StatusFault.NO_FAULT);
      for (const [characteristic, value] of values) {
        // HAP-NodeJS records an error status without replacing the last good value
        // with a fabricated negative, zero or closed contact.
        service.updateCharacteristic(characteristic, value ?? new Error("Reading unavailable"));
      }
    };

    const feeds = mon.feeds ?? {};
    const evaluated = ["clear", "alert", "partial"].includes(mon.status);
    const live = (key) => evaluated && feeds[key]?.status === "live" &&
      recent(feeds[key].fetched_at, 15);
    const weather = live("weather") && recent(feeds.weather.observed_at, 180) ? mon.current_weather : null;
    const aq = live("air_quality") && recent(feeds.air_quality.observed_at, 180) ? mon.air_quality : null;
    const aqiValid = Number.isFinite(aq?.us_aqi) && aq.us_aqi >= 0;
    const pmValid = Number.isFinite(aq?.pm2_5_ug_m3) && aq.pm2_5_ug_m3 >= 0;
    const alerts = Array.isArray(mon.triggered_alerts) ? mon.triggered_alerts : null;

    // A confirmed positive remains visible during a partial outage. Clearing
    // requires both wildfire feeds, AQI and the evaluated list of alerts.
    const proximity = (live("calfire") || live("nifc")) && alerts?.some((a) => a.type === "wildfire_proximity");
    const smoke = aqiValid && alerts?.some((a) => a.type === "smoke_aqi");
    const complete = live("calfire") && live("nifc") && !mon.older_candidates?.length && aqiValid && alerts !== null;
    const smokeState = proximity || smoke ? C.SmokeDetected.SMOKE_DETECTED
      : complete ? C.SmokeDetected.SMOKE_NOT_DETECTED : null;
    publish(Service.SmokeSensor, "Wildfire & Smoke", [[C.SmokeDetected, smokeState]], !complete);

    publish(Service.AirQualitySensor, "Air Quality", [
      [C.AirQuality, aqiValid ? usAqiToHomeKit(aq.us_aqi) : C.AirQuality.UNKNOWN],
      [C.PM2_5Density, pmValid ? Math.min(1000, aq.pm2_5_ug_m3) : null],
    ], !aqiValid);
    publish(Service.TemperatureSensor, "Temperature", [
      [C.CurrentTemperature, Number.isFinite(weather?.temperature) ? weather.temperature : null],
    ]);
    publish(Service.HumiditySensor, "Humidity", [
      [C.CurrentRelativeHumidity, Number.isFinite(weather?.humidity) && weather.humidity >= 0 &&
        weather.humidity <= 100 ? weather.humidity : null],
    ]);

    // Only the point-matched NWS bulletin can open this contact. A threshold
    // computed from forecast weather is independent of a warning issuance.
    const warnings = alerts?.filter((a) => a.type === "red_flag_warning");
    let contact = null;
    if (live("nws") && warnings) {
      if (warnings.some((a) => a.issuer && Date.parse(a.expires) > Date.now())) {
        contact = C.ContactSensorState.CONTACT_NOT_DETECTED;
      } else if (warnings.length === 0 && !feeds.nws.supplemental) {
        contact = C.ContactSensorState.CONTACT_DETECTED;
      }
    }
    publish(Service.ContactSensor, "Red Flag Warning", [[C.ContactSensorState, contact]]);
  }
}

module.exports = (api) => {
  api.registerPlatform(PLUGIN_NAME, PLATFORM_NAME, CaliforniaClimatePlatform);
};

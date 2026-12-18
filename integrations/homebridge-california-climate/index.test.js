const test = require("node:test");
const assert = require("node:assert/strict");

const Service = {
  SmokeSensor: "smoke", AirQualitySensor: "air", ContactSensor: "contact",
  TemperatureSensor: "temperature", HumiditySensor: "humidity",
};
const C = {
  StatusFault: { GENERAL_FAULT: 1, NO_FAULT: 0 },
  SmokeDetected: { SMOKE_DETECTED: 1, SMOKE_NOT_DETECTED: 0 },
  ContactSensorState: { CONTACT_DETECTED: 0, CONTACT_NOT_DETECTED: 1 },
  AirQuality: { UNKNOWN: 0 }, PM2_5Density: "pm", CurrentTemperature: "temp", CurrentRelativeHumidity: "rh",
};

function fixture() {
  let Platform;
  require("./index")({ registerPlatform: (_, __, ctor) => { Platform = ctor; } });
  const api = {
    hap: { Service, Characteristic: C, uuid: { generate: (id) => id } },
    on() {}, unregisterPlatformAccessories() {},
  };
  const platform = new Platform({ error() {}, info() {} }, {}, api);
  const services = {};
  const accessory = {
    UUID: "ca-climate-monitor-1",
    getService: (type) => services[type],
    addService(type) {
      const values = new Map();
      values.updateCharacteristic = values.set;
      return services[type] = values;
    },
  };
  platform.configureAccessory(accessory);
  const now = new Date().toISOString();
  const feeds = Object.fromEntries(["weather", "air_quality", "nws", "nifc", "calfire"].map((key) =>
    [key, { status: "live", fetched_at: now, observed_at: now }]
  ));
  const mon = {
    monitor_id: 1, label: "Test", status: "clear", feeds, triggered_alerts: [],
    current_weather: { temperature: 0, humidity: 35, critical_fire_weather: true, red_flag_warning: true },
    air_quality: { us_aqi: 0, pm2_5_ug_m3: 0 },
  };
  const sync = () => platform.updateAccessoryServices(accessory, mon);
  sync();
  return { platform, services, mon, sync };
}

test("only a live point warning with issuer and future expiry opens the contact", () => {
  const { services, mon, sync } = fixture();
  assert.equal(services.contact.get(C.ContactSensorState), 0);
  mon.triggered_alerts = [{ type: "red_flag_warning", issuer: "NWS", expires: new Date(Date.now() + 60000).toISOString() }];
  sync();
  assert.equal(services.contact.get(C.ContactSensorState), 1);
  mon.triggered_alerts[0].expires = "2020-01-01T00:00:00Z";
  sync();
  assert.equal(services.contact.get(C.StatusFault), 1);
  assert.ok(services.contact.get(C.ContactSensorState) instanceof Error);
});

test("partial outage preserves confirmed hazards, withholds negative states, and recovers", () => {
  const { services, mon, sync } = fixture();
  assert.equal(services.air.get(C.AirQuality), 1);
  assert.equal(services.air.get(C.PM2_5Density), 0);
  assert.equal(services.temperature.get(C.CurrentTemperature), 0);
  mon.feeds.nws.status = "unavailable";
  mon.feeds.weather.status = "fallback";
  mon.feeds.air_quality.observed_at = "2020-01-01T00:00:00Z";
  mon.triggered_alerts = [{ type: "wildfire_proximity" }];
  sync();
  for (const sensor of Object.values(services)) assert.equal(sensor.get(C.StatusFault), 1);
  assert.equal(services.smoke.get(C.SmokeDetected), 1);
  assert.equal(services.air.get(C.AirQuality), 0);
  mon.triggered_alerts = [];
  sync();
  assert.ok(services.smoke.get(C.SmokeDetected) instanceof Error);
  mon.feeds.air_quality.observed_at = new Date().toISOString();
  sync();
  assert.equal(services.smoke.get(C.StatusFault), 0);
  assert.equal(services.smoke.get(C.SmokeDetected), 0);
  assert.equal(services.contact.get(C.StatusFault), 1);
});

test("missing readings leave independently valid fields usable", () => {
  const { services, mon, sync } = fixture();
  mon.air_quality.pm2_5_ug_m3 = null;
  mon.current_weather.humidity = null;
  sync();
  assert.equal(services.air.get(C.StatusFault), 1);
  assert.ok(services.air.get(C.PM2_5Density) instanceof Error);
  assert.equal(services.air.get(C.AirQuality), 1);
  assert.equal(services.humidity.get(C.StatusFault), 1);
  assert.equal(services.temperature.get(C.StatusFault), 0);
  assert.equal(services.smoke.get(C.StatusFault), 0);
});

test("poll failures fault cached accessories without unregistering them", async (t) => {
  const { platform, services, mon } = fixture();
  const original = global.fetch;
  t.after(() => { global.fetch = original; });
  for (const result of [{ ok: false, status: 503 }, { ok: true, json: async () => ({ evaluated: 1, results: [] }) }]) {
    global.fetch = async () => result;
    await platform.pollAndSync();
    assert.equal(platform.accessories.size, 1);
    for (const sensor of Object.values(services)) assert.equal(sensor.get(C.StatusFault), 1);
  }
  global.fetch = async () => ({ ok: true, json: async () => ({ evaluated: 1, results: [mon] }) });
  await platform.pollAndSync();
  for (const sensor of Object.values(services)) assert.equal(sensor.get(C.StatusFault), 0);
  global.fetch = async () => ({ ok: true, json: async () => ({ evaluated: 0, results: [] }) });
  await platform.pollAndSync();
  assert.equal(platform.accessories.size, 0);
});

test("old candidates and backup-only warnings cannot clear a sensor", () => {
  const { services, mon, sync } = fixture();
  mon.older_candidates = [{ name: "Historical" }];
  mon.feeds.nws.supplemental = true;
  sync();
  assert.ok(services.smoke.get(C.SmokeDetected) instanceof Error);
  assert.ok(services.contact.get(C.ContactSensorState) instanceof Error);
  mon.triggered_alerts = [{ type: "red_flag_warning", issuer: "NWS", expires: new Date(Date.now() + 60000).toISOString() }];
  sync();
  assert.equal(services.contact.get(C.ContactSensorState), 1);
});

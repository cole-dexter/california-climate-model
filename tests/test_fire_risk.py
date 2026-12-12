"""
Scientific validation tests for Canadian FWI, Fosberg FFWI, Rothermel fire spread,
and the physics-informed wildfire risk ML ensemble.
"""

from datetime import datetime
import math
import pytest

from src.climate.models import GeographicPoint, AtmosphericConditions, FireRiskLevel
from src.fire_risk.fire_indices import (
    calculate_ffmc,
    calculate_dmc,
    calculate_dc,
    calculate_isi,
    calculate_bui,
    calculate_fwi,
    calculate_fosberg_ffwi,
    evaluate_fire_weather_indices,
    calculate_rothermel_spread,
)
from src.fire_risk.fire_risk_engine import FireRiskEngine


@pytest.fixture(scope="module")
def fire_engine() -> FireRiskEngine:
    return FireRiskEngine()


def test_canadian_fwi_van_wagner_reference():
    """
    Validate Canadian FWI equations against Van Wagner & Pickett (1985)
    standard reference test day (T=17 C, RH=42%, W=25 km/h, rain=0,
    prev FFMC=85, prev DMC=6, prev DC=15, month=4).
    """
    ffmc = calculate_ffmc(temp_c=17.0, rh_pct=42.0, wind_kmh=25.0, rain_mm=0.0, prev_ffmc=85.0)
    dmc = calculate_dmc(temp_c=17.0, rh_pct=42.0, rain_mm=0.0, month=4, prev_dmc=6.0)
    dc = calculate_dc(temp_c=17.0, rain_mm=0.0, month=4, prev_dc=15.0)
    isi = calculate_isi(ffmc, wind_kmh=25.0)
    bui = calculate_bui(dmc, dc)
    fwi, dsr = calculate_fwi(isi, bui)

    # Known Van Wagner reference values: FFMC ~ 87.7, DMC ~ 8.5, DC ~ 19.0, ISI ~ 10.9, BUI ~ 8.5, FWI ~ 10.1
    assert 86.5 <= ffmc <= 89.0
    assert 7.5 <= dmc <= 9.5
    assert 17.5 <= dc <= 20.5
    assert 9.5 <= isi <= 12.5
    assert 7.5 <= bui <= 9.5
    assert 8.5 <= fwi <= 12.0
    assert dsr > 0.0


def test_fosberg_ffwi_and_red_flag_warning():
    # Extreme Santa Ana condition: 34 C, 9% RH, 18 m/s wind
    extreme_cond = AtmosphericConditions(
        temperature=34.0, humidity=9.0, pressure=1015.0,
        wind_speed=18.0, wind_direction=45.0, precipitation=0.0,
        cloud_cover=5.0, visibility=20.0, uv_index=7.0,
    )
    ffwi_ext = calculate_fosberg_ffwi(34.0, 9.0, 18.0)
    indices_ext = evaluate_fire_weather_indices(extreme_cond, month=10, days_since_rain=45)

    assert ffwi_ext > 60.0
    assert indices_ext.red_flag_warning is True
    assert indices_ext.fwi > 45.0
    assert indices_ext.hdw_index > 600.0

    # Wet winter storm: 10 C, 92% RH, 4 m/s, 4 mm/hr rain
    wet_cond = AtmosphericConditions(
        temperature=10.0, humidity=92.0, pressure=1002.0,
        wind_speed=4.0, wind_direction=210.0, precipitation=4.0,
        cloud_cover=95.0, visibility=5.0, uv_index=1.0,
    )
    indices_wet = evaluate_fire_weather_indices(wet_cond, month=1, days_since_rain=0)
    assert indices_wet.red_flag_warning is False
    assert indices_wet.fwi < 5.0


def test_rothermel_elliptical_fire_spread():
    malibu = GeographicPoint(34.1408, -118.8062, 250.0)
    santa_ana = AtmosphericConditions(
        temperature=33.0, humidity=10.0, pressure=1014.0,
        wind_speed=15.0, wind_direction=45.0, precipitation=0.0,
        cloud_cover=5.0, visibility=20.0, uv_index=7.0,
    )
    spread = calculate_rothermel_spread(
        ignition_point=malibu,
        conditions=santa_ana,
        vegetation_type="chaparral",
        fuel_moisture_pct=4.5,
        slope_deg=18.0,
        time_hours=6.0,
    )

    assert spread["fuel_model"] == "SH7"
    assert spread["spread_rate_ms"] > spread["flank_spread_rate_ms"] > spread["backing_spread_rate_ms"]
    assert spread["length_to_breadth_ratio"] > 1.5
    assert spread["byram_intensity_kw_m"] > 1000.0
    assert spread["flame_length_m"] > 1.5
    assert spread["spread_area_acres"] > 50.0
    # Wind FROM 45 (NE) -> fire spreads TOWARD 225 (SW)
    assert spread["spread_bearing_deg"] == pytest.approx(225.0, abs=0.1)
    assert spread["perimeter_geojson"]["geometry"]["type"] == "Polygon"
    assert len(spread["perimeter_geojson"]["geometry"]["coordinates"][0]) == 37


def test_fire_risk_engine_ml_ensemble_and_assessment(fire_engine: FireRiskEngine):
    # The synthetic holdout tests emulation of the equations only.
    assert fire_engine.ml_metrics["r2"] >= 0.90
    assert fire_engine.ml_metrics["rmse"] <= 0.08

    # Compare extreme Santa Ana vs cool humid coastal conditions
    pt = GeographicPoint(34.14, -118.80, 250.0)
    extreme = AtmosphericConditions(
        temperature=36.0, humidity=10.0, pressure=1014.0,
        wind_speed=16.0, wind_direction=45.0, precipitation=0.0,
        cloud_cover=5.0, visibility=20.0, uv_index=8.0,
    )
    mild = AtmosphericConditions(
        temperature=14.0, humidity=85.0, pressure=1016.0,
        wind_speed=2.0, wind_direction=280.0, precipitation=3.0,
        cloud_cover=90.0, visibility=8.0, uv_index=2.0,
    )

    a_ext = fire_engine.assess_fire_risk(pt, extreme, days_since_rain=45, assessment_time=datetime(2025, 10, 15, 15, 0))
    a_mild = fire_engine.assess_fire_risk(pt, mild, days_since_rain=0, assessment_time=datetime(2025, 1, 15, 15, 0))

    assert a_ext.risk_level == FireRiskLevel.EXTREME
    assert a_ext.risk_score > 0.80
    assert a_ext.fire_indices is not None and a_ext.fire_indices.red_flag_warning is True

    assert a_mild.risk_level == FireRiskLevel.LOW
    assert a_mild.risk_score < 0.25


def test_haines_and_erc_proxies_respond_to_fuel_dryness():
    from src.fire_risk.fire_indices import calculate_haines_index, calculate_erc_proxy

    assert calculate_haines_index(38.0, 10.0, 1200.0) == 6
    assert calculate_haines_index(16.0, 75.0, 100.0, lapse_rate_c_km=5.5) == 2
    assert calculate_erc_proxy(3.0, 7.0, 60.0, days_since_rain=120) >= 95.0
    assert calculate_erc_proxy(15.0, 22.0, 120.0, days_since_rain=3) <= 25.0


@pytest.mark.parametrize("speed", [0, 3, 15, 30])
def test_ellipse_axes_share_the_reported_aspect_ratio(speed):
    point = GeographicPoint(34.14, -118.8, 250.0)
    weather = AtmosphericConditions(33, 10, 1014, speed, 45, 0, 5, 20, 7)
    spread = calculate_rothermel_spread(point, weather, "chaparral", 4.5, slope_deg=18, time_hours=6)
    a = (spread["spread_distance_m"] + spread["backing_distance_m"]) / 2
    b = spread["flank_distance_m"]
    # Public distances are rounded to 0.1 m and aspect ratio to 0.01.
    assert a / b == pytest.approx(spread["length_to_breadth_ratio"], abs=0.006)
    assert spread["spread_area_m2"] == pytest.approx(math.pi * a * b, rel=0.001)
    ring = spread["perimeter_geojson"]["geometry"]["coordinates"][0]
    assert ring[0] == ring[-1]
    xy = [
        ((lon - point.longitude) * 111320 * math.cos(math.radians(point.latitude)), (lat - point.latitude) * 111320)
        for lon, lat in ring
    ]
    # A regular 36-sided approximation encloses 99.49% of the analytical ellipse.
    signed_area = sum(x0 * y1 - y0 * x1 for (x0, y0), (x1, y1) in zip(xy, xy[1:])) / 2
    assert signed_area == pytest.approx(spread["spread_area_m2"], rel=0.006)
    if speed == 0:
        assert a == b


def test_no_perimeter_for_extinguished_surface_spread():
    wet = AtmosphericConditions(10, 98, 1013, 1, 10, 12, 10, 10, 1)
    spread = calculate_rothermel_spread(GeographicPoint(34, -118, 200), wet, "grassland", 30, time_hours=0.5)
    assert spread["spread_area_m2"] == 0
    assert spread["perimeter_geojson"]["geometry"] is None

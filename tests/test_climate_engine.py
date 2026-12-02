"""
Tests for California geography, DEM topography, climate zones, and weather engine.
"""

from datetime import datetime

from src.climate.geography import CaliforniaGeography, CaliforniaClimateZones
from src.climate.models import GeographicPoint, ClimateScenario
from src.climate.weather_engine import WeatherSimulationEngine


def test_california_boundary_polygon():
    # Inside California
    assert CaliforniaGeography.is_in_california(37.77, -122.42) is True   # San Francisco
    assert CaliforniaGeography.is_in_california(34.05, -118.24) is True   # Los Angeles
    assert CaliforniaGeography.is_in_california(36.78, -119.72) is True   # Fresno
    assert CaliforniaGeography.is_in_california(39.32, -120.14) is True   # Truckee

    # Outside California
    assert CaliforniaGeography.is_in_california(37.77, -124.50) is False  # Pacific Ocean
    assert CaliforniaGeography.is_in_california(36.17, -115.14) is False  # Las Vegas, NV
    assert CaliforniaGeography.is_in_california(43.50, -121.00) is False  # Oregon


def test_california_dem_and_slope():
    # Sierra Nevada high elevation vs Central Valley floor vs Death Valley
    elev_sierra = CaliforniaGeography.estimate_elevation(36.58, -118.29)  # Near Mt. Whitney
    elev_fresno = CaliforniaGeography.estimate_elevation(36.78, -119.72)  # Central Valley
    elev_dv = CaliforniaGeography.estimate_elevation(36.25, -116.82)      # Death Valley

    assert elev_sierra > 2000.0
    assert 0.0 <= elev_fresno <= 200.0
    assert elev_dv < 0.0

    # Deterministic slope & aspect (identical across repeated calls)
    pt = GeographicPoint(37.8651, -119.5383, elev_sierra)
    s1, a1 = CaliforniaGeography.calculate_slope_and_aspect(pt)
    s2, a2 = CaliforniaGeography.calculate_slope_and_aspect(pt)
    assert s1 == s2 and a1 == a2
    assert 0.0 <= s1 <= 48.0
    assert 0.0 <= a1 < 360.0


def test_climate_zone_classification():
    assert CaliforniaGeography.determine_climate_zone(GeographicPoint(40.81, -124.16, 6.0)) == "north_coast"
    assert CaliforniaGeography.determine_climate_zone(GeographicPoint(37.62, -122.38, 4.0)) == "bay_area_central_coast"
    assert CaliforniaGeography.determine_climate_zone(GeographicPoint(33.94, -118.41, 38.0)) == "south_coast"
    assert CaliforniaGeography.determine_climate_zone(GeographicPoint(38.51, -121.49, 5.0)) == "central_valley_north"
    assert CaliforniaGeography.determine_climate_zone(GeographicPoint(36.78, -119.72, 100.0)) == "central_valley_south"
    assert CaliforniaGeography.determine_climate_zone(GeographicPoint(39.32, -120.14, 1800.0)) == "sierra_nevada"
    assert CaliforniaGeography.determine_climate_zone(GeographicPoint(33.83, -116.51, 145.0)) == "mojave_sonoran_desert"
    assert len(CaliforniaClimateZones.ZONES) == 8


def test_scenarios_and_cmip6_projections():
    engine = WeatherSimulationEngine(seed=42)
    la = GeographicPoint(34.05, -118.24, 89.0)
    oct_afternoon = datetime(2025, 10, 15, 15, 0)

    baseline = engine.simulate_weather_conditions(la, oct_afternoon, scenario=ClimateScenario.BASELINE.value)
    santa_ana = engine.simulate_weather_conditions(la, oct_afternoon, scenario=ClimateScenario.SANTA_ANA.value)
    ssp585 = engine.simulate_weather_conditions(la, oct_afternoon, scenario=ClimateScenario.SSP5_85_2100.value)

    # Santa Ana must be warmer, much drier, and windier than baseline
    assert santa_ana.temperature > baseline.temperature + 3.0
    assert santa_ana.humidity < baseline.humidity - 15.0
    assert santa_ana.wind_speed > baseline.wind_speed * 2.0

    # CMIP6 SSP5-8.5 2100 must be ~4.8 C warmer than baseline
    assert ssp585.temperature > baseline.temperature + 4.0


def test_forecast_coherence_and_grid_masking():
    engine = WeatherSimulationEngine(seed=123)
    sf = GeographicPoint(37.7749, -122.4194, 52.0)
    forecast = engine.generate_weather_forecast(sf, datetime(2025, 7, 15, 0, 0), duration_hours=24, timestep_hours=1)
    assert len(forecast.conditions) == 25
    assert forecast.climate_zone == "bay_area_central_coast"

    # Masked grid must contain fewer points than full bounding box
    grid_masked = engine.create_california_grid(resolution=0.5, mask_to_state=True)
    grid_full = engine.create_california_grid(resolution=0.5, mask_to_state=False)
    assert 0 < len(grid_masked.points) < len(grid_full.points)

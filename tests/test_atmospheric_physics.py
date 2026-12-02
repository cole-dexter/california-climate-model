"""
Scientific validation tests for atmospheric physics and thermodynamic models.
"""

from datetime import datetime
import pytest

from src.climate.atmospheric_physics import AtmosphericPhysics
from src.climate.models import AtmosphericConditions, WeatherCondition


@pytest.fixture
def physics() -> AtmosphericPhysics:
    return AtmosphericPhysics()


def test_barometric_pressure_at_elevation(physics: AtmosphericPhysics):
    # ISA standard atmosphere at sea level (0m) -> 101325 Pa
    p0 = physics.calculate_pressure_at_elevation(101325.0, 0.0, 288.15)
    assert abs(p0 - 101325.0) < 1.0

    # At 2000m (Sierra Nevada) -> ~79500 Pa (ISA standard is 79495 Pa)
    p2000 = physics.calculate_pressure_at_elevation(101325.0, 2000.0, 288.15)
    assert 79000.0 <= p2000 <= 80000.0

    # Below sea level (Death Valley, -86m) -> > 101325 Pa
    p_dv = physics.calculate_pressure_at_elevation(101325.0, -86.0, 305.0)
    assert p_dv > 102000.0


def test_bolton_vapor_pressure_and_dew_point(physics: AtmosphericPhysics):
    # At 20 C (293.15 K), saturation vapor pressure is ~2338 Pa
    es = physics.saturation_vapor_pressure(293.15)
    assert 2320.0 <= es <= 2360.0

    # Round-trip dew point -> relative humidity
    td = physics.calculate_dew_point(298.15, 0.50)
    rh_back = physics.calculate_relative_humidity(298.15, td)
    assert abs(rh_back - 0.50) < 1e-3

    # VPD at 100% RH is 0; higher at dry conditions
    assert physics.calculate_vpd(298.15, 1.0) == pytest.approx(0.0, abs=1e-6)
    vpd_dry = physics.calculate_vpd(308.15, 0.15)  # 35 C, 15% RH
    assert vpd_dry > 4500.0  # > 4.5 kPa extreme fire weather VPD


def test_potential_temperature_and_wet_bulb(physics: AtmosphericPhysics):
    # At 1000 hPa, potential temperature == temperature
    theta = physics.calculate_potential_temperature(290.0, 100000.0)
    assert abs(theta - 290.0) < 0.05

    # Equivalent potential temperature must exceed potential temperature for moist air
    theta_e = physics.calculate_equivalent_potential_temperature(295.0, 0.7, 100000.0)
    assert theta_e > 320.0

    # Stull (2011) wet bulb: at 20 C and 50% RH -> ~13.7 C
    tw = physics.calculate_wet_bulb_temperature(20.0, 50.0)
    assert 13.0 <= tw <= 14.3


def test_solar_geometry_and_radiation(physics: AtmosphericPhysics):
    # Summer solstice solar noon in Sacramento (38.5 N, -121.5 W)
    noon_summer = datetime(2025, 6, 21, 12, 10)
    pos = physics.calculate_solar_position(38.5, -121.5, noon_summer)
    assert 70.0 <= pos["elevation_deg"] <= 77.0

    ghi_clear = physics.calculate_solar_radiation(38.5, -121.5, 10.0, noon_summer, cloud_cover=0.0)
    ghi_cloudy = physics.calculate_solar_radiation(38.5, -121.5, 10.0, noon_summer, cloud_cover=0.9)
    assert 800.0 <= ghi_clear <= 1150.0
    assert ghi_cloudy < ghi_clear * 0.6

    # Midnight -> zero solar radiation
    midnight = datetime(2025, 6, 21, 0, 0)
    assert physics.calculate_solar_radiation(38.5, -121.5, 10.0, midnight, cloud_cover=0.0) == 0.0


def test_fao56_penman_monteith_et(physics: AtmosphericPhysics):
    # Hot dry sunny afternoon in Central Valley -> meaningful ET (~0.5 - 1.2 mm/hr)
    et_hot = physics.calculate_evapotranspiration(
        temperature=308.15, humidity=0.25, wind_speed=4.0, solar_radiation=850.0, vegetation_type="agricultural"
    )
    et_cool = physics.calculate_evapotranspiration(
        temperature=283.15, humidity=0.85, wind_speed=1.0, solar_radiation=100.0, vegetation_type="desert_shrub"
    )
    assert 0.3 <= et_hot <= 1.5
    assert et_cool < et_hot * 0.25


def test_foehn_adiabatic_warming(physics: AtmosphericPhysics):
    # 1000m downslope Santa Ana descent warms by ~9.76 C and sharply drops RH (~28.8%)
    new_t, new_rh = physics.calculate_foehn_warming(20.0, 45.0, 1000.0)
    assert abs((new_t - 20.0) - 9.76) < 0.2
    assert 25.0 <= new_rh <= 30.0


def test_atmospheric_conditions_heat_index_and_wind_chill():
    # Hot humid day -> Rothfusz heat index > air temp
    hot = AtmosphericConditions(
        temperature=35.0, humidity=60.0, pressure=1012.0,
        wind_speed=3.0, wind_direction=270.0, precipitation=0.0,
        cloud_cover=10.0, visibility=20.0, uv_index=9.0,
    )
    assert hot.heat_index > 41.0
    assert hot.vpd_kpa > 2.0

    # Cold windy Sierra day -> wind chill < air temp (using proper m/s -> km/h conversion)
    cold = AtmosphericConditions(
        temperature=-5.0, humidity=70.0, pressure=800.0,
        wind_speed=10.0, wind_direction=240.0, precipitation=2.0,
        cloud_cover=90.0, visibility=3.0, uv_index=1.0,
    )
    assert cold.wind_chill < -12.0
    assert cold.weather_condition == WeatherCondition.SNOW

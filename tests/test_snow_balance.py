from datetime import datetime, timedelta, timezone
import numpy as np
import pytest

from src.climate.basin import route
from src.climate.hazards import HazardHour, HazardRequest, Environment, outlook
from src.climate.snow import rain_fraction, snow_hour


def series(weather, mixed, initial_snow=12):
    dates = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return HazardRequest(
        timeline=[
            HazardHour(timestamp=dates + timedelta(hours=i), temperature_c=t, precipitation_mm_hr=p)
            for i, (t, p) in enumerate(weather)
        ],
        environment=Environment(
            soil_saturation_pct=86, snow_water_equivalent_mm=initial_snow, mixed_precipitation=mixed
        ),
    )


def test_mixed_phase_endpoints_and_conservation():
    assert [rain_fraction(t, True) for t in [-1, 0, 0.5, 1, 2, 8]] == [0, 0, 0.25, 0.5, 1, 1]
    assert [rain_fraction(t) for t in [-1, 0, 0.5, 2]] == [0, 0, 1, 1]
    h = snow_hour(2, 1, 6, True)
    assert h.rain_mm == h.snowfall_mm == 3 and h.melt_mm == 0.125 and h.snow_mm == 4.875
    for temp in np.linspace(-20, 30, 80):
        h = snow_hour(2, temp, 5, True)
        assert h.rain_mm + h.snowfall_mm == pytest.approx(5)
        assert h.melt_mm + h.rain_mm + h.snow_mm == pytest.approx(7)


def test_basin_point_phase_and_rain_on_preexisting_snow():
    request = series([(1, 10), (1, 4)], True, initial_snow=0)
    first, last = route(request, 2, 100, 4)["series"]
    assert first["rain_on_snow_mm"] == 0 and last["rain_on_snow_mm"] == 2
    assert first["snowfall_mm"] == first["rain_mm"] == 5
    rain = outlook(request)["hourly"][0]["hazards"]["flash_flood"]["metrics"]
    assert rain["snow_water_equivalent_mm"] == first["snow_mm"]
    assert rain["liquid_1h_mm"] == first["rain_mm"] + first["melt_mm"]


def test_outlet_initialization_mass_and_recession():
    request = series([(0, 0)] * 5, True)
    state = route(request, 100, 100, 4, initial_discharge_cms=23)
    flow = np.array([r["discharge_cms"] for r in state["series"]])
    np.testing.assert_allclose(flow, 23 * np.exp(-np.arange(5) / 4))
    assert route(request, 100, 100, 4)["initial_channel_mm"] == 0
    with pytest.raises(ValueError):
        route(request, 100, 100, 4, initial_discharge_cms=-1)
    for mixed in (False, True):
        rng = np.random.default_rng(72)
        request = series(zip(rng.uniform(-4, 8, 168), rng.uniform(0, 4, 168)), mixed)
        result = route(request, 10, 40, 7, initial_discharge_cms=2)
        assert max(abs(r["balance_error_mm"]) for r in result["series"]) < 1e-9

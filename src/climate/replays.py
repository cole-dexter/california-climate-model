"""
Historical California extreme weather & wildfire event replay benchmarks.

Allows homelab users to replay iconic California events hour-by-hour through
the atmospheric physics, Canadian FWI, and Rothermel fire spread engines and
compare model outputs against documented historical observations.
"""

from datetime import datetime, timedelta
from typing import Dict, Any, List

from .models import GeographicPoint, AtmosphericConditions
from .observatory import PACIFIC, location, weather_values
from ..fire_risk.fire_indices import evaluate_fire_weather_indices, calculate_rothermel_spread


HISTORICAL_EVENTS: Dict[str, Dict[str, Any]] = {
    "camp_fire_2018": {
        "id": "camp_fire_2018",
        "name": "2018 Camp Fire (Paradise / Jarbo Gap, Butte County)",
        "date": "2018-11-08",
        "start_iso": "2018-11-08T06:00:00",
        "latitude": 39.8103,
        "longitude": -121.4358,
        "elevation_m": 670.0,
        "vegetation_type": "coniferous_forest",
        "days_since_rain": 45,
        "documented_outcome": {
            "total_acres": 153336,
            "first_12hr_acres": 70000,
            "peak_gust_ms": 23.2,
            "min_rh_pct": 10.0,
            "cause": "Jarbo Gap NE Diablo/foehn winds + 215-day dry spell",
        },
        # 12-hour progression of documented Jarbo Gap RAWS-like conditions
        "hourly_weather": [
            {"hour": 0, "temp": 12.2, "rh": 22.0, "wind": 14.5, "dir": 45.0, "precip": 0.0},
            {"hour": 1, "temp": 13.0, "rh": 19.0, "wind": 16.5, "dir": 48.0, "precip": 0.0},
            {"hour": 2, "temp": 14.4, "rh": 16.0, "wind": 18.0, "dir": 50.0, "precip": 0.0},
            {"hour": 3, "temp": 16.1, "rh": 14.0, "wind": 19.5, "dir": 50.0, "precip": 0.0},
            {"hour": 4, "temp": 17.8, "rh": 12.0, "wind": 18.5, "dir": 52.0, "precip": 0.0},
            {"hour": 5, "temp": 19.4, "rh": 11.0, "wind": 17.0, "dir": 50.0, "precip": 0.0},
            {"hour": 6, "temp": 20.5, "rh": 10.0, "wind": 16.0, "dir": 48.0, "precip": 0.0},
            {"hour": 7, "temp": 21.1, "rh": 10.0, "wind": 15.5, "dir": 45.0, "precip": 0.0},
            {"hour": 8, "temp": 21.0, "rh": 11.0, "wind": 14.8, "dir": 45.0, "precip": 0.0},
            {"hour": 9, "temp": 19.8, "rh": 13.0, "wind": 14.0, "dir": 42.0, "precip": 0.0},
            {"hour": 10, "temp": 18.2, "rh": 15.0, "wind": 13.5, "dir": 40.0, "precip": 0.0},
            {"hour": 11, "temp": 16.5, "rh": 17.0, "wind": 13.0, "dir": 40.0, "precip": 0.0},
        ],
    },
    "woolsey_fire_2018": {
        "id": "woolsey_fire_2018",
        "name": "2018 Woolsey Fire (Santa Monica Mountains / Malibu)",
        "date": "2018-11-08",
        "start_iso": "2018-11-08T14:00:00",
        "latitude": 34.2350,
        "longitude": -118.7010,
        "elevation_m": 420.0,
        "vegetation_type": "chaparral",
        "days_since_rain": 50,
        "documented_outcome": {
            "total_acres": 96949,
            "first_12hr_acres": 35000,
            "peak_gust_ms": 22.4,
            "min_rh_pct": 8.0,
            "cause": "Strong Santa Ana offshore winds pushing chaparral fire to Pacific Ocean",
        },
        "hourly_weather": [
            {"hour": 0, "temp": 24.0, "rh": 12.0, "wind": 13.5, "dir": 35.0, "precip": 0.0},
            {"hour": 1, "temp": 23.5, "rh": 11.0, "wind": 15.0, "dir": 35.0, "precip": 0.0},
            {"hour": 2, "temp": 22.0, "rh": 10.0, "wind": 16.5, "dir": 30.0, "precip": 0.0},
            {"hour": 3, "temp": 20.8, "rh": 9.0, "wind": 17.5, "dir": 25.0, "precip": 0.0},
            {"hour": 4, "temp": 19.5, "rh": 9.0, "wind": 18.2, "dir": 25.0, "precip": 0.0},
            {"hour": 5, "temp": 18.8, "rh": 8.0, "wind": 18.8, "dir": 20.0, "precip": 0.0},
            {"hour": 6, "temp": 18.5, "rh": 8.0, "wind": 19.0, "dir": 20.0, "precip": 0.0},
            {"hour": 7, "temp": 18.2, "rh": 9.0, "wind": 18.0, "dir": 25.0, "precip": 0.0},
            {"hour": 8, "temp": 18.0, "rh": 10.0, "wind": 17.0, "dir": 30.0, "precip": 0.0},
            {"hour": 9, "temp": 18.5, "rh": 10.0, "wind": 16.0, "dir": 30.0, "precip": 0.0},
            {"hour": 10, "temp": 19.5, "rh": 9.0, "wind": 15.5, "dir": 35.0, "precip": 0.0},
            {"hour": 11, "temp": 21.0, "rh": 9.0, "wind": 15.0, "dir": 35.0, "precip": 0.0},
        ],
    },
    "august_complex_2020": {
        "id": "august_complex_2020",
        "name": "2020 August Complex Heat Dome & Dry Lightning Siege",
        "date": "2020-08-16",
        "start_iso": "2020-08-16T12:00:00",
        "latitude": 39.7760,
        "longitude": -122.6730,
        "elevation_m": 1250.0,
        "vegetation_type": "coniferous_forest",
        "days_since_rain": 65,
        "documented_outcome": {
            "total_acres": 1032648,
            "peak_temp_c": 41.5,
            "min_rh_pct": 11.0,
            "cause": "Historic heat dome + 14,000+ dry lightning strikes across Northern CA",
        },
        "hourly_weather": [
            {"hour": 0, "temp": 34.5, "rh": 18.0, "wind": 6.0, "dir": 210.0, "precip": 0.0},
            {"hour": 1, "temp": 36.8, "rh": 15.0, "wind": 7.5, "dir": 205.0, "precip": 0.0},
            {"hour": 2, "temp": 38.9, "rh": 13.0, "wind": 9.0, "dir": 200.0, "precip": 0.0},
            {"hour": 3, "temp": 40.2, "rh": 12.0, "wind": 10.5, "dir": 195.0, "precip": 0.0},
            {"hour": 4, "temp": 41.0, "rh": 11.0, "wind": 11.5, "dir": 190.0, "precip": 0.0},
            {"hour": 5, "temp": 39.5, "rh": 12.0, "wind": 12.0, "dir": 190.0, "precip": 0.0},
            {"hour": 6, "temp": 37.0, "rh": 15.0, "wind": 10.0, "dir": 200.0, "precip": 0.0},
            {"hour": 7, "temp": 33.5, "rh": 19.0, "wind": 8.5, "dir": 210.0, "precip": 0.0},
        ],
    },
    "atmospheric_river_2023": {
        "id": "atmospheric_river_2023",
        "name": "January 2023 Atmospheric River Parade (Sierra / Bay Area)",
        "date": "2023-01-09",
        "start_iso": "2023-01-09T06:00:00",
        "latitude": 39.2774,
        "longitude": -120.7099,
        "elevation_m": 1609.0,
        "vegetation_type": "coniferous_forest",
        "days_since_rain": 0,
        "documented_outcome": {
            "total_precip_mm_24h": 145.0,
            "peak_gust_ms": 21.0,
            "cause": "Category AR4 Pineapple Express driving heavy orographic Sierra precipitation",
        },
        "hourly_weather": [
            {"hour": 0, "temp": 2.5, "rh": 94.0, "wind": 11.0, "dir": 210.0, "precip": 8.5},
            {"hour": 1, "temp": 2.8, "rh": 96.0, "wind": 13.5, "dir": 212.0, "precip": 12.0},
            {"hour": 2, "temp": 3.0, "rh": 98.0, "wind": 15.0, "dir": 215.0, "precip": 16.5},
            {"hour": 3, "temp": 2.6, "rh": 98.0, "wind": 16.2, "dir": 215.0, "precip": 18.0},
            {"hour": 4, "temp": 1.8, "rh": 97.0, "wind": 14.5, "dir": 220.0, "precip": 14.0},
            {"hour": 5, "temp": 0.8, "rh": 96.0, "wind": 12.0, "dir": 225.0, "precip": 10.5},
        ],
    },
}


def list_historical_replays() -> List[Dict[str, Any]]:
    """List available historical California extreme event replays."""
    return [
        {
            "id": ev["id"],
            "name": ev["name"],
            "date": ev["date"],
            "latitude": ev["latitude"],
            "longitude": ev["longitude"],
            "vegetation_type": ev["vegetation_type"],
            "documented_outcome": ev["documented_outcome"],
        }
        for ev in HISTORICAL_EVENTS.values()
    ]


def run_historical_replay(event_id: str) -> Dict[str, Any]:
    """
    Replay a documented California extreme event hour-by-hour through the
    Canadian FWI, Fosberg FFWI, HDW, and Rothermel fire spread engines.
    """
    if event_id not in HISTORICAL_EVENTS:
        raise KeyError(f"Unknown replay event '{event_id}'. Available: {list(HISTORICAL_EVENTS.keys())}")

    ev = HISTORICAL_EVENTS[event_id]
    pt = GeographicPoint(ev["latitude"], ev["longitude"], ev["elevation_m"])
    start_dt = datetime.fromisoformat(ev["start_iso"]).replace(tzinfo=PACIFIC)
    site = location(pt)
    # The event series supplies the weather independent of modeled climate zones.
    site.pop("climate_zone")
    site["vegetation_type"] = ev["vegetation_type"]

    timeline: List[Dict[str, Any]] = []
    peak_fwi = 0.0
    peak_ffwi = 0.0
    peak_intensity = 0.0
    red_flag_hours = 0
    rain = 0.0

    for step in ev["hourly_weather"]:
        ts = start_dt + timedelta(hours=step["hour"])
        cond = AtmosphericConditions(
            temperature=step["temp"],
            humidity=step["rh"],
            pressure=1012.0 if step["precip"] == 0 else 996.0,
            wind_speed=step["wind"],
            wind_direction=step["dir"],
            precipitation=step["precip"],
            cloud_cover=95.0 if step["precip"] > 0 else 10.0,
            visibility=2.5 if step["precip"] > 5 else 18.0,
            uv_index=2.0 if step["precip"] > 0 else 6.0,
        )
        # All replay sequences are shorter than one day. Count the rain that
        # actually fell in this reconstruction, including the selected hour.
        rain += cond.precipitation
        indices = evaluate_fire_weather_indices(
            cond, month=ts.month, days_since_rain=ev["days_since_rain"], rain_24h_mm=rain,
        )
        spread = calculate_rothermel_spread(
            pt,
            cond,
            vegetation_type=ev["vegetation_type"],
            fuel_moisture_pct=max(3.0, min(28.0, 2.5 + 0.16 * step["rh"])),
            slope_deg=site["slope_deg"],
            time_hours=1.0,
            days_since_rain=ev["days_since_rain"],
            month=ts.month,
        )

        peak_fwi = max(peak_fwi, indices.fwi)
        peak_ffwi = max(peak_ffwi, indices.fosberg_ffwi)
        peak_intensity = max(peak_intensity, spread["byram_intensity_kw_m"])
        if indices.red_flag_warning:
            red_flag_hours += 1

        timeline.append({
            "hour": step["hour"],
            "timestamp": ts.isoformat(),
            **weather_values(cond),
            "critical_fire_weather": indices.red_flag_warning,
            "days_since_rain": ev["days_since_rain"],
            "rain_24h_mm": round(rain, 2),
            "ffmc": indices.ffmc,
            "dmc": indices.dmc,
            "dc": indices.dc,
            "fwi": indices.fwi,
            "fosberg_ffwi": indices.fosberg_ffwi,
            "hdw_index": indices.hdw_index,
            "red_flag_warning": indices.red_flag_warning,
            "rothermel_spread_rate_ms": spread["spread_rate_ms"],
            "flame_length_m": spread["flame_length_m"],
            "suppression_difficulty": spread["suppression_difficulty"],
        })

    return {
        "event_id": ev["id"],
        "name": ev["name"],
        "date": ev["date"],
        "status": "historical",
        "source": "Historical event reconstruction",
        "location": site,
        "documented_outcome": ev["documented_outcome"],
        "model_summary": {
            "hours_replayed": len(timeline),
            "peak_fwi": round(peak_fwi, 2),
            "peak_fosberg_ffwi": round(peak_ffwi, 2),
            "peak_byram_intensity_kw_m": round(peak_intensity, 1),
            "red_flag_hours": red_flag_hours,
        },
        "timeline": timeline,
    }

"""
Command-line interface for the California Climate Model.

Run atmospheric diagnostics, forecasts, Canadian FWI wildfire risk assessments,
and Rothermel fire spread simulations directly from the terminal.
"""

import json
from datetime import datetime
import click

from .climate.models import GeographicPoint, ClimateScenario
from .climate.weather_engine import WeatherSimulationEngine
from .fire_risk.fire_risk_engine import FireRiskEngine


@click.group()
@click.version_option(version="2.0.0")
def cli() -> None:
    """California Climate & Wildfire Modeling CLI."""


@cli.command()
@click.option("--lat", type=float, required=True, help="Latitude in degrees (e.g. 34.05)")
@click.option("--lon", type=float, required=True, help="Longitude in degrees (e.g. -118.24)")
@click.option(
    "--scenario",
    type=click.Choice([s.value for s in ClimateScenario]),
    default=ClimateScenario.BASELINE.value,
    help="Weather or CMIP6 climate scenario",
)
@click.option("--timestamp", type=str, default=None, help="ISO 8601 timestamp (default: now)")
def diagnostics(lat: float, lon: float, scenario: str, timestamp: str) -> None:
    """Compute full atmospheric physics diagnostics for a California coordinate."""
    engine = WeatherSimulationEngine(seed=42)
    dt = datetime.fromisoformat(timestamp) if timestamp else datetime.now()
    result = engine.get_point_diagnostics(GeographicPoint(lat, lon), dt, scenario=scenario)
    click.echo(json.dumps(result, indent=2))


@cli.command("fire-risk")
@click.option("--lat", type=float, required=True, help="Latitude in degrees")
@click.option("--lon", type=float, required=True, help="Longitude in degrees")
@click.option(
    "--scenario",
    type=click.Choice([s.value for s in ClimateScenario]),
    default=ClimateScenario.BASELINE.value,
    help="Weather or CMIP6 scenario",
)
@click.option("--days-since-rain", type=int, default=21, help="Days since last significant rain")
@click.option("--month", type=int, default=10, help="Month of year (1-12)")
def fire_risk(lat: float, lon: float, scenario: str, days_since_rain: int, month: int) -> None:
    """Evaluate Canadian FWI, Fosberg FFWI, HDW, Red Flag Warning, and ML wildfire risk."""
    weather_engine = WeatherSimulationEngine(seed=42)
    fire_engine = FireRiskEngine()
    dt = datetime.now().replace(month=month, day=15, hour=15, minute=0, second=0, microsecond=0)

    elev = weather_engine._estimate_elevation(lat, lon)
    pt = GeographicPoint(lat, lon, elev)
    cond = weather_engine.simulate_weather_conditions(pt, dt, scenario=scenario)
    assessment = fire_engine.assess_fire_risk(pt, cond, days_since_rain=days_since_rain, assessment_time=dt)

    output = {
        "location": {"lat": lat, "lon": lon, "elevation_m": round(elev, 1)},
        "scenario": scenario,
        "vegetation_type": assessment.vegetation_type,
        "risk_level": assessment.risk_level.value,
        "risk_score": assessment.risk_score,
        "ml_risk_score": assessment.ml_risk_score,
        "weather": {
            "temperature_c": cond.temperature,
            "humidity_pct": cond.humidity,
            "wind_speed_ms": cond.wind_speed,
            "vpd_kpa": round(cond.vpd_kpa, 3),
        },
        "fire_indices": {
            "fwi": assessment.fire_indices.fwi,
            "ffmc": assessment.fire_indices.ffmc,
            "dmc": assessment.fire_indices.dmc,
            "dc": assessment.fire_indices.dc,
            "fosberg_ffwi": assessment.fire_indices.fosberg_ffwi,
            "hdw_index": assessment.fire_indices.hdw_index,
            "red_flag_warning": assessment.fire_indices.red_flag_warning,
        },
        "recommendations": assessment.recommendations,
    }
    click.echo(json.dumps(output, indent=2))


@cli.command("spread")
@click.option("--lat", type=float, required=True, help="Ignition latitude")
@click.option("--lon", type=float, required=True, help="Ignition longitude")
@click.option("--scenario", type=click.Choice([s.value for s in ClimateScenario]), default="santa_ana")
@click.option("--hours", type=float, default=6.0, help="Spread duration in hours")
def spread(lat: float, lon: float, scenario: str, hours: float) -> None:
    """Predict Rothermel (1972) elliptical fire spread and Byram intensity."""
    weather_engine = WeatherSimulationEngine(seed=42)
    fire_engine = FireRiskEngine()
    dt = datetime.now().replace(month=10, day=15, hour=15, minute=0, second=0, microsecond=0)

    elev = weather_engine._estimate_elevation(lat, lon)
    pt = GeographicPoint(lat, lon, elev)
    cond = weather_engine.simulate_weather_conditions(pt, dt, scenario=scenario)
    res = fire_engine.predict_fire_spread(pt, cond, time_hours=hours)
    res.pop("ignition_point", None)
    res.pop("perimeter_geojson", None)
    click.echo(json.dumps(res, indent=2))


@cli.command("backtest")
def backtest() -> None:
    """Run the 10-fire historical California wildfire accuracy backtest."""
    from .fire_risk.backtest import run_california_wildfire_backtest

    result = run_california_wildfire_backtest()
    s = result["summary"]
    click.echo("=== California Wildfire Historical Backtest (10 Fires, 2017-2024) ===")
    click.echo(
        f"Log10 R²: {s['r2_log10_acres']} | Pearson r: {s['pearson_r_log10_acres']} | "
        f"Log10 RMSE: {s['log10_rmse']}"
    )
    click.echo(
        f"Factor-of-2 Accuracy: {s['factor_of_2_accuracy_pct']}% | "
        f"Factor-of-3 Accuracy: {s['factor_of_3_accuracy_pct']}% | "
        f"Risk Accuracy: {s['risk_level_accuracy_pct']}% | "
        f"Red Flag Accuracy: {s['red_flag_accuracy_pct']}%\n"
    )
    for b in result["benchmarks"]:
        click.echo(
            f"{b['id']:24s} | obs={b['observed_acres']:8.0f} ac | pred={b['predicted_acres']:8.0f} ac "
            f"({b['pred_to_obs_ratio']:4.2f}x) | {b['crown_fire_regime']:13s} | spot={b['peak_spotting_km']:4.2f} km"
        )


if __name__ == "__main__":
    cli()

"""
Command-line interface for the California Climate Model.

Run atmospheric diagnostics, forecasts, Canadian FWI wildfire risk assessments,
and Rothermel fire spread simulations directly from the terminal.
"""

import json
from datetime import datetime
import click

from . import __version__
from .climate.models import GeographicPoint, ClimateScenario
from .climate.weather_engine import WeatherSimulationEngine
from .fire_risk.fire_risk_engine import FireRiskEngine


@click.group()
@click.version_option(version=__version__)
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
    """Evaluate Canadian FWI, Fosberg FFWI, HDW, critical fire weather, and ML wildfire risk."""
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
            "critical_fire_weather": assessment.fire_indices.red_flag_warning,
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
@click.option("--include-controls", is_flag=True, help="Score both control cases alongside the wildfires.")
@click.option("--output", type=click.Path(dir_okay=False), help="Write the complete validation results to a JSON file.")
def backtest(include_controls: bool, output: str) -> None:
    """Run historical area tests and summarize the separate discovery and final-size evaluations."""
    from .fire_risk.occurrence import get_occurrence_summary
    from .fire_risk.severity import summary as severity_summary
    from .fire_risk.backtest import run_california_wildfire_backtest

    result = run_california_wildfire_backtest()
    s = result["summary" if include_controls else "fire_summary"]
    starts = get_occurrence_summary()
    sizes = severity_summary()
    from .climate.hazard_validation import hazard_validation
    from .fire_risk.report_timing import report_timing_study
    from .fire_risk.resolution_study import resolution_study
    from .fire_risk.prospective import station_skill

    timed = report_timing_study()
    grids = resolution_study()
    hazards = hazard_validation()
    stations = station_skill()
    size_study = severity_summary(with_size=True)
    from .climate.validation_policy import research_results
    studies = research_results()
    for entry in studies["candidate_checks"]["candidates"]:
        click.echo(f"Research | {entry['name']} | {entry['status']}")
    if output:
        with open(output, "w", encoding="utf-8") as f:
            json.dump({
                "growth": result, "discovery": starts, "final_size": sizes, "version": __version__,
                "report_timing": timed, "resolution": grids, "hazards": hazards,
                "station_skill": stations, "discovery_size": size_study, **studies,
            }, f, indent=2, allow_nan=False)
            f.write("\n")
    click.echo(f"Matched agency updates | {timed['summary']['paired_count']} paired reports "
               f"| {timed['summary']['excluded_count']} excluded")
    click.echo(f"Replay resolution | {len(grids['events'])} events | {grids['status']} | sensitivity only")
    click.echo(f"Hourly hazards | {hazards['status']} | {hazards.get('matched_hours', 0)} matched station-hours")
    click.echo(f"Reported out | {size_study['test_events']} of {size_study['test_n']} reached 100 acres "
               "| incident size proxy")
    m = starts["metrics"]
    click.echo(f"Discovery, 2026  | {m['n']} station-days | AUC {m['auc']:.3f} vs {starts['baseline']['auc']:.3f}"
               f" seasonal | mean {m['mean_prediction']:.1%} vs {m['observed']:.1%} observed")
    click.echo(f"Final size, 2026 | {sizes['test_events']} of {sizes['test_n']} reached 100 acres"
               f" | AUC {sizes['auc']:.3f} | selected WFIGS reports only")
    wc = result["weather_comparison"]
    click.echo(f"Growth, 2003–2025 | {s['total_fires_tested']} cases | {wc['observed']['total_fires_tested']} station series"
               f" | {wc['documented_start_count']} documented starts | {wc['forecast']['total_fires_tested']} HRRR pairs")
    click.echo("Archive areas are provisional targets. Reconstruction metrics do not verify advance warning skill.")
    click.echo(
        f"Log10 R²: {s['r2_log10_acres']} | Pearson r: {s['pearson_r_log10_acres']} | "
        f"Spearman ρ: {s['spearman_rho']} | Log10 RMSE: {s['log10_rmse']} | "
        f"Median Factor Error: {s['median_factor_error']}x"
    )
    click.echo(
        f"Factor-of-2: {s['factor_of_2_accuracy_pct']}% | "
        f"Factor-of-3: {s['factor_of_3_accuracy_pct']}% | "
        f"Exact risk tier: {s['risk_level_accuracy_pct']}% | "
        f"Within one tier: {s['risk_level_within_one_pct']}% | Critical weather: {s['red_flag_accuracy_pct']}%\n"
    )
    for b in result["benchmarks"]:
        if b["is_control"] and not include_controls:
            continue
        click.echo(
            f"{b['id']:28s} | target={b['observed_acres']:7.0f} | pred={b['predicted_acres']:7.0f} "
            f"({b['pred_to_obs_ratio']:4.2f}x) | {b['weather_source']} | {b['target_status']} | "
            f"H={b['peak_haines_index']} ERC={b['peak_erc_index']:5.1f} PyroCb={str(b['pyrocb_potential']):5s}"
        )


@cli.command("prospective")
@click.argument("operation", type=click.Choice(["issue", "verify", "summary"]))
def prospective(operation: str) -> None:
    """Record next-day forecasts, verify due outcomes or summarize the local observations."""
    import httpx
    from sqlalchemy.exc import SQLAlchemyError
    from .db.database import get_session, init_db
    from .fire_risk.prospective import issue, scorecard, verify

    try:
        init_db()
        with get_session() as session:
            if operation == "summary":
                result = scorecard(session)
            else:
                with httpx.Client(timeout=45, follow_redirects=True) as client:
                    result = (issue if operation == "issue" else verify)(session, client)
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, SQLAlchemyError) as exc:
        raise click.ClickException(f"Could not {operation} forecasts. {exc}") from exc
    click.echo(json.dumps(result, indent=2, allow_nan=False))
    if result.get("pending_errors"):
        raise click.ClickException("Some days are still pending. Retry verification later.")


@cli.command("home-watch")
@click.option("--interval", type=click.IntRange(300, 86400), help="Repeat after this many seconds. Omit for one pass.")
@click.option(
    "--notify", is_flag=True, envvar="HOME_NOTIFY", help="Send eligible monitor alerts to configured channels."
)
@click.option("--ledger", is_flag=True, envvar="HOME_LEDGER", help="Also keep separate experimental forecasts.")
def home_watch(interval, notify, ledger):
    """Check enabled monitors, with no notifications unless explicitly requested."""
    import httpx
    from sqlalchemy.exc import SQLAlchemyError
    from .utils.home_watch import run

    try:
        run(interval=interval or 0, notify=notify, ledger=ledger, emit=click.echo)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    except (SQLAlchemyError, OSError, httpx.HTTPError) as exc:
        raise click.ClickException("A home watch check failed") from exc


@cli.command("local-ledger")
@click.argument("operation", type=click.Choice(["issue", "verify", "report"]))
def local_ledger(operation):
    """Archive fixed 12 UTC discovery outlooks or verify them seven days after the window ends."""
    import httpx
    from sqlalchemy.exc import SQLAlchemyError
    from .db.database import get_session, init_db
    from .fire_risk import local_archive

    try:
        init_db()
        with get_session() as session:
            if operation == "issue":
                result = local_archive.issue(session)
            elif operation == "report":
                result = local_archive.report(session)
            else:
                with httpx.Client(timeout=25) as client:
                    result = local_archive.verify(session, client)
    except SQLAlchemyError as exc:
        raise click.ClickException("Local outlook database unavailable") from exc
    click.echo(json.dumps(result, indent=2, allow_nan=False))
    if (operation == "issue" and result["status"] not in ("saved", "existing")) or any(
        row["status"] == "pending_review" for row in result.get("results", [])
    ):
        raise click.ClickException("Outlook not recorded or verification pending. Check the status above.")


if __name__ == "__main__":
    cli()

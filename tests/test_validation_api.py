"""Verify the public study endpoints and the combined offline export."""

import json

from click.testing import CliRunner
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src import __version__
from src.api.main import app
from src.api.routes import validation
from src.cli import cli
from src.db.database import get_session, init_db


def test_studies_and_command_agree(tmp_path):
    report_path = tmp_path / "study.json"
    result = CliRunner().invoke(cli, ["backtest", "--output", str(report_path)])
    assert result.exit_code == 0, result.exception
    report = json.loads(report_path.read_text())
    assert report["version"] == __version__
    assert report["growth"]["fire_summary"]["total_fires_tested"] == 30
    assert "prospective" not in report
    client = TestClient(app)
    for section in ["hazards", "resolution", "report_timing", "station_skill",
                    "calibration", "perimeters", "candidate_checks"]:
        reply = client.get("/api/v1/validation/" + section.replace("_", "-"))
        assert reply.status_code == 200
        assert reply.json() == report[section]
    assert client.get("/api/v1/hazard-evidence/forecast-skill").json() == report["forecast_skill"]
    assert client.get("/api/v1/severity/summary?with_size=true").json() == report["discovery_size"]


def test_geojson_replay_and_input_validation():
    client = TestClient(app)
    url = "/api/v1/validation/resolution/camp_fire_2018"
    data = client.get(url).json()
    assert data["type"] == "FeatureCollection"
    assert len(data["features"]) == 11
    info = data["features"][1]["properties"]
    assert info["cell_size_m"] == 40 and info["terrain"] == "mapped"
    assert info["modeled"] and not info["boundary_reached"]
    assert client.get(url + "?terrain=real").status_code == 422
    assert client.get(url + "?cell_size_m=80").status_code == 422
    assert client.get(url + "_missing").status_code == 404


def test_prospective_endpoint_is_read_only_and_separate(tmp_path, monkeypatch):
    db = create_engine("sqlite:///" + str(tmp_path / "prospective.db"))
    init_db(db)
    factory = sessionmaker(bind=db)
    monkeypatch.setattr(validation, "get_session", lambda: get_session(factory))
    client = TestClient(app)
    url = "/api/v1/validation/prospective"
    assert client.post(url).status_code == 405
    reply = client.get(url)
    assert reply.status_code == 200
    assert reply.json()["metrics"] == []
    assert reply.json()["issued"] == 0
    db.dispose()

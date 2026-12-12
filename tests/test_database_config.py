"""Database settings can use cluster secrets without embedding them in a URI."""

from secrets import token_urlsafe

from sqlalchemy.engine import make_url

from src.db import database
from src.utils.config import ClimateModelConfig


def test_separate_postgres_secret(monkeypatch):
    password = token_urlsafe() + "/?#:%@"
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    settings = ClimateModelConfig(_env_file=None)
    monkeypatch.setattr(database, "config", settings)
    engine = database._build_engine("postgresql+psycopg://climate@postgres:5432/climate_model")
    assert engine.url.password == password
    assert "postgres_password" not in settings.model_dump()
    assert password not in repr(settings)
    assert password not in str(engine.url)
    assert engine.url.host == "postgres"


def test_preserve_explicit_credentials_and_sqlite(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", token_urlsafe())
    monkeypatch.setattr(database, "config", ClimateModelConfig(_env_file=None))
    explicit = make_url("postgresql+psycopg://climate@localhost/climate_model").set(password=token_urlsafe())
    assert database._build_engine(explicit.render_as_string(hide_password=False)).url == explicit
    assert database._build_engine("sqlite://").url.password is None

import pytest

from app.config import Config


VALID_DATABASE_URL = (
    "postgresql+psycopg2://hela360:test-password@db:5432/hela360"
)


def production_config(
    monkeypatch,
    *,
    database_url=VALID_DATABASE_URL,
    origins=("https://app.hela360.example",),
):
    config = {
        "APP_ENV": "production",
        "SECRET_KEY": "hela360-flask-test-secret-2026-abcdefghijkl",
        "JWT_SECRET_KEY": "hela360-jwt-test-secret-2026-abcdefghijkl",
        "SQLALCHEMY_DATABASE_URI": database_url,
        "CORS_ALLOWED_ORIGINS": list(origins),
        "DEBUG": True,
    }

    monkeypatch.setenv("SECRET_KEY", config["SECRET_KEY"])
    monkeypatch.setenv("JWT_SECRET_KEY", config["JWT_SECRET_KEY"])
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", ",".join(origins))

    return config


def test_valid_production_configuration_disables_debug(monkeypatch):
    config = production_config(monkeypatch)

    Config.validate(config)

    assert config["DEBUG"] is False


def test_production_allows_explicit_empty_cors_for_same_origin(
    monkeypatch,
):
    config = production_config(monkeypatch, origins=())

    Config.validate(config)

    assert config["CORS_ALLOWED_ORIGINS"] == []


def test_production_rejects_wildcard_cors(monkeypatch):
    config = production_config(monkeypatch, origins=("*",))

    with pytest.raises(RuntimeError, match="wildcard"):
        Config.validate(config)


@pytest.mark.parametrize(
    "database_url",
    [
        "sqlite:///hela360.db",
        "postgresql+psycopg2://",
        "postgresql+psycopg2://hela360@db/hela360",
        "postgresql+psycopg2://hela360:password@/hela360",
        "postgresql+psycopg2://hela360:password@db/",
    ],
)
def test_production_rejects_invalid_postgresql_urls(
    monkeypatch,
    database_url,
):
    config = production_config(
        monkeypatch,
        database_url=database_url,
    )

    with pytest.raises(RuntimeError):
        Config.validate(config)

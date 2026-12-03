import logging

import pytest

from app.config import Settings, get_settings


@pytest.fixture
def no_db_env(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)


def test_database_url_falls_back_to_in_memory_sqlite(no_db_env):
    assert get_settings().database_url == "sqlite://"


def test_settings_class_falls_back_to_in_memory_sqlite(no_db_env):
    assert Settings().database_url == "sqlite://"


def test_database_url_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./some_file.db")
    assert get_settings().database_url == "sqlite:///./some_file.db"


def test_get_settings_is_not_cached(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./first.db")
    first = get_settings().database_url
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./second.db")
    second = get_settings().database_url
    assert first == "sqlite:///./first.db"
    assert second == "sqlite:///./second.db"


def test_settings_has_only_the_database_url_field():
    assert set(Settings.model_fields) == {"database_url"}


def test_fallback_logs_exactly_one_warning_on_app_config_logger(no_db_env, caplog):
    with caplog.at_level(logging.WARNING, logger="app.config"):
        get_settings()
    warnings = [
        r for r in caplog.records
        if r.name == "app.config" and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert warnings[0].getMessage().strip() != ""


def test_no_warning_when_database_url_is_set(monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./configured.db")
    with caplog.at_level(logging.DEBUG, logger="app.config"):
        get_settings()
    warnings = [
        r for r in caplog.records
        if r.name == "app.config" and r.levelno >= logging.WARNING
    ]
    assert warnings == []


def test_configured_url_is_never_written_to_the_log(monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./hunter2_secret_marker.db")
    with caplog.at_level(logging.DEBUG):
        get_settings()
    assert "hunter2_secret_marker" not in caplog.text

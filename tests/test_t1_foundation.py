import logging

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.db import migrations
from app.db.migrations import run_migrations
from app.db.models import SchemaMigration, Task
from app.db.session import SessionLocal, engine, get_session, is_sqlite_memory, make_engine
from app.errors import NotFoundError, RuleError


@pytest.fixture
def fresh_db() -> None:
    engine.dispose()
    run_migrations(engine)
    yield
    engine.dispose()


# ---- config ----

def test_settings_fallback_warns(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with caplog.at_level(logging.WARNING, logger="app.config"):
        settings = Settings()
    assert settings.database_url == "sqlite://"
    assert len([r for r in caplog.records if r.name == "app.config"]) == 1


def test_settings_reads_env_without_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///other.db")
    with caplog.at_level(logging.WARNING, logger="app.config"):
        assert get_settings().database_url == "sqlite:///other.db"
    assert not caplog.records


def test_get_settings_is_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///a.db")
    first = get_settings().database_url
    monkeypatch.setenv("DATABASE_URL", "sqlite:///b.db")
    assert first != get_settings().database_url


# ---- errors ----

def test_rule_error_carries_field() -> None:
    err = RuleError("title", "title must be 1 to 200 characters long")
    assert err.field == "title"
    assert err.message == "title must be 1 to 200 characters long"
    assert str(err) == err.message


def test_not_found_error_defaults() -> None:
    err = NotFoundError()
    assert err.message == "task was not found"
    assert err.field == "id"
    assert str(err) == "task was not found"


def test_not_found_error_custom() -> None:
    err = NotFoundError("nope", "other")
    assert (err.message, err.field) == ("nope", "other")


# ---- engine ----

def test_is_sqlite_memory() -> None:
    assert is_sqlite_memory("sqlite://")
    assert is_sqlite_memory("sqlite:///:memory:")
    assert not is_sqlite_memory("sqlite:///file.db")


def test_make_engine_memory_uses_static_pool() -> None:
    assert isinstance(make_engine("sqlite://").pool, StaticPool)


def test_make_engine_file_uses_plain_pool(tmp_path) -> None:
    eng = make_engine(f"sqlite:///{tmp_path / 'x.db'}")
    assert not isinstance(eng.pool, StaticPool)


# ---- migrations ----

def test_migration_creates_table_and_indexes() -> None:
    eng = make_engine("sqlite://")
    run_migrations(eng)
    insp = inspect(eng)
    assert "tasks" in insp.get_table_names()
    names = {ix["name"] for ix in insp.get_indexes("tasks")}
    assert {"ix_tasks_created_at", "ix_tasks_due_date", "ix_tasks_done"} <= names


def test_migrations_run_once() -> None:
    eng = make_engine("sqlite://")
    run_migrations(eng)
    run_migrations(eng)
    with eng.connect() as conn:
        versions = [r[0] for r in conn.execute(select(SchemaMigration.version))]
    assert versions == [1]


def test_failed_step_is_not_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(connection) -> None:
        raise RuntimeError("fail")

    eng = make_engine("sqlite://")
    monkeypatch.setattr(migrations, "MIGRATIONS", [*migrations.MIGRATIONS, (2, boom)])
    with pytest.raises(RuntimeError):
        run_migrations(eng)
    with eng.connect() as conn:
        versions = [r[0] for r in conn.execute(select(SchemaMigration.version))]
    assert versions == [1]


def test_step_one_function_creates_tasks() -> None:
    eng = make_engine("sqlite://")
    with eng.begin() as conn:
        migrations.step_1_create_tasks(conn)
    assert "tasks" in inspect(eng).get_table_names()


def test_applied_versions_empty_before_run() -> None:
    eng = make_engine("sqlite://")
    SchemaMigration.__table__.create(eng)
    assert migrations._applied_versions(eng) == set()


# ---- models and session ----

def test_task_defaults(fresh_db: None) -> None:
    with SessionLocal() as session:
        task = Task(title="a")
        session.add(task)
        session.commit()
        assert task.id == 1
        assert task.done is False
        assert task.due_date is None
        assert task.created_at is not None


def test_ids_are_not_reused(fresh_db: None) -> None:
    with SessionLocal() as session:
        first = Task(title="a")
        session.add(first)
        session.commit()
        session.delete(first)
        session.commit()
        second = Task(title="b")
        session.add(second)
        session.commit()
        assert second.id == 2


def _count() -> int:
    with SessionLocal() as session:
        return session.scalar(select(func.count()).select_from(Task))


def test_get_session_commits_on_success(fresh_db: None) -> None:
    gen = get_session()
    session = next(gen)
    session.add(Task(title="kept"))
    with pytest.raises(StopIteration):
        next(gen)
    assert _count() == 1


def test_get_session_rolls_back_on_error(fresh_db: None) -> None:
    gen = get_session()
    session = next(gen)
    session.add(Task(title="lost"))
    session.flush()
    with pytest.raises(ValueError):
        gen.throw(ValueError("bad"))
    assert _count() == 0

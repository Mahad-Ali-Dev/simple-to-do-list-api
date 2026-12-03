from datetime import date, datetime, timezone

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import migrations
from app.db.migrations import MIGRATIONS, run_migrations
from app.db.models import Base, SchemaMigration, Task
from app.db.session import make_engine


@pytest.fixture
def engine():
    eng = make_engine("sqlite://")
    yield eng
    eng.dispose()


def _versions(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT version FROM schema_migrations ORDER BY version")
        )
        return [r[0] for r in rows]


def _count_tasks(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT COUNT(*) FROM tasks")).scalar()


def test_migrations_list_is_numbered_from_one_in_order():
    versions = [v for v, _ in MIGRATIONS]
    assert versions[0] == 1
    assert versions == sorted(versions)
    assert len(set(versions)) == len(versions)
    assert all(callable(step) for _, step in MIGRATIONS)


def test_run_migrations_creates_tasks_and_schema_migrations_tables(engine):
    run_migrations(engine)
    tables = set(inspect(engine).get_table_names())
    assert {"tasks", "schema_migrations"} <= tables


def test_tasks_table_has_the_expected_columns(engine):
    run_migrations(engine)
    cols = {c["name"]: c for c in inspect(engine).get_columns("tasks")}
    assert set(cols) == {"id", "title", "due_date", "done", "created_at"}
    assert cols["due_date"]["nullable"] is True
    assert cols["title"]["nullable"] is False
    assert cols["done"]["nullable"] is False
    assert cols["created_at"]["nullable"] is False


def test_step_one_creates_the_three_named_indexes(engine):
    run_migrations(engine)
    indexes = {i["name"]: i for i in inspect(engine).get_indexes("tasks")}
    assert {"ix_tasks_created_at", "ix_tasks_due_date", "ix_tasks_done"} <= set(indexes)
    assert indexes["ix_tasks_created_at"]["column_names"] == ["created_at"]
    assert indexes["ix_tasks_due_date"]["column_names"] == ["due_date"]
    assert indexes["ix_tasks_done"]["column_names"] == ["done"]


def test_applied_steps_are_recorded_with_a_time(engine):
    run_migrations(engine)
    assert _versions(engine) == [v for v, _ in MIGRATIONS]
    with engine.connect() as conn:
        nulls = conn.execute(
            text("SELECT COUNT(*) FROM schema_migrations WHERE applied_at IS NULL")
        ).scalar()
    assert nulls == 0


def test_running_twice_is_safe_and_records_each_step_once(engine):
    run_migrations(engine)
    run_migrations(engine)
    assert _versions(engine) == [v for v, _ in MIGRATIONS]


def test_rerunning_keeps_existing_data(engine):
    run_migrations(engine)
    with Session(engine) as s:
        s.add(Task(title="keep me"))
        s.commit()
    run_migrations(engine)
    assert _count_tasks(engine) == 1


def test_a_new_step_runs_once_even_when_migrations_run_repeatedly(engine, monkeypatch):
    calls = []

    def step2(conn):
        calls.append(1)
        conn.execute(text("CREATE TABLE extra_thing (id INTEGER PRIMARY KEY)"))

    monkeypatch.setattr(migrations, "MIGRATIONS", [*MIGRATIONS, (2, step2)])
    run_migrations(engine)
    run_migrations(engine)
    assert len(calls) == 1
    assert _versions(engine) == [1, 2]
    assert "extra_thing" in inspect(engine).get_table_names()


def test_only_missing_steps_run_on_a_database_already_at_step_one(engine, monkeypatch):
    run_migrations(engine)
    calls = []
    monkeypatch.setattr(
        migrations, "MIGRATIONS", [*MIGRATIONS, (2, lambda conn: calls.append(1))]
    )
    run_migrations(engine)
    assert len(calls) == 1
    assert _versions(engine) == [1, 2]


def test_failing_step_is_not_recorded_and_error_propagates(engine, monkeypatch):
    def boom(conn):
        raise RuntimeError("step failed")

    monkeypatch.setattr(migrations, "MIGRATIONS", [*MIGRATIONS, (2, boom)])
    with pytest.raises(RuntimeError):
        run_migrations(engine)
    assert _versions(engine) == [1]


def test_models_declare_the_two_tables_and_no_indexes():
    assert {"tasks", "schema_migrations"} <= set(Base.metadata.tables)
    assert Task.__table__.indexes == set()


def test_new_task_gets_defaults(engine):
    run_migrations(engine)
    with Session(engine) as s:
        task = Task(title="write tests")
        s.add(task)
        s.commit()
        s.refresh(task)
        assert task.id == 1
        assert task.done is False
        assert task.due_date is None
        created = task.created_at
    assert created is not None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    assert abs((datetime.now(timezone.utc) - created).total_seconds()) < 86400


def test_due_date_round_trips(engine):
    run_migrations(engine)
    with Session(engine) as s:
        s.add(Task(title="dated", due_date=date(2030, 1, 2)))
        s.commit()
    with Session(engine) as s:
        assert s.query(Task).one().due_date == date(2030, 1, 2)


def test_title_is_required_by_the_database(engine):
    run_migrations(engine)
    with Session(engine) as s:
        s.add(Task(title=None))
        with pytest.raises(IntegrityError):
            s.commit()


def test_task_ids_are_never_reused_after_delete(engine):
    run_migrations(engine)
    with Session(engine) as s:
        first, second = Task(title="a"), Task(title="b")
        s.add_all([first, second])
        s.commit()
        assert (first.id, second.id) == (1, 2)
        s.delete(second)
        s.commit()
        third = Task(title="c")
        s.add(third)
        s.commit()
        assert third.id == 3


def test_schema_migration_model_maps_to_the_recorded_table(engine):
    run_migrations(engine)
    with Session(engine) as s:
        rows = s.query(SchemaMigration).all()
        assert [r.version for r in rows] == [v for v, _ in MIGRATIONS]
        assert all(r.applied_at is not None for r in rows)

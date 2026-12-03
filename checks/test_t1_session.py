import threading

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import session as session_mod
from app.db.migrations import run_migrations
from app.db.models import Task
from app.db.session import get_session, make_engine
from app.errors import RuleError


@pytest.fixture
def db():
    session_mod.engine.dispose()
    run_migrations(session_mod.engine)
    yield session_mod
    session_mod.engine.dispose()


def _count():
    with session_mod.SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(Task))


# ---- make_engine ----

def test_in_memory_engine_uses_static_pool():
    eng = make_engine("sqlite://")
    try:
        assert isinstance(eng.pool, StaticPool)
    finally:
        eng.dispose()


def test_file_engine_does_not_use_static_pool(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path / 'f.db'}")
    try:
        assert not isinstance(eng.pool, StaticPool)
    finally:
        eng.dispose()


def test_in_memory_engine_shares_one_database_across_threads():
    eng = make_engine("sqlite://")
    try:
        run_migrations(eng)
        with Session(eng) as s:
            s.add(Task(title="from main thread"))
            s.commit()
        result = {}

        def work():
            try:
                with Session(eng) as s:
                    result["count"] = s.scalar(select(func.count()).select_from(Task))
            except Exception as exc:  # pragma: no cover
                result["error"] = exc

        t = threading.Thread(target=work)
        t.start()
        t.join(timeout=30)
        assert "error" not in result
        assert result["count"] == 1
    finally:
        eng.dispose()


# ---- module-level objects ----

def test_module_engine_and_session_factory_exist(db):
    assert "tasks" in inspect(db.engine).get_table_names()
    with db.SessionLocal() as s:
        assert isinstance(s, Session)


def test_session_factory_does_not_expire_objects_on_commit(db):
    with db.SessionLocal() as s:
        task = Task(title="stay loaded")
        s.add(task)
        s.commit()
        assert "title" not in inspect(task).unloaded
        assert task.title == "stay loaded"


def test_session_factory_does_not_autoflush(db):
    with db.SessionLocal() as s:
        s.add(Task(title="pending"))
        assert s.scalar(select(func.count()).select_from(Task)) == 0


# ---- get_session (direct use of the generator) ----

def test_get_session_yields_a_fresh_session_each_time(db):
    g1, g2 = get_session(), get_session()
    s1, s2 = next(g1), next(g2)
    try:
        assert isinstance(s1, Session)
        assert s1 is not s2
    finally:
        g1.close()
        g2.close()


def test_get_session_commits_when_the_request_succeeds(db):
    gen = get_session()
    s = next(gen)
    s.add(Task(title="saved"))
    with pytest.raises(StopIteration):
        next(gen)
    assert _count() == 1


def test_get_session_rolls_back_and_reraises_on_error(db):
    gen = get_session()
    s = next(gen)
    s.add(Task(title="not saved"))
    s.flush()
    with pytest.raises(ValueError):
        gen.throw(ValueError("boom"))
    assert _count() == 0


def test_get_session_rolls_back_on_domain_error_and_keeps_it(db):
    gen = get_session()
    s = next(gen)
    s.add(Task(title="not saved"))
    s.flush()
    with pytest.raises(RuleError) as info:
        gen.throw(RuleError("title", "title must be 1 to 200 characters long"))
    assert info.value.field == "title"
    assert _count() == 0


def test_get_session_closes_the_session_after_success(db):
    gen = get_session()
    s = next(gen)
    task = Task(title="x")
    s.add(task)
    with pytest.raises(StopIteration):
        next(gen)
    # With expire_on_commit=False the committed task stays attached to the
    # session until close() is called, which detaches it.
    assert inspect(task).detached
    assert task not in s


def test_get_session_closes_the_session_after_error(db):
    # Seed a committed task, then load it inside the request session.
    # A rollback keeps loaded objects attached; only close() detaches them.
    with db.SessionLocal() as seed:
        seed.add(Task(title="existing"))
        seed.commit()

    gen = get_session()
    s = next(gen)
    loaded = s.scalars(select(Task)).first()
    assert loaded is not None
    assert inspect(loaded).persistent
    s.add(Task(title="x"))
    s.flush()
    with pytest.raises(RuntimeError):
        gen.throw(RuntimeError("fail"))
    assert inspect(loaded).detached
    assert loaded not in s


def test_earlier_committed_data_survives_a_later_failed_request(db):
    gen = get_session()
    s = next(gen)
    s.add(Task(title="kept"))
    with pytest.raises(StopIteration):
        next(gen)

    gen2 = get_session()
    s2 = next(gen2)
    s2.add(Task(title="dropped"))
    s2.flush()
    with pytest.raises(ValueError):
        gen2.throw(ValueError("x"))

    with db.SessionLocal() as check:
        titles = [t.title for t in check.scalars(select(Task))]
    assert titles == ["kept"]


# ---- get_session as a FastAPI dependency ----

def _build_api():
    api = FastAPI()

    @api.post("/ok")
    def ok(ses: Session = Depends(get_session)):
        ses.add(Task(title="kept"))
        return {"ok": True}

    @api.post("/refuse")
    def refuse(ses: Session = Depends(get_session)):
        ses.add(Task(title="lost"))
        ses.flush()
        raise HTTPException(status_code=400, detail="refused")

    @api.post("/crash")
    def crash(ses: Session = Depends(get_session)):
        ses.add(Task(title="lost too"))
        ses.flush()
        raise RuntimeError("crash")

    return api


def test_dependency_commits_after_successful_request(db):
    client = TestClient(_build_api(), raise_server_exceptions=False)
    assert client.post("/ok").status_code == 200
    assert _count() == 1


def test_dependency_leaves_nothing_after_refused_request(db):
    client = TestClient(_build_api(), raise_server_exceptions=False)
    assert client.post("/refuse").status_code == 400
    assert _count() == 0


def test_dependency_leaves_nothing_after_crashing_request(db):
    client = TestClient(_build_api(), raise_server_exceptions=False)
    assert client.post("/crash").status_code == 500
    assert _count() == 0


def test_dependency_keeps_good_data_and_drops_bad_data_across_requests(db):
    client = TestClient(_build_api(), raise_server_exceptions=False)
    client.post("/ok")
    client.post("/refuse")
    client.post("/ok")
    client.post("/crash")
    assert _count() == 2

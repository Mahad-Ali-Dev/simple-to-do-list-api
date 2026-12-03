import logging
from datetime import date
from typing import Literal, Optional

import pytest
from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from sqlalchemy import inspect, text

from app.errors import NotFoundError, RuleError
from app.main import app

SHAPE_KEYS = {"code", "message", "field"}

CRASH_CAUSE = "SELECT * FROM tasks WHERE token=hunter2 at /home/app/secret_module.py"

PYDANTIC_INTERNALS = [
    "Input should",
    "String should",
    "should have at least",
    "should have at most",
    "value_error",
    "type_error",
    "pydantic",
    "Field required",
]


class _ProbeItem(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    due_date: Optional[date] = None


def _probe_create(item: _ProbeItem):
    return {"title": item.title}


def _probe_list(
    page_size: int = Query(20, ge=1, le=100),
    sort: Literal["created_at", "due_date", "title"] = "created_at",
):
    return {"page_size": page_size, "sort": sort}


def _probe_not_found():
    raise NotFoundError()


def _probe_rule():
    raise RuleError("title", "title must be 1 to 200 characters long")


def _probe_crash():
    raise RuntimeError(CRASH_CAUSE)


@pytest.fixture()
def client():
    """Real app plus temporary probe routes (removed afterwards)."""
    saved = list(app.router.routes)
    app.add_api_route("/t3-probe/items", _probe_create, methods=["POST"])
    app.add_api_route("/t3-probe/list", _probe_list, methods=["GET"])
    app.add_api_route("/t3-probe/not-found", _probe_not_found, methods=["GET"])
    app.add_api_route("/t3-probe/rule", _probe_rule, methods=["GET"])
    app.add_api_route("/t3-probe/crash", _probe_crash, methods=["GET"])
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.router.routes[:] = saved


def _assert_shape(resp, status, code=None, field="__skip__"):
    assert resp.status_code == status
    body = resp.json()
    assert set(body.keys()) == SHAPE_KEYS
    assert isinstance(body["code"], str) and body["code"]
    assert isinstance(body["message"], str) and body["message"]
    if code is not None:
        assert body["code"] == code
    if field != "__skip__":
        assert body["field"] == field
    return body


# ---------- app entry point ----------

def test_app_is_a_fastapi_object_with_debug_off():
    assert isinstance(app, FastAPI)
    assert app.debug is False


def test_startup_runs_migrations_on_empty_database():
    from app.db.session import engine
    from app.db.migrations import run_migrations

    engine.dispose()  # in-memory database is empty again
    try:
        with TestClient(app):
            names = inspect(engine).get_table_names()
            assert "tasks" in names
            assert "schema_migrations" in names
            with engine.connect() as conn:
                versions = [
                    r[0]
                    for r in conn.execute(
                        text("SELECT version FROM schema_migrations")
                    )
                ]
            assert 1 in versions
    finally:
        engine.dispose()
        run_migrations(engine)


def test_startup_twice_is_safe():
    from app.db.session import engine
    from app.db.migrations import run_migrations

    engine.dispose()
    try:
        with TestClient(app):
            pass
        with TestClient(app) as c:
            assert c.get("/health").status_code == 200
    finally:
        engine.dispose()
        run_migrations(engine)


# ---------- health ----------

def test_health_returns_ok_status():
    c = TestClient(app)
    resp = c.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_health_succeeds_with_no_tasks_stored():
    from app.db.session import engine
    from app.db.migrations import run_migrations

    engine.dispose()
    run_migrations(engine)
    resp = TestClient(app).get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_health_does_not_need_the_database_session():
    from app.db.session import get_session

    def broken_session():
        raise RuntimeError("database is down")
        yield  # pragma: no cover

    app.dependency_overrides[get_session] = broken_session
    try:
        resp = TestClient(app, raise_server_exceptions=False).get("/health")
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_health_wrong_method_gives_405_in_standard_shape():
    c = TestClient(app, raise_server_exceptions=False)
    resp = c.post("/health")
    _assert_shape(resp, 405)


# ---------- unknown route / wrong method ----------

def test_unknown_route_gives_404_not_found_in_standard_shape(client):
    resp = client.get("/no-such-route-t3")
    body = _assert_shape(resp, 404, code="not_found")
    assert "detail" not in body


def test_unknown_route_message_does_not_echo_the_path(client):
    resp = client.get("/zzq-secret-path-t3")
    assert "zzq-secret-path-t3" not in resp.text


def test_wrong_method_on_known_route_gives_405_standard_shape(client):
    resp = client.delete("/t3-probe/list")
    body = _assert_shape(resp, 405)
    assert "detail" not in body


# ---------- domain errors ----------

def test_not_found_error_gives_404_not_found_with_id_field(client):
    resp = client.get("/t3-probe/not-found")
    _assert_shape(resp, 404, code="not_found", field="id")


def test_rule_error_gives_422_and_carries_its_field(client):
    resp = client.get("/t3-probe/rule")
    body = _assert_shape(resp, 422, field="title")
    assert "title" in body["message"]


# ---------- validation errors ----------

def test_empty_title_is_validation_error_on_title(client):
    resp = client.post("/t3-probe/items", json={"title": ""})
    body = _assert_shape(resp, 422, code="validation_error", field="title")
    assert "title" in body["message"]
    assert "detail" not in body


def test_title_of_201_characters_names_title_and_does_not_echo_input(client):
    resp = client.post("/t3-probe/items", json={"title": "q" * 201})
    body = _assert_shape(resp, 422, code="validation_error", field="title")
    assert "title" in body["message"]
    assert "q" * 20 not in resp.text


def test_title_of_200_characters_is_accepted(client):
    resp = client.post("/t3-probe/items", json={"title": "q" * 200})
    assert resp.status_code == 200


def test_bad_date_format_names_due_date_and_hides_input(client):
    resp = client.post(
        "/t3-probe/items", json={"title": "Buy milk", "due_date": "31/01/2030"}
    )
    body = _assert_shape(resp, 422, code="validation_error", field="due_date")
    assert "due_date" in body["message"]
    assert "31/01/2030" not in resp.text


def test_page_size_101_names_page_size(client):
    resp = client.get("/t3-probe/list", params={"page_size": 101})
    body = _assert_shape(resp, 422, code="validation_error", field="page_size")
    assert "page_size" in body["message"]


def test_page_size_not_a_number_names_page_size_and_hides_input(client):
    resp = client.get("/t3-probe/list", params={"page_size": "zzqvalue"})
    body = _assert_shape(resp, 422, code="validation_error", field="page_size")
    assert "page_size" in body["message"]
    assert "zzqvalue" not in resp.text


def test_disallowed_sort_value_names_sort_and_hides_input(client):
    resp = client.get("/t3-probe/list", params={"sort": "colour"})
    body = _assert_shape(resp, 422, code="validation_error", field="sort")
    assert "sort" in body["message"]
    assert "colour" not in resp.text


def test_valid_request_still_passes_through_untouched(client):
    resp = client.get("/t3-probe/list", params={"page_size": 100, "sort": "title"})
    assert resp.status_code == 200
    assert resp.json() == {"page_size": 100, "sort": "title"}


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("post", "/t3-probe/items", {"json": {"title": ""}}),
        ("post", "/t3-probe/items", {"json": {"title": "ok", "due_date": "nope"}}),
        ("get", "/t3-probe/list", {"params": {"page_size": 101}}),
        ("get", "/t3-probe/list", {"params": {"sort": "colour"}}),
    ],
)
def test_validation_messages_contain_no_pydantic_internals(
    client, method, path, kwargs
):
    resp = getattr(client, method)(path, **kwargs)
    assert resp.status_code == 422
    message = resp.json()["message"]
    for bad in PYDANTIC_INTERNALS:
        assert bad not in message


# ---------- unexpected crashes ----------

def test_crash_gives_500_standard_shape_with_no_field(client):
    resp = client.get("/t3-probe/crash")
    body = _assert_shape(resp, 500, field=None)
    assert "detail" not in body


def test_crash_response_hides_cause_trace_paths_and_sql(client):
    resp = client.get("/t3-probe/crash")
    assert resp.status_code == 500
    for secret in (
        "hunter2",
        "SELECT",
        "secret_module",
        "/home/app",
        "Traceback",
        "RuntimeError",
        ".py",
    ):
        assert secret not in resp.text


def test_crash_real_cause_is_logged_on_the_server(client, caplog):
    caplog.set_level(logging.WARNING)
    resp = client.get("/t3-probe/crash")
    assert resp.status_code == 500
    assert "hunter2" in caplog.text


def test_app_keeps_working_after_a_crash(client):
    assert client.get("/t3-probe/crash").status_code == 500
    assert client.get("/health").json() == {"status": "ok"}

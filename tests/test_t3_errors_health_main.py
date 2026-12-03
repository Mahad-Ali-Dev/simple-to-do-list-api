import logging
from datetime import date

import pytest
from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import inspect

from app.api import errors
from app.db.session import engine
from app.errors import NotFoundError, RuleError
from app.main import app, create_app

SECRET = "SELECT secret FROM /etc/passwd"


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    due_date: date | None = None


def build_test_app() -> FastAPI:
    test_app = create_app()

    @test_app.post("/t/echo")
    def echo(body: Body) -> dict:
        return body.model_dump(mode="json")

    @test_app.get("/t/list")
    def listing(page_size: int = Query(20, ge=1, le=100)) -> dict:
        return {"page_size": page_size}

    @test_app.get("/t/notfound")
    def notfound() -> None:
        raise NotFoundError()

    @test_app.get("/t/rule")
    def rule() -> None:
        raise RuleError("title", "title must be 1 to 200 characters long")

    @test_app.get("/t/crash")
    def crash() -> None:
        raise RuntimeError(SECRET)

    return test_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(build_test_app(), raise_server_exceptions=False)


def assert_shape(body: dict, code: str, field: str | None) -> None:
    assert set(body) == {"code", "message", "field"}
    assert body["code"] == code
    assert body["field"] == field
    assert isinstance(body["message"], str) and body["message"]


# ---- health and app ----

def test_health_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_works_with_database_unusable(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import session

    def broken() -> None:
        raise AssertionError("database must not be used")

    monkeypatch.setattr(session, "SessionLocal", broken)
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_app_debug_off() -> None:
    assert app.debug is False


def test_startup_runs_migrations() -> None:
    engine.dispose()
    with TestClient(create_app()):
        assert "tasks" in inspect(engine).get_table_names()
    engine.dispose()


# ---- unknown route and wrong method ----

def test_unknown_route(client: TestClient) -> None:
    response = client.get("/nope")
    assert response.status_code == 404
    assert_shape(response.json(), "not_found", None)


def test_wrong_method_keeps_allow_header(client: TestClient) -> None:
    response = client.post("/health")
    assert response.status_code == 405
    assert_shape(response.json(), "method_not_allowed", None)
    assert "GET" in response.headers["allow"]


# ---- validation ----

def test_empty_title_refused(client: TestClient) -> None:
    response = client.post("/t/echo", json={"title": ""})
    assert response.status_code == 422
    body = response.json()
    assert_shape(body, "validation_error", "title")
    assert body["message"] == "title must be 1 to 200 characters long"


def test_long_title_not_echoed(client: TestClient) -> None:
    response = client.post("/t/echo", json={"title": "x" * 201})
    assert response.status_code == 422
    assert "title" in response.json()["message"]
    assert "xxxx" not in response.text


def test_bad_date_names_field_without_echo(client: TestClient) -> None:
    response = client.post("/t/echo", json={"title": "a", "due_date": "31/01/2030"})
    assert response.status_code == 422
    body = response.json()
    assert_shape(body, "validation_error", "due_date")
    assert "due_date" in body["message"]
    assert "31/01/2030" not in response.text


def test_query_limit_names_page_size(client: TestClient) -> None:
    response = client.get("/t/list", params={"page_size": 101})
    assert response.status_code == 422
    body = response.json()
    assert_shape(body, "validation_error", "page_size")
    assert "page_size" in body["message"]


def test_invalid_json(client: TestClient) -> None:
    response = client.post(
        "/t/echo", content="{bad", headers={"content-type": "application/json"}
    )
    assert response.status_code == 422
    assert_shape(response.json(), "validation_error", "body")


def test_extra_field_not_echoed(client: TestClient) -> None:
    response = client.post("/t/echo", json={"title": "a", "colourxyz": 1})
    assert response.status_code == 422
    assert_shape(response.json(), "validation_error", None)
    assert "colourxyz" not in response.text


# ---- domain errors ----

def test_not_found_error(client: TestClient) -> None:
    response = client.get("/t/notfound")
    assert response.status_code == 404
    assert_shape(response.json(), "not_found", "id")


def test_rule_error(client: TestClient) -> None:
    response = client.get("/t/rule")
    assert response.status_code == 422
    body = response.json()
    assert_shape(body, "validation_error", "title")
    assert body["message"] == "title must be 1 to 200 characters long"


# ---- crash ----

def test_crash_hides_cause_and_logs_it(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="app.api.errors"):
        response = client.get("/t/crash")
    assert response.status_code == 500
    assert_shape(response.json(), "internal_error", None)
    for hidden in ("secret", "passwd", "Traceback", "RuntimeError", ".py"):
        assert hidden not in response.text
    assert any(
        record.exc_info and SECRET in str(record.exc_info[1]) for record in caplog.records
    )


# ---- helpers ----

def test_error_body_shape() -> None:
    assert errors.error_body("c", "m", None) == {"code": "c", "message": "m", "field": None}


def test_error_response_status_and_headers() -> None:
    response = errors.error_response(405, "c", "m", headers={"Allow": "GET"})
    assert response.status_code == 405
    assert response.headers["allow"] == "GET"


def test_extract_field_takes_last_text_part() -> None:
    assert errors.extract_field(("body", "title")) == "title"
    assert errors.extract_field(("body", "tags", 0)) == "tags"
    assert errors.extract_field((0,)) is None
    assert errors.extract_field(()) is None


def test_describe_validation_error_cases() -> None:
    assert errors.describe_validation_error({"type": "x", "loc": ("query", "sort")}) == (
        errors.FIELD_MESSAGES["sort"],
        "sort",
    )
    assert errors.describe_validation_error({"type": "x", "loc": ("query", "other")}) == (
        "other is not valid",
        "other",
    )
    assert errors.describe_validation_error({"type": "x", "loc": ()}) == (
        errors.GENERAL_MESSAGE,
        None,
    )
    assert errors.describe_validation_error({"type": "x", "loc": ("body", "a b!")}) == (
        errors.GENERAL_MESSAGE,
        None,
    )
    assert errors.describe_validation_error({"type": "json_invalid", "loc": ("body", 1)}) == (
        errors.INVALID_JSON_MESSAGE,
        "body",
    )

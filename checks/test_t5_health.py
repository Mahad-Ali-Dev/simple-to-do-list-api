import sys
import time

import pytest
from fastapi.testclient import TestClient


def _purge():
    for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    _purge()
    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    _purge()


def test_health_with_no_tasks_returns_200_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert "ok" in str(r.json()).lower()


def test_health_has_no_error_shape(client):
    body = client.get("/health").json()
    assert "code" not in body or body.get("code") == "ok"
    assert "message" not in body or isinstance(body["message"], str)


def test_health_with_tasks_gives_same_reply(client):
    empty = client.get("/health").json()
    client.post("/tasks", json={"title": "x"})
    assert client.get("/health").json() == empty


def test_health_does_not_create_or_change_tasks(client):
    client.get("/health")
    assert client.get("/tasks").json()["total"] == 0


def test_health_answers_under_100_ms(client):
    client.get("/health")  # warm up
    start = time.perf_counter()
    r = client.get("/health")
    elapsed = time.perf_counter() - start
    assert r.status_code == 200
    assert elapsed < 0.1


def test_health_wrong_method_uses_standard_error_shape(client):
    r = client.post("/health")
    assert r.status_code == 405
    assert set(r.json()) == {"code", "message", "field"}

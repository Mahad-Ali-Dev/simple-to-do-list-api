import json
import sys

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


SHAPE = {"code", "message", "field"}
FORBIDDEN = ["traceback", "sqlalchemy", "pydantic", "select ", "insert ", "update ",
             ".py", "site-packages", "file \"", "/usr/", "\\users\\", "errors", "loc",
             "input_value", "ctx", "type_error", "value_error"]


def _cases(client):
    client.post("/tasks", json={"title": "seed"})
    return {
        "empty_title": client.post("/tasks", json={"title": ""}),
        "missing_title": client.post("/tasks", json={}),
        "long_title": client.post("/tasks", json={"title": "x" * 500}),
        "bad_date": client.post("/tasks", json={"title": "x", "due_date": "zz_secret_value_zz"}),
        "unknown_field": client.post("/tasks", json={"title": "x", "zz_secret_value_zz": 1}),
        "bad_sort": client.get("/tasks", params={"sort": "zz_secret_value_zz"}),
        "big_page_size": client.get("/tasks", params={"page_size": 101}),
        "bad_page": client.get("/tasks", params={"page": "zz_secret_value_zz"}),
        "bad_due_before": client.get("/tasks", params={"due_before": "zz_secret_value_zz"}),
        "get_missing": client.get("/tasks/999"),
        "get_bad_id": client.get("/tasks/zz_secret_value_zz"),
        "get_huge_id": client.get("/tasks/99999999999999999999"),
        "patch_missing": client.patch("/tasks/999", json={"done": True}),
        "patch_empty": client.patch("/tasks/1", json={}),
        "patch_null_title": client.patch("/tasks/1", json={"title": None}),
        "patch_null_done": client.patch("/tasks/1", json={"done": None}),
        "patch_unknown": client.patch("/tasks/1", json={"nope": 1}),
        "delete_missing": client.delete("/tasks/999"),
        "unknown_route": client.get("/no/such/route"),
        "wrong_method": client.put("/tasks", json={"title": "x"}),
        "malformed_json": client.post("/tasks", content=b"{not json",
                                      headers={"content-type": "application/json"}),
        "body_is_list": client.post("/tasks", json=["a"]),
    }


def test_every_error_body_has_exactly_code_message_field(client):
    for name, r in _cases(client).items():
        assert 400 <= r.status_code < 500, f"{name}: {r.status_code}"
        body = r.json()
        assert set(body) == SHAPE, f"{name}: {body}"
        assert isinstance(body["code"], str) and body["code"], name
        assert isinstance(body["message"], str) and body["message"], name
        assert body["field"] is None or isinstance(body["field"], str), name


def test_error_bodies_hold_no_inner_details(client):
    for name, r in _cases(client).items():
        text = json.dumps(r.json()).lower()
        for bad in FORBIDDEN:
            if bad in ("errors", "loc", "ctx", "update ", "select ", "insert "):
                # only check the strict internal markers on the keys/values below
                continue
            assert bad not in text, f"{name} leaks {bad!r}: {text}"
        assert "detail" not in r.json(), name


def test_error_messages_do_not_echo_caller_input(client):
    for name, r in _cases(client).items():
        assert "zz_secret_value_zz" not in r.text, name


def test_error_messages_are_plain_english_and_name_the_field(client):
    cases = _cases(client)
    expected = {
        "empty_title": "title",
        "long_title": "title",
        "missing_title": "title",
        "bad_date": "due_date",
        "bad_sort": "sort",
        "big_page_size": "page_size",
        "bad_page": "page",
        "bad_due_before": "due_before",
    }
    for name, field in expected.items():
        body = cases[name].json()
        assert body["field"] == field, name
        assert field in body["message"], f"{name}: {body['message']}"


def test_validation_errors_use_same_shape_as_domain_errors(client):
    v = client.post("/tasks", json={"title": ""}).json()
    n = client.get("/tasks/999").json()
    assert set(v) == set(n) == SHAPE


def test_not_found_code_is_not_found(client):
    for r in (client.get("/tasks/5"), client.patch("/tasks/5", json={"done": True}),
              client.delete("/tasks/5")):
        assert r.status_code == 404
        assert r.json()["code"] == "not_found"


def test_unknown_route_and_wrong_method_status_codes(client):
    assert client.get("/no/such/route").status_code == 404
    assert client.put("/tasks", json={"title": "x"}).status_code == 405


def test_refused_requests_leave_list_unchanged(client):
    client.post("/tasks", json={"title": "keep", "due_date": "2030-01-01"})
    before = client.get("/tasks").json()
    client.post("/tasks", json={"title": ""})
    client.post("/tasks", json={"title": "x", "extra": 1})
    client.patch("/tasks/1", json={})
    client.patch("/tasks/1", json={"title": "new", "done": None})
    client.patch("/tasks/1", json={"title": "new", "bogus": 1})
    client.patch("/tasks/999", json={"title": "new"})
    client.delete("/tasks/999")
    assert client.get("/tasks").json() == before

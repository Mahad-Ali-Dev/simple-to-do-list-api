from collections.abc import Iterator
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.schemas import TaskCreate, TaskOut, TaskUpdate, parse_strict_date, split_sort
from app.db.migrations import run_migrations
from app.db.session import engine
from app.errors import RuleError
from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine.dispose()
    run_migrations(engine)
    yield TestClient(app)
    engine.dispose()


def make(client: TestClient, title: str, due: str | None = None) -> dict:
    body: dict = {"title": title}
    if due is not None:
        body["due_date"] = due
    response = client.post("/tasks", json=body)
    assert response.status_code == 201
    return response.json()


def titles(client: TestClient, **params) -> list[str]:
    return [t["title"] for t in client.get("/tasks", params=params).json()["items"]]


def assert_error(response, status: int, code: str, field: str | None) -> dict:
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"code", "message", "field"}
    assert body["code"] == code
    assert body["field"] == field
    return body


# ---- schemas ----

def test_parse_strict_date() -> None:
    assert parse_strict_date(None) is None
    assert parse_strict_date("2030-01-31") == date(2030, 1, 31)
    assert parse_strict_date(date(2030, 1, 31)) == date(2030, 1, 31)
    for bad in ["31/01/2030", "2030-1-31", "2030-02-30", "20300131", "2030-01-31T00:00:00", 5, " 2030-01-31"]:
        with pytest.raises(ValueError):
            parse_strict_date(bad)
    with pytest.raises(ValueError):
        parse_strict_date(datetime(2030, 1, 31))


def test_split_sort() -> None:
    assert split_sort("title") == ("title", "asc")
    assert split_sort("-due_date") == ("due_date", "desc")
    with pytest.raises(RuleError) as exc:
        split_sort("colour")
    assert exc.value.field == "sort"
    with pytest.raises(RuleError):
        split_sort("--title")


def test_task_create_model() -> None:
    task = TaskCreate(title="  Buy milk ", due_date="2030-01-31")
    assert (task.title, task.due_date) == ("Buy milk", date(2030, 1, 31))
    with pytest.raises(ValidationError):
        TaskCreate(title="a", colour="red")
    with pytest.raises(ValidationError):
        TaskCreate(title="x" * 201)


def test_task_update_model() -> None:
    assert TaskUpdate(done=False).model_dump(exclude_unset=True) == {"done": False}
    assert TaskUpdate(due_date=None).model_dump(exclude_unset=True) == {"due_date": None}
    for bad in [{}, {"title": None}, {"done": None}, {"done": "yes"}, {"x": 1}]:
        with pytest.raises(ValidationError):
            TaskUpdate(**bad)


def test_task_out_adds_utc_to_naive_time() -> None:
    out = TaskOut(id=1, title="a", due_date=None, done=False, created_at=datetime(2030, 1, 1))
    assert out.created_at.tzinfo is timezone.utc


# ---- create ----

def test_create_with_due_date(client: TestClient) -> None:
    assert client.get("/tasks").json()["total"] == 0
    task = make(client, "Buy milk", "2030-01-31")
    assert task["id"] == 1
    assert (task["title"], task["due_date"], task["done"]) == ("Buy milk", "2030-01-31", False)
    assert "created_at" in task


def test_create_without_due_date(client: TestClient) -> None:
    assert make(client, "Call Sam")["due_date"] is None


def test_create_empty_title(client: TestClient) -> None:
    body = assert_error(client.post("/tasks", json={"title": ""}), 422, "validation_error", "title")
    assert body["message"] == "title must be 1 to 200 characters long"


def test_create_blank_title(client: TestClient) -> None:
    assert_error(client.post("/tasks", json={"title": "   "}), 422, "validation_error", "title")


def test_create_long_title(client: TestClient) -> None:
    body = assert_error(client.post("/tasks", json={"title": "x" * 201}), 422, "validation_error", "title")
    assert "title" in body["message"]
    assert client.get("/tasks").json()["total"] == 0


def test_create_bad_due_date(client: TestClient) -> None:
    body = assert_error(
        client.post("/tasks", json={"title": "a", "due_date": "31/01/2030"}), 422, "validation_error", "due_date"
    )
    assert "due_date" in body["message"]


def test_create_impossible_due_date(client: TestClient) -> None:
    assert_error(client.post("/tasks", json={"title": "a", "due_date": "2030-02-30"}), 422, "validation_error", "due_date")


def test_create_unknown_field(client: TestClient) -> None:
    response = client.post("/tasks", json={"title": "a", "colour": "red"})
    assert response.status_code == 422
    assert "colour" not in response.text


# ---- list ----

def test_list_empty(client: TestClient) -> None:
    assert client.get("/tasks").json() == {"items": [], "page": 1, "page_size": 20, "total": 0}


def test_list_paging(client: TestClient) -> None:
    for i in range(25):
        make(client, f"t{i}")
    first = client.get("/tasks").json()
    assert (len(first["items"]), first["page"], first["page_size"], first["total"]) == (20, 1, 20, 25)
    second = client.get("/tasks", params={"page": 2, "page_size": 20}).json()
    assert len(second["items"]) == 5


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"page_size": 101}, "page_size"),
        ({"page_size": 0}, "page_size"),
        ({"page": 0}, "page"),
        ({"page": "x"}, "page"),
        ({"done": "maybe"}, "done"),
        ({"due_before": "31/01/2030"}, "due_before"),
        ({"due_after": "2030-02-30"}, "due_after"),
    ],
)
def test_list_bad_params(client: TestClient, params: dict, field: str) -> None:
    body = assert_error(client.get("/tasks", params=params), 422, "validation_error", field)
    assert field in body["message"]


def test_list_search(client: TestClient) -> None:
    make(client, "Buy milk")
    make(client, "Call Sam")
    assert titles(client, q="milk") == ["Buy milk"]


def test_list_done_filter(client: TestClient) -> None:
    first = make(client, "a")
    make(client, "b")
    make(client, "c")
    client.patch(f"/tasks/{first['id']}", json={"done": True})
    assert len(titles(client, done="false")) == 2
    assert titles(client, done="true") == ["a"]


def test_list_due_before_and_after(client: TestClient) -> None:
    make(client, "jan", "2030-01-10")
    make(client, "feb", "2030-02-10")
    assert titles(client, due_before="2030-01-31") == ["jan"]
    assert titles(client, due_after="2030-01-31") == ["feb"]


def test_list_sort(client: TestClient) -> None:
    make(client, "feb", "2030-02-10")
    make(client, "jan", "2030-01-10")
    assert titles(client, sort="due_date") == ["jan", "feb"]
    assert titles(client, sort="-due_date") == ["feb", "jan"]
    assert titles(client, sort="title") == ["feb", "jan"]


def test_list_bad_sort(client: TestClient) -> None:
    body = assert_error(client.get("/tasks", params={"sort": "colour"}), 422, "validation_error", "sort")
    assert "sort" in body["message"]


# ---- read ----

def test_read_task(client: TestClient) -> None:
    make(client, "Buy milk", "2030-01-31")
    body = client.get("/tasks/1").json()
    assert (body["title"], body["due_date"], body["done"]) == ("Buy milk", "2030-01-31", False)
    assert "created_at" in body


def test_read_missing(client: TestClient) -> None:
    assert_error(client.get("/tasks/999"), 404, "not_found", "id")


def test_read_id_out_of_range(client: TestClient) -> None:
    assert_error(client.get(f"/tasks/{2**63}"), 422, "validation_error", "id")
    assert_error(client.get("/tasks/abc"), 422, "validation_error", "id")
    assert_error(client.get(f"/tasks/{2**63 - 1}"), 404, "not_found", "id")


# ---- update ----

def test_update_done_and_list(client: TestClient) -> None:
    make(client, "a")
    assert client.patch("/tasks/1", json={"done": True}).json()["done"] is True
    assert client.get("/tasks").json()["items"][0]["done"] is True


def test_update_title_keeps_done(client: TestClient) -> None:
    make(client, "Buy milk")
    client.patch("/tasks/1", json={"done": True})
    body = client.patch("/tasks/1", json={"title": "Buy oat milk"}).json()
    assert (body["title"], body["done"]) == ("Buy oat milk", True)


def test_update_due_date_and_clear(client: TestClient) -> None:
    make(client, "a", "2030-01-01")
    assert client.patch("/tasks/1", json={"due_date": "2031-05-05"}).json()["due_date"] == "2031-05-05"
    assert client.patch("/tasks/1", json={"due_date": None}).json()["due_date"] is None


def test_update_done_back_to_false(client: TestClient) -> None:
    make(client, "a")
    client.patch("/tasks/1", json={"done": True})
    assert client.patch("/tasks/1", json={"done": False}).json()["done"] is False


def test_update_missing(client: TestClient) -> None:
    assert_error(client.patch("/tasks/999", json={"done": True}), 404, "not_found", "id")


def test_update_empty_title_refused_and_unchanged(client: TestClient) -> None:
    make(client, "keep")
    assert_error(client.patch("/tasks/1", json={"title": ""}), 422, "validation_error", "title")
    assert client.get("/tasks/1").json()["title"] == "keep"


@pytest.mark.parametrize(
    "body",
    [{}, {"title": None}, {"done": None}, {"colour": "red"}, {"done": "yes"}, {"due_date": "31/01/2030"}],
)
def test_update_refused_bodies(client: TestClient, body: dict) -> None:
    make(client, "keep")
    response = client.patch("/tasks/1", json=body)
    assert response.status_code == 422
    assert set(response.json()) == {"code", "message", "field"}
    assert client.get("/tasks/1").json()["title"] == "keep"


# ---- delete ----

def test_delete_then_list(client: TestClient) -> None:
    make(client, "one")
    make(client, "two")
    response = client.delete("/tasks/1")
    assert response.status_code == 204
    assert response.content == b""
    page = client.get("/tasks").json()
    assert ([t["title"] for t in page["items"]], page["total"]) == (["two"], 1)


def test_delete_twice_and_read_after(client: TestClient) -> None:
    make(client, "one")
    client.delete("/tasks/1")
    assert_error(client.delete("/tasks/1"), 404, "not_found", "id")
    assert_error(client.get("/tasks/1"), 404, "not_found", "id")

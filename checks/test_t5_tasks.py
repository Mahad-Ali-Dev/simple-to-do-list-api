import sys
import time

import pytest
from fastapi.testclient import TestClient


def _purge():
    for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture
def client(monkeypatch):
    """Real app, fresh in-memory database (the default) for every test."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    _purge()
    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    _purge()


def make(client, title="Task", **extra):
    body = {"title": title}
    body.update(extra)
    r = client.post("/tasks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def titles(resp):
    assert resp.status_code == 200, resp.text
    return [t["title"] for t in resp.json()["items"]]


# ---------- S1: create ----------

def test_create_returns_201_and_full_task(client):
    r = client.post("/tasks", json={"title": "Buy milk"})
    assert r.status_code == 201
    body = r.json()
    assert body["id"] == 1
    assert body["title"] == "Buy milk"
    assert body["done"] is False
    assert body["due_date"] is None
    assert body["created_at"]


def test_second_test_also_starts_with_empty_database(client):
    # Same expectation as above: proves the database is rebuilt for each test.
    assert make(client, "Only one")["id"] == 1
    assert client.get("/tasks").json()["total"] == 1


def test_create_with_due_date(client):
    t = make(client, "Pay rent", due_date="2030-05-17")
    assert t["due_date"] == "2030-05-17"
    assert client.get(f"/tasks/{t['id']}").json()["due_date"] == "2030-05-17"


def test_create_trims_title(client):
    t = make(client, "   padded   ")
    assert t["title"] == "padded"


def test_create_title_of_200_chars_is_accepted(client):
    assert make(client, "a" * 200)["title"] == "a" * 200


def test_create_title_of_201_chars_is_refused(client):
    r = client.post("/tasks", json={"title": "a" * 201})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "title"


def test_create_empty_title_refused_with_plain_message(client):
    r = client.post("/tasks", json={"title": ""})
    assert r.status_code in (400, 422)
    body = r.json()
    assert body["field"] == "title"
    assert body["message"] == "title must be 1 to 200 characters long"


def test_create_blank_title_refused(client):
    r = client.post("/tasks", json={"title": "     "})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "title"


def test_create_missing_title_refused(client):
    r = client.post("/tasks", json={})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "title"


def test_create_non_string_title_refused(client):
    r = client.post("/tasks", json={"title": 123})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "title"


def test_create_unknown_field_refused(client):
    r = client.post("/tasks", json={"title": "x", "colour": "red"})
    assert r.status_code in (400, 422)
    assert client.get("/tasks").json()["total"] == 0


@pytest.mark.parametrize("bad", ["2024-1-5", "2024/01/05", "05-01-2024", "2024-02-30",
                                 "2024-13-01", "not a date", "2024-01-05T10:00:00", 20240105])
def test_create_bad_due_date_refused(client, bad):
    r = client.post("/tasks", json={"title": "x", "due_date": bad})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "due_date"
    assert client.get("/tasks").json()["total"] == 0


def test_create_past_due_date_allowed(client):
    assert make(client, "old", due_date="1999-12-31")["due_date"] == "1999-12-31"


def test_create_leap_day_accepted(client):
    assert make(client, "leap", due_date="2024-02-29")["due_date"] == "2024-02-29"


def test_created_task_is_in_next_list(client):
    t = make(client, "persist me")
    items = client.get("/tasks").json()["items"]
    assert [i["id"] for i in items] == [t["id"]]


# ---------- S2: list and paging ----------

def test_list_empty_has_expected_shape(client):
    r = client.get("/tasks")
    assert r.status_code == 200
    assert r.json() == {"items": [], "page": 1, "page_size": 20, "total": 0}


def test_paging_25_tasks_default_page_size(client):
    for i in range(25):
        make(client, f"t{i:02d}")
    p1 = client.get("/tasks").json()
    assert (p1["page"], p1["page_size"], p1["total"]) == (1, 20, 25)
    assert len(p1["items"]) == 20
    p2 = client.get("/tasks", params={"page": 2}).json()
    assert p2["page"] == 2 and p2["total"] == 25
    assert len(p2["items"]) == 5
    ids = [i["id"] for i in p1["items"] + p2["items"]]
    assert len(set(ids)) == 25  # no overlap, nothing missing


def test_paging_beyond_last_page_is_empty_not_error(client):
    for i in range(3):
        make(client, f"t{i}")
    r = client.get("/tasks", params={"page": 5})
    assert r.status_code == 200
    assert r.json()["items"] == []
    assert r.json()["total"] == 3


def test_custom_page_size(client):
    for i in range(7):
        make(client, f"t{i}")
    r = client.get("/tasks", params={"page_size": 3}).json()
    assert len(r["items"]) == 3 and r["page_size"] == 3 and r["total"] == 7


def test_page_size_100_is_accepted(client):
    r = client.get("/tasks", params={"page_size": 100})
    assert r.status_code == 200
    assert r.json()["page_size"] == 100


def test_page_size_101_refused(client):
    r = client.get("/tasks", params={"page_size": 101})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "page_size"


@pytest.mark.parametrize("value", [0, -1, "abc"])
def test_bad_page_size_refused(client, value):
    r = client.get("/tasks", params={"page_size": value})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "page_size"


@pytest.mark.parametrize("value", [0, -1, "abc"])
def test_bad_page_refused(client, value):
    r = client.get("/tasks", params={"page": value})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "page"


# ---------- S3: read ----------

def test_get_existing_task(client):
    t = make(client, "read me")
    r = client.get(f"/tasks/{t['id']}")
    assert r.status_code == 200
    assert r.json() == t


def test_get_missing_task_is_not_found(client):
    r = client.get("/tasks/999")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_get_non_numeric_id_refused(client):
    r = client.get("/tasks/abc")
    assert r.status_code in (400, 404, 422)
    assert r.json()["field"] == "id" or r.status_code == 404


def test_get_id_beyond_64_bit_refused_cleanly(client):
    r = client.get("/tasks/99999999999999999999")
    assert 400 <= r.status_code < 500
    assert set(r.json()) == {"code", "message", "field"}


# ---------- S4: update ----------

def test_mark_done(client):
    t = make(client, "finish")
    r = client.patch(f"/tasks/{t['id']}", json={"done": True})
    assert r.status_code == 200
    assert r.json()["done"] is True
    assert client.get(f"/tasks/{t['id']}").json()["done"] is True


def test_done_task_can_go_back_to_not_done(client):
    t = make(client, "flip")
    client.patch(f"/tasks/{t['id']}", json={"done": True})
    r = client.patch(f"/tasks/{t['id']}", json={"done": False})
    assert r.status_code == 200 and r.json()["done"] is False


def test_partial_update_title_only_keeps_other_fields(client):
    t = make(client, "old", due_date="2030-01-02")
    client.patch(f"/tasks/{t['id']}", json={"done": True})
    r = client.patch(f"/tasks/{t['id']}", json={"title": "  new  "})
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "new"
    assert body["done"] is True
    assert body["due_date"] == "2030-01-02"
    assert body["created_at"] == t["created_at"]
    assert body["id"] == t["id"]


def test_partial_update_due_date_only_keeps_title(client):
    t = make(client, "keep")
    r = client.patch(f"/tasks/{t['id']}", json={"due_date": "2031-03-04"})
    assert r.status_code == 200
    assert r.json()["due_date"] == "2031-03-04"
    assert r.json()["title"] == "keep"


def test_update_due_date_to_null_clears_it(client):
    t = make(client, "clear", due_date="2030-01-02")
    r = client.patch(f"/tasks/{t['id']}", json={"due_date": None})
    assert r.status_code == 200
    assert r.json()["due_date"] is None


def test_patch_missing_task_is_not_found(client):
    r = client.patch("/tasks/999", json={"done": True})
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"
    assert client.get("/tasks").json()["total"] == 0


def test_patch_after_delete_is_not_found(client):
    t = make(client, "gone")
    client.delete(f"/tasks/{t['id']}")
    r = client.patch(f"/tasks/{t['id']}", json={"done": True})
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


@pytest.mark.parametrize("body", [
    {},
    {"title": None},
    {"done": None},
    {"unknown": 1},
    {"title": ""},
    {"title": "   "},
    {"title": "a" * 201},
    {"done": "maybe"},
    {"due_date": "2024-02-30"},
    {"due_date": "tomorrow"},
])
def test_refused_patch_leaves_stored_task_unchanged(client, body):
    t = make(client, "original", due_date="2030-01-02")
    before = client.get(f"/tasks/{t['id']}").json()
    r = client.patch(f"/tasks/{t['id']}", json=body)
    assert r.status_code in (400, 422)
    assert set(r.json()) == {"code", "message", "field"}
    assert client.get(f"/tasks/{t['id']}").json() == before


def test_patch_with_one_good_and_one_bad_field_saves_nothing(client):
    t = make(client, "original")
    before = client.get(f"/tasks/{t['id']}").json()
    r = client.patch(f"/tasks/{t['id']}", json={"title": "changed", "done": None})
    assert r.status_code in (400, 422)
    assert client.get(f"/tasks/{t['id']}").json() == before


def test_refused_create_stores_nothing(client):
    make(client, "keep")
    client.post("/tasks", json={"title": ""})
    client.post("/tasks", json={"title": "x", "due_date": "bad"})
    assert client.get("/tasks").json()["total"] == 1


# ---------- S5: delete ----------

def test_delete_returns_204_and_task_is_gone(client):
    t = make(client, "bye")
    r = client.delete(f"/tasks/{t['id']}")
    assert r.status_code == 204
    assert r.content == b""
    assert client.get(f"/tasks/{t['id']}").status_code == 404
    assert client.get("/tasks").json()["total"] == 0


def test_second_delete_is_not_found(client):
    t = make(client, "bye")
    assert client.delete(f"/tasks/{t['id']}").status_code == 204
    r = client.delete(f"/tasks/{t['id']}")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_delete_never_existing_is_not_found(client):
    r = client.delete("/tasks/12345")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_delete_leaves_other_tasks(client):
    a = make(client, "a")
    b = make(client, "b")
    client.delete(f"/tasks/{a['id']}")
    assert titles(client.get("/tasks")) == ["b"]
    assert client.get(f"/tasks/{b['id']}").status_code == 200


# ---------- S6: search and filters ----------

def test_search_matches_title_substring(client):
    make(client, "Buy milk")
    make(client, "Walk dog")
    make(client, "Buy bread")
    assert sorted(titles(client.get("/tasks", params={"q": "Buy"}))) == ["Buy bread", "Buy milk"]
    assert titles(client.get("/tasks", params={"q": "milk"})) == ["Buy milk"]


def test_search_without_match_is_empty_with_total_zero(client):
    make(client, "Buy milk")
    r = client.get("/tasks", params={"q": "zebra"}).json()
    assert r["items"] == [] and r["total"] == 0


def test_search_total_counts_matches_only(client):
    for i in range(5):
        make(client, f"apple {i}")
    for i in range(3):
        make(client, f"pear {i}")
    r = client.get("/tasks", params={"q": "apple", "page_size": 2}).json()
    assert r["total"] == 5 and len(r["items"]) == 2


def test_search_with_sql_text_is_harmless(client):
    make(client, "safe")
    r = client.get("/tasks", params={"q": "'; DROP TABLE tasks; --"})
    assert r.status_code == 200
    assert r.json()["items"] == []
    assert client.get("/tasks").json()["total"] == 1


def test_filter_done_true_and_false(client):
    a = make(client, "a")
    make(client, "b")
    client.patch(f"/tasks/{a['id']}", json={"done": True})
    assert titles(client.get("/tasks", params={"done": "true"})) == ["a"]
    assert titles(client.get("/tasks", params={"done": "false"})) == ["b"]


def test_filter_done_bad_value_refused(client):
    r = client.get("/tasks", params={"done": "perhaps"})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "done"


def _dated(client):
    make(client, "jan", due_date="2024-01-01")
    make(client, "jun", due_date="2024-06-01")
    make(client, "dec", due_date="2024-12-01")
    make(client, "nodate")


def test_filter_due_before(client):
    _dated(client)
    got = titles(client.get("/tasks", params={"due_before": "2024-03-01"}))
    assert "jan" in got
    assert "jun" not in got and "dec" not in got


def test_filter_due_after(client):
    _dated(client)
    got = titles(client.get("/tasks", params={"due_after": "2024-09-01"}))
    assert "dec" in got
    assert "jan" not in got and "jun" not in got


def test_filter_due_window(client):
    _dated(client)
    got = titles(client.get("/tasks", params={"due_after": "2024-03-01",
                                              "due_before": "2024-09-01"}))
    assert got == ["jun"]


def test_filters_combine_with_search(client):
    a = make(client, "report one", due_date="2024-01-01")
    make(client, "report two", due_date="2024-01-01")
    make(client, "other", due_date="2024-01-01")
    client.patch(f"/tasks/{a['id']}", json={"done": True})
    got = titles(client.get("/tasks", params={"q": "report", "done": "true"}))
    assert got == ["report one"]


@pytest.mark.parametrize("name", ["due_before", "due_after"])
@pytest.mark.parametrize("bad", ["2024-1-5", "2024-02-30", "yesterday", "2024-01-05T00:00:00"])
def test_bad_due_filter_refused(client, name, bad):
    r = client.get("/tasks", params={name: bad})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == name


# ---------- S7: sorting ----------

def test_sort_by_title_ascending_and_descending(client):
    for t in ["banana", "cherry", "apple"]:
        make(client, t)
    assert titles(client.get("/tasks", params={"sort": "title"})) == ["apple", "banana", "cherry"]
    assert titles(client.get("/tasks", params={"sort": "-title"})) == ["cherry", "banana", "apple"]


def test_sort_by_due_date(client):
    make(client, "b", due_date="2024-06-01")
    make(client, "c", due_date="2024-12-01")
    make(client, "a", due_date="2024-01-01")
    assert titles(client.get("/tasks", params={"sort": "due_date"})) == ["a", "b", "c"]
    assert titles(client.get("/tasks", params={"sort": "-due_date"})) == ["c", "b", "a"]


def test_sort_applies_across_pages(client):
    for t in ["d", "b", "a", "c"]:
        make(client, t)
    p1 = titles(client.get("/tasks", params={"sort": "title", "page_size": 2, "page": 1}))
    p2 = titles(client.get("/tasks", params={"sort": "title", "page_size": 2, "page": 2}))
    assert p1 + p2 == ["a", "b", "c", "d"]


@pytest.mark.parametrize("bad", ["bogus", "-bogus", "title;drop", "", "--title"])
def test_bad_sort_name_refused(client, bad):
    r = client.get("/tasks", params={"sort": bad})
    assert r.status_code in (400, 422)
    assert r.json()["field"] == "sort"


# ---------- performance ----------

def test_list_100_of_1000_tasks_under_300ms(client):
    for i in range(1000):
        make(client, f"task {i}")
    start = time.perf_counter()
    r = client.get("/tasks", params={"page_size": 100})
    elapsed = time.perf_counter() - start
    assert r.status_code == 200
    assert len(r.json()["items"]) == 100
    assert r.json()["total"] == 1000
    assert elapsed < 0.3

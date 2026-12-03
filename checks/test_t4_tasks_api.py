import pytest
from fastapi.testclient import TestClient

from app.main import app

MISSING_ID = 987654321
MAX_ID = 2**63 - 1
TOO_BIG_ID = 2**63


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def clean(client):
    """Empty the task list through the public API so each test starts clean."""
    while True:
        r = client.get("/tasks", params={"page_size": 100})
        assert r.status_code == 200
        items = r.json()["items"]
        if not items:
            break
        for item in items:
            assert client.delete(f"/tasks/{item['id']}").status_code == 204
    yield


def make(client, title, due=None):
    body = {"title": title}
    if due is not None:
        body["due_date"] = due
    r = client.post("/tasks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def assert_error(r, status, code, field=None):
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body.keys()) == {"code", "message", "field"}
    assert body["code"] == code
    assert isinstance(body["message"], str) and body["message"].strip()
    if field is not None:
        assert body["field"] == field
        assert field in body["message"]
    low = body["message"].lower()
    for bad in ("traceback", "select ", ".py", "sqlalchemy", "pydantic"):
        assert bad not in low
    return body


def titles(r):
    assert r.status_code == 200, r.text
    return [t["title"] for t in r.json()["items"]]


# ---------------- create ----------------

def test_create_with_due_date_returns_task(client):
    r = client.post("/tasks", json={"title": "Buy milk", "due_date": "2030-01-31"})
    assert r.status_code == 201
    body = r.json()
    assert isinstance(body["id"], int)
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2030-01-31"
    assert body["done"] is False
    assert body["created_at"]


def test_create_without_due_date_gives_null(client):
    r = client.post("/tasks", json={"title": "Call Sam"})
    assert r.status_code == 201
    assert r.json()["due_date"] is None
    assert r.json()["done"] is False


def test_create_with_explicit_null_due_date(client):
    r = client.post("/tasks", json={"title": "Call Sam", "due_date": None})
    assert r.status_code == 201
    assert r.json()["due_date"] is None


def test_create_gives_distinct_ids(client):
    a = make(client, "A")
    b = make(client, "B")
    assert a["id"] != b["id"]


def test_create_trims_title(client):
    t = make(client, "  Buy milk  ")
    assert t["title"] == "Buy milk"


def test_create_title_of_200_chars_accepted(client):
    t = make(client, "x" * 200)
    assert len(t["title"]) == 200


def test_create_one_char_title_accepted(client):
    assert make(client, "x")["title"] == "x"


def test_create_empty_title_refused(client):
    r = client.post("/tasks", json={"title": ""})
    assert_error(r, 422, "validation_error", "title")


def test_create_whitespace_title_refused(client):
    r = client.post("/tasks", json={"title": "    "})
    assert_error(r, 422, "validation_error", "title")


def test_create_title_201_chars_refused(client):
    r = client.post("/tasks", json={"title": "x" * 201})
    assert_error(r, 422, "validation_error", "title")


def test_create_missing_title_refused(client):
    r = client.post("/tasks", json={"due_date": "2030-01-31"})
    assert_error(r, 422, "validation_error", "title")


def test_create_non_string_title_refused(client):
    r = client.post("/tasks", json={"title": 123})
    assert_error(r, 422, "validation_error", "title")


def test_create_wrong_date_format_refused(client):
    r = client.post("/tasks", json={"title": "A", "due_date": "31/01/2030"})
    assert_error(r, 422, "validation_error", "due_date")


@pytest.mark.parametrize("bad", ["2030-02-30", "2030-1-5", "2030-13-01",
                                 "2030-01-31T10:00:00", " 2030-01-31", "30-01-31", "", "tomorrow"])
def test_create_bad_due_dates_refused(client, bad):
    r = client.post("/tasks", json={"title": "A", "due_date": bad})
    assert_error(r, 422, "validation_error", "due_date")


def test_create_integer_due_date_refused(client):
    r = client.post("/tasks", json={"title": "A", "due_date": 20300131})
    assert_error(r, 422, "validation_error", "due_date")


def test_create_unknown_field_refused(client):
    r = client.post("/tasks", json={"title": "A", "colour": "red"})
    assert_error(r, 422, "validation_error")
    assert client.get("/tasks").json()["total"] == 0


def test_create_empty_body_refused_in_standard_shape(client):
    r = client.post("/tasks", json={})
    assert_error(r, 422, "validation_error")


def test_create_non_json_body_refused_in_standard_shape(client):
    r = client.post("/tasks", content=b"not json",
                    headers={"Content-Type": "application/json"})
    assert_error(r, 422, "validation_error")


def test_refused_create_stores_nothing(client):
    client.post("/tasks", json={"title": ""})
    client.post("/tasks", json={"title": "A", "due_date": "bad"})
    assert client.get("/tasks").json()["total"] == 0


def test_error_message_does_not_repeat_caller_input(client):
    r = client.post("/tasks", json={"title": "A", "due_date": "SECRETVALUE123"})
    assert r.status_code == 422
    assert "SECRETVALUE123" not in r.text


def test_created_task_appears_in_next_list(client):
    t = make(client, "Persist me")
    r = client.get("/tasks")
    assert [i["id"] for i in r.json()["items"]] == [t["id"]]


# ---------------- list / paging ----------------

def test_list_empty(client):
    r = client.get("/tasks")
    assert r.status_code == 200
    body = r.json()
    assert body["items"] == []
    assert body["total"] == 0
    assert body["page"] == 1
    assert body["page_size"] == 20


def test_list_defaults_with_25_tasks(client):
    for i in range(25):
        make(client, f"task {i:02d}")
    body = client.get("/tasks").json()
    assert len(body["items"]) == 20
    assert body["page"] == 1
    assert body["page_size"] == 20
    assert body["total"] == 25


def test_list_page_two_has_5(client):
    for i in range(25):
        make(client, f"task {i:02d}")
    body = client.get("/tasks", params={"page": 2, "page_size": 20}).json()
    assert len(body["items"]) == 5
    assert body["page"] == 2
    assert body["total"] == 25


def test_pages_do_not_overlap_and_cover_all(client):
    for i in range(25):
        make(client, f"task {i:02d}")
    p1 = client.get("/tasks", params={"page": 1}).json()["items"]
    p2 = client.get("/tasks", params={"page": 2}).json()["items"]
    ids = [t["id"] for t in p1 + p2]
    assert len(ids) == len(set(ids)) == 25


def test_page_past_end_is_empty_with_real_total(client):
    for i in range(3):
        make(client, f"t{i}")
    r = client.get("/tasks", params={"page": 5})
    assert r.status_code == 200
    assert r.json()["items"] == []
    assert r.json()["total"] == 3


def test_page_size_101_refused(client):
    r = client.get("/tasks", params={"page_size": 101})
    assert_error(r, 422, "validation_error", "page_size")


def test_page_size_100_accepted(client):
    r = client.get("/tasks", params={"page_size": 100})
    assert r.status_code == 200
    assert r.json()["page_size"] == 100


def test_page_size_zero_refused(client):
    r = client.get("/tasks", params={"page_size": 0})
    assert_error(r, 422, "validation_error", "page_size")


def test_page_size_negative_refused(client):
    r = client.get("/tasks", params={"page_size": -5})
    assert_error(r, 422, "validation_error", "page_size")


def test_page_zero_refused(client):
    r = client.get("/tasks", params={"page": 0})
    assert_error(r, 422, "validation_error", "page")


def test_page_not_a_number_refused(client):
    r = client.get("/tasks", params={"page": "abc"})
    assert_error(r, 422, "validation_error", "page")


def test_page_size_small_is_respected(client):
    for i in range(5):
        make(client, f"t{i}")
    body = client.get("/tasks", params={"page_size": 2}).json()
    assert len(body["items"]) == 2
    assert body["page_size"] == 2
    assert body["total"] == 5


def test_list_item_has_all_fields(client):
    t = make(client, "Buy milk", "2030-01-31")
    item = client.get("/tasks").json()["items"][0]
    assert item["id"] == t["id"]
    assert item["title"] == "Buy milk"
    assert item["due_date"] == "2030-01-31"
    assert item["done"] is False
    assert item["created_at"]


# ---------------- search / filter / sort ----------------

def test_search_by_text(client):
    make(client, "Buy milk")
    make(client, "Call Sam")
    r = client.get("/tasks", params={"q": "milk"})
    assert titles(r) == ["Buy milk"]
    assert r.json()["total"] == 1


def test_search_is_case_insensitive(client):
    make(client, "Buy MILK")
    make(client, "Call Sam")
    assert titles(client.get("/tasks", params={"q": "milk"})) == ["Buy MILK"]


def test_search_percent_is_literal(client):
    make(client, "100% done")
    make(client, "Buy milk")
    assert titles(client.get("/tasks", params={"q": "%"})) == ["100% done"]


def test_search_underscore_is_literal(client):
    make(client, "a_b")
    make(client, "axb")
    assert titles(client.get("/tasks", params={"q": "a_b"})) == ["a_b"]


def test_search_no_match(client):
    make(client, "Buy milk")
    r = client.get("/tasks", params={"q": "zzz"})
    assert r.json()["items"] == []
    assert r.json()["total"] == 0


def test_search_total_counts_all_matches_not_page(client):
    for i in range(5):
        make(client, f"milk {i}")
    make(client, "other")
    body = client.get("/tasks", params={"q": "milk", "page_size": 2}).json()
    assert len(body["items"]) == 2
    assert body["total"] == 5


def _one_done_two_open(client):
    a = make(client, "done one")
    make(client, "open one")
    make(client, "open two")
    assert client.patch(f"/tasks/{a['id']}", json={"done": True}).status_code == 200


def test_filter_done_false(client):
    _one_done_two_open(client)
    r = client.get("/tasks", params={"done": "false"})
    assert r.json()["total"] == 2
    assert sorted(titles(r)) == ["open one", "open two"]


def test_filter_done_true(client):
    _one_done_two_open(client)
    assert titles(client.get("/tasks", params={"done": "true"})) == ["done one"]


def test_filter_done_invalid_refused(client):
    r = client.get("/tasks", params={"done": "banana"})
    assert_error(r, 422, "validation_error", "done")


def test_filter_due_before(client):
    make(client, "jan", "2030-01-10")
    make(client, "feb", "2030-02-10")
    r = client.get("/tasks", params={"due_before": "2030-01-31"})
    assert titles(r) == ["jan"]


def test_filter_due_after(client):
    make(client, "jan", "2030-01-10")
    make(client, "feb", "2030-02-10")
    r = client.get("/tasks", params={"due_after": "2030-01-31"})
    assert titles(r) == ["feb"]


def test_due_filters_are_inclusive(client):
    make(client, "edge", "2030-01-31")
    assert titles(client.get("/tasks", params={"due_before": "2030-01-31"})) == ["edge"]
    assert titles(client.get("/tasks", params={"due_after": "2030-01-31"})) == ["edge"]


def test_due_filters_leave_out_tasks_without_due_date(client):
    make(client, "none")
    make(client, "jan", "2030-01-10")
    assert titles(client.get("/tasks", params={"due_before": "2031-01-01"})) == ["jan"]
    assert titles(client.get("/tasks", params={"due_after": "2000-01-01"})) == ["jan"]


def test_due_range(client):
    make(client, "jan", "2030-01-10")
    make(client, "feb", "2030-02-10")
    make(client, "mar", "2030-03-10")
    r = client.get("/tasks", params={"due_after": "2030-02-01", "due_before": "2030-02-28"})
    assert titles(r) == ["feb"]


def test_due_after_later_than_due_before_gives_empty(client):
    make(client, "jan", "2030-01-10")
    r = client.get("/tasks", params={"due_after": "2030-03-01", "due_before": "2030-01-01"})
    assert r.status_code == 200
    assert r.json()["items"] == []
    assert r.json()["total"] == 0


@pytest.mark.parametrize("name", ["due_before", "due_after"])
@pytest.mark.parametrize("bad", ["31/01/2030", "2030-02-30", "2030-1-5"])
def test_bad_due_filter_dates_refused(client, name, bad):
    r = client.get("/tasks", params={name: bad})
    assert_error(r, 422, "validation_error", name)


def test_sort_due_date_ascending(client):
    make(client, "feb", "2030-02-10")
    make(client, "jan", "2030-01-10")
    assert titles(client.get("/tasks", params={"sort": "due_date"})) == ["jan", "feb"]


def test_sort_due_date_descending(client):
    make(client, "feb", "2030-02-10")
    make(client, "jan", "2030-01-10")
    assert titles(client.get("/tasks", params={"sort": "-due_date"})) == ["feb", "jan"]


def test_sort_due_date_nulls_last_both_directions(client):
    make(client, "none")
    make(client, "feb", "2030-02-10")
    make(client, "jan", "2030-01-10")
    assert titles(client.get("/tasks", params={"sort": "due_date"})) == ["jan", "feb", "none"]
    assert titles(client.get("/tasks", params={"sort": "-due_date"})) == ["feb", "jan", "none"]


def test_sort_title_both_directions(client):
    make(client, "b")
    make(client, "c")
    make(client, "a")
    assert titles(client.get("/tasks", params={"sort": "title"})) == ["a", "b", "c"]
    assert titles(client.get("/tasks", params={"sort": "-title"})) == ["c", "b", "a"]


def test_sort_created_at_both_directions(client):
    make(client, "first")
    make(client, "second")
    make(client, "third")
    assert titles(client.get("/tasks", params={"sort": "created_at"})) == ["first", "second", "third"]
    assert titles(client.get("/tasks", params={"sort": "-created_at"})) == ["third", "second", "first"]


def test_default_order_is_oldest_first(client):
    make(client, "zzz")
    make(client, "aaa")
    assert titles(client.get("/tasks")) == ["zzz", "aaa"]


def test_sort_applies_across_pages(client):
    for t in ["d", "b", "a", "c"]:
        make(client, t)
    p1 = titles(client.get("/tasks", params={"sort": "title", "page_size": 2, "page": 1}))
    p2 = titles(client.get("/tasks", params={"sort": "title", "page_size": 2, "page": 2}))
    assert p1 + p2 == ["a", "b", "c", "d"]


@pytest.mark.parametrize("bad", ["colour", "-colour", "id", "title;drop table tasks", "", "--title"])
def test_sort_not_allowed_refused(client, bad):
    r = client.get("/tasks", params={"sort": bad})
    assert_error(r, 422, "validation_error", "sort")


# ---------------- get one ----------------

def test_get_one_task(client):
    t = make(client, "Buy milk", "2030-01-31")
    r = client.get(f"/tasks/{t['id']}")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == t["id"]
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2030-01-31"
    assert body["done"] is False
    assert body["created_at"]


def test_get_missing_task_not_found(client):
    r = client.get(f"/tasks/{MISSING_ID}")
    assert_error(r, 404, "not_found")


def test_get_max_64bit_id_is_not_found(client):
    r = client.get(f"/tasks/{MAX_ID}")
    assert_error(r, 404, "not_found")


def test_get_id_beyond_64bit_refused(client):
    r = client.get(f"/tasks/{TOO_BIG_ID}")
    assert_error(r, 422, "validation_error")


def test_get_non_integer_id_refused(client):
    r = client.get("/tasks/abc")
    assert_error(r, 422, "validation_error")


def test_get_after_delete_not_found(client):
    t = make(client, "gone")
    assert client.delete(f"/tasks/{t['id']}").status_code == 204
    assert_error(client.get(f"/tasks/{t['id']}"), 404, "not_found")


# ---------------- update ----------------

def test_patch_done_true(client):
    t = make(client, "Buy milk")
    r = client.patch(f"/tasks/{t['id']}", json={"done": True})
    assert r.status_code == 200
    assert r.json()["done"] is True
    assert r.json()["id"] == t["id"]


def test_patch_done_visible_in_list_and_get(client):
    t = make(client, "Buy milk")
    client.patch(f"/tasks/{t['id']}", json={"done": True})
    assert client.get("/tasks").json()["items"][0]["done"] is True
    assert client.get(f"/tasks/{t['id']}").json()["done"] is True


def test_patch_done_back_to_false(client):
    t = make(client, "x")
    client.patch(f"/tasks/{t['id']}", json={"done": True})
    r = client.patch(f"/tasks/{t['id']}", json={"done": False})
    assert r.status_code == 200
    assert r.json()["done"] is False


def test_patch_title_keeps_done_and_due_date(client):
    t = make(client, "Buy milk", "2030-01-31")
    client.patch(f"/tasks/{t['id']}", json={"done": True})
    r = client.patch(f"/tasks/{t['id']}", json={"title": "Buy oat milk"})
    assert r.status_code == 200
    assert r.json()["title"] == "Buy oat milk"
    assert r.json()["done"] is True
    assert r.json()["due_date"] == "2030-01-31"


def test_patch_title_on_open_task_keeps_done_false(client):
    t = make(client, "Buy milk")
    r = client.patch(f"/tasks/{t['id']}", json={"title": "Buy oat milk"})
    assert r.json()["title"] == "Buy oat milk"
    assert r.json()["done"] is False


def test_patch_due_date_set(client):
    t = make(client, "x")
    r = client.patch(f"/tasks/{t['id']}", json={"due_date": "2031-05-06"})
    assert r.status_code == 200
    assert r.json()["due_date"] == "2031-05-06"
    assert client.get(f"/tasks/{t['id']}").json()["due_date"] == "2031-05-06"


def test_patch_due_date_null_clears(client):
    t = make(client, "x", "2030-01-31")
    r = client.patch(f"/tasks/{t['id']}", json={"due_date": None})
    assert r.status_code == 200
    assert r.json()["due_date"] is None
    assert r.json()["title"] == "x"


def test_patch_missing_task_not_found(client):
    r = client.patch(f"/tasks/{MISSING_ID}", json={"done": True})
    assert_error(r, 404, "not_found")


def test_patch_empty_title_refused_and_title_unchanged(client):
    t = make(client, "Buy milk")
    r = client.patch(f"/tasks/{t['id']}", json={"title": ""})
    assert_error(r, 422, "validation_error", "title")
    assert client.get(f"/tasks/{t['id']}").json()["title"] == "Buy milk"


def test_patch_title_201_chars_refused(client):
    t = make(client, "Buy milk")
    r = client.patch(f"/tasks/{t['id']}", json={"title": "x" * 201})
    assert_error(r, 422, "validation_error", "title")
    assert client.get(f"/tasks/{t['id']}").json()["title"] == "Buy milk"


def test_patch_null_title_refused(client):
    t = make(client, "Buy milk")
    r = client.patch(f"/tasks/{t['id']}", json={"title": None})
    assert_error(r, 422, "validation_error", "title")
    assert client.get(f"/tasks/{t['id']}").json()["title"] == "Buy milk"


def test_patch_null_done_refused(client):
    t = make(client, "x")
    r = client.patch(f"/tasks/{t['id']}", json={"done": None})
    assert_error(r, 422, "validation_error", "done")
    assert client.get(f"/tasks/{t['id']}").json()["done"] is False


def test_patch_non_boolean_done_refused(client):
    t = make(client, "x")
    r = client.patch(f"/tasks/{t['id']}", json={"done": "banana"})
    assert_error(r, 422, "validation_error", "done")


def test_patch_empty_body_refused(client):
    t = make(client, "x")
    r = client.patch(f"/tasks/{t['id']}", json={})
    assert_error(r, 422, "validation_error")


def test_patch_unknown_field_refused(client):
    t = make(client, "x")
    r = client.patch(f"/tasks/{t['id']}", json={"colour": "red"})
    assert_error(r, 422, "validation_error")


def test_patch_cannot_change_id(client):
    t = make(client, "x")
    r = client.patch(f"/tasks/{t['id']}", json={"id": 5})
    assert_error(r, 422, "validation_error")
    assert client.get(f"/tasks/{t['id']}").status_code == 200


def test_patch_bad_due_date_refused(client):
    t = make(client, "x", "2030-01-31")
    r = client.patch(f"/tasks/{t['id']}", json={"due_date": "31/01/2030"})
    assert_error(r, 422, "validation_error", "due_date")
    assert client.get(f"/tasks/{t['id']}").json()["due_date"] == "2030-01-31"


def test_patch_impossible_due_date_refused(client):
    t = make(client, "x")
    r = client.patch(f"/tasks/{t['id']}", json={"due_date": "2030-02-30"})
    assert_error(r, 422, "validation_error", "due_date")


def test_refused_patch_changes_nothing_even_with_valid_parts(client):
    t = make(client, "Original")
    r = client.patch(f"/tasks/{t['id']}", json={"title": "New", "done": True, "colour": "red"})
    assert r.status_code == 422
    after = client.get(f"/tasks/{t['id']}").json()
    assert after["title"] == "Original"
    assert after["done"] is False


def test_refused_patch_with_bad_title_does_not_apply_done(client):
    t = make(client, "Original")
    r = client.patch(f"/tasks/{t['id']}", json={"title": "", "done": True})
    assert r.status_code == 422
    after = client.get(f"/tasks/{t['id']}").json()
    assert after["title"] == "Original"
    assert after["done"] is False


def test_patch_id_beyond_64bit_refused(client):
    r = client.patch(f"/tasks/{TOO_BIG_ID}", json={"done": True})
    assert_error(r, 422, "validation_error")


def test_patch_only_touches_the_target_task(client):
    a = make(client, "A")
    b = make(client, "B")
    client.patch(f"/tasks/{a['id']}", json={"done": True, "title": "A2"})
    other = client.get(f"/tasks/{b['id']}").json()
    assert other["title"] == "B"
    assert other["done"] is False


# ---------------- delete ----------------

def test_delete_returns_204_empty_body(client):
    t = make(client, "x")
    r = client.delete(f"/tasks/{t['id']}")
    assert r.status_code == 204
    assert r.content == b""


def test_delete_removes_from_list(client):
    t1 = make(client, "one")
    t2 = make(client, "two")
    assert client.delete(f"/tasks/{t1['id']}").status_code == 204
    body = client.get("/tasks").json()
    assert [i["id"] for i in body["items"]] == [t2["id"]]
    assert body["total"] == 1


def test_delete_twice_gives_not_found(client):
    t = make(client, "x")
    assert client.delete(f"/tasks/{t['id']}").status_code == 204
    assert_error(client.delete(f"/tasks/{t['id']}"), 404, "not_found")


def test_delete_missing_task_not_found(client):
    assert_error(client.delete(f"/tasks/{MISSING_ID}"), 404, "not_found")


def test_patch_after_delete_not_found(client):
    t = make(client, "x")
    client.delete(f"/tasks/{t['id']}")
    assert_error(client.patch(f"/tasks/{t['id']}", json={"done": True}), 404, "not_found")


def test_delete_id_beyond_64bit_refused(client):
    assert_error(client.delete(f"/tasks/{TOO_BIG_ID}"), 422, "validation_error")


# ---------------- error shape for routes / methods / health ----------------

def test_unknown_route_uses_standard_shape(client):
    r = client.get("/nothing-here")
    assert r.status_code == 404
    body = r.json()
    assert set(body.keys()) == {"code", "message", "field"}


def test_wrong_method_uses_standard_shape(client):
    r = client.put("/tasks", json={"title": "x"})
    assert r.status_code == 405
    assert set(r.json().keys()) == {"code", "message", "field"}


def test_health_still_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}

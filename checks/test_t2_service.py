import ast
import importlib.util
from datetime import date, datetime

import pytest
from sqlalchemy.orm import sessionmaker

from app.db.migrations import run_migrations
from app.db.session import make_engine
from app.errors import NotFoundError, RuleError
from app.services import task_service as svc


@pytest.fixture
def session():
    engine = make_engine("sqlite://")
    run_migrations(engine)
    maker = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    s = maker()
    yield s
    s.close()
    engine.dispose()


def titles(page):
    return [t.title for t in page.items]


# ---------- create ----------

def test_create_returns_task_with_id_title_due_date_and_done_false(session):
    t = svc.create_task(session, "Buy milk", date(2030, 1, 31))
    assert t.id is not None
    assert t.title == "Buy milk"
    assert t.due_date == date(2030, 1, 31)
    assert t.done is False
    assert t.created_at is not None


def test_create_without_due_date_gives_none(session):
    t = svc.create_task(session, "Call Sam")
    assert t.due_date is None
    t2 = svc.create_task(session, "Call Sam again", None)
    assert t2.due_date is None


def test_create_trims_title(session):
    t = svc.create_task(session, "   Buy milk  ")
    assert t.title == "Buy milk"


def test_create_ids_are_different(session):
    a = svc.create_task(session, "a")
    b = svc.create_task(session, "b")
    assert a.id != b.id


@pytest.mark.parametrize("bad", ["", "   ", "\t\n"])
def test_create_empty_or_blank_title_refused(session, bad):
    with pytest.raises(RuleError) as exc:
        svc.create_task(session, bad)
    assert exc.value.field == "title"
    assert "title" in exc.value.message


def test_create_title_of_201_characters_refused_and_names_title(session):
    with pytest.raises(RuleError) as exc:
        svc.create_task(session, "x" * 201)
    assert exc.value.field == "title"
    assert "title" in exc.value.message


def test_create_title_of_200_characters_accepted(session):
    t = svc.create_task(session, "x" * 200)
    assert len(t.title) == 200


def test_create_title_of_1_character_accepted(session):
    assert svc.create_task(session, "a").title == "a"


def test_create_title_200_chars_plus_padding_spaces_accepted(session):
    t = svc.create_task(session, "  " + "x" * 200 + "  ")
    assert t.title == "x" * 200


def test_create_title_not_a_string_refused(session):
    with pytest.raises(RuleError) as exc:
        svc.create_task(session, 123)
    assert exc.value.field == "title"


def test_create_due_date_in_wrong_form_refused_and_names_due_date(session):
    with pytest.raises(RuleError) as exc:
        svc.create_task(session, "Buy milk", "31/01/2030")
    assert exc.value.field == "due_date"
    assert "due_date" in exc.value.message


def test_create_due_date_as_datetime_refused(session):
    with pytest.raises(RuleError) as exc:
        svc.create_task(session, "Buy milk", datetime(2030, 1, 31, 10, 0))
    assert exc.value.field == "due_date"


def test_create_past_due_date_allowed(session):
    t = svc.create_task(session, "Old", date(2000, 1, 1))
    assert t.due_date == date(2000, 1, 1)


def test_refused_create_stores_nothing(session):
    with pytest.raises(RuleError):
        svc.create_task(session, "")
    with pytest.raises(RuleError):
        svc.create_task(session, "ok", "bad")
    assert svc.list_tasks(session).total == 0


# ---------- get ----------

def test_get_returns_title_due_date_done_and_created_at(session):
    t = svc.create_task(session, "Buy milk", date(2030, 1, 31))
    got = svc.get_task(session, t.id)
    assert got.title == "Buy milk"
    assert got.due_date == date(2030, 1, 31)
    assert got.done is False
    assert got.created_at is not None


def test_get_missing_raises_not_found(session):
    with pytest.raises(NotFoundError) as exc:
        svc.get_task(session, 999)
    assert exc.value.field == "id"
    assert exc.value.message == "task was not found"


def test_get_after_delete_raises_not_found(session):
    t = svc.create_task(session, "a")
    svc.delete_task(session, t.id)
    with pytest.raises(NotFoundError):
        svc.get_task(session, t.id)


# ---------- update ----------

def test_update_done_true_and_visible_in_list(session):
    t = svc.create_task(session, "a")
    out = svc.update_task(session, t.id, {"done": True})
    assert out.done is True
    page = svc.list_tasks(session)
    assert [x.done for x in page.items if x.id == t.id] == [True]


def test_update_title_keeps_done_as_it_was(session):
    t = svc.create_task(session, "Buy milk")
    svc.update_task(session, t.id, {"done": True})
    out = svc.update_task(session, t.id, {"title": "Buy oat milk"})
    assert out.title == "Buy oat milk"
    assert out.done is True
    assert svc.get_task(session, t.id).title == "Buy oat milk"


def test_update_title_keeps_due_date(session):
    t = svc.create_task(session, "a", date(2030, 1, 1))
    out = svc.update_task(session, t.id, {"title": "b"})
    assert out.due_date == date(2030, 1, 1)


def test_update_title_is_trimmed(session):
    t = svc.create_task(session, "a")
    out = svc.update_task(session, t.id, {"title": "  new  "})
    assert out.title == "new"


def test_update_missing_task_raises_not_found(session):
    with pytest.raises(NotFoundError) as exc:
        svc.update_task(session, 999, {"done": True})
    assert exc.value.field == "id"


def test_update_missing_task_with_bad_title_still_not_found(session):
    with pytest.raises(NotFoundError):
        svc.update_task(session, 999, {"title": ""})


def test_update_empty_title_refused_and_stored_title_unchanged(session):
    t = svc.create_task(session, "Buy milk")
    with pytest.raises(RuleError) as exc:
        svc.update_task(session, t.id, {"title": ""})
    assert exc.value.field == "title"
    assert svc.get_task(session, t.id).title == "Buy milk"


def test_update_title_too_long_refused(session):
    t = svc.create_task(session, "Buy milk")
    with pytest.raises(RuleError) as exc:
        svc.update_task(session, t.id, {"title": "x" * 201})
    assert exc.value.field == "title"
    assert svc.get_task(session, t.id).title == "Buy milk"


def test_update_title_none_refused(session):
    t = svc.create_task(session, "Buy milk")
    with pytest.raises(RuleError) as exc:
        svc.update_task(session, t.id, {"title": None})
    assert exc.value.field == "title"
    assert svc.get_task(session, t.id).title == "Buy milk"


def test_update_refused_change_applies_nothing_even_for_valid_fields(session):
    t = svc.create_task(session, "Buy milk")
    with pytest.raises(RuleError):
        svc.update_task(session, t.id, {"done": True, "title": ""})
    got = svc.get_task(session, t.id)
    assert got.done is False
    assert got.title == "Buy milk"


def test_update_due_date_can_be_set_to_null(session):
    t = svc.create_task(session, "a", date(2030, 1, 1))
    out = svc.update_task(session, t.id, {"due_date": None})
    assert out.due_date is None
    assert svc.get_task(session, t.id).due_date is None


def test_update_due_date_can_be_set_to_new_date(session):
    t = svc.create_task(session, "a")
    out = svc.update_task(session, t.id, {"due_date": date(2031, 5, 5)})
    assert out.due_date == date(2031, 5, 5)


def test_update_past_due_date_allowed(session):
    t = svc.create_task(session, "a")
    out = svc.update_task(session, t.id, {"due_date": date(1999, 12, 31)})
    assert out.due_date == date(1999, 12, 31)


def test_update_due_date_wrong_type_refused(session):
    t = svc.create_task(session, "a", date(2030, 1, 1))
    with pytest.raises(RuleError) as exc:
        svc.update_task(session, t.id, {"due_date": "31/01/2030"})
    assert exc.value.field == "due_date"
    assert svc.get_task(session, t.id).due_date == date(2030, 1, 1)


def test_update_done_can_go_back_to_false(session):
    t = svc.create_task(session, "a")
    svc.update_task(session, t.id, {"done": True})
    out = svc.update_task(session, t.id, {"done": False})
    assert out.done is False
    assert svc.get_task(session, t.id).done is False


@pytest.mark.parametrize("bad", ["yes", 1, 0, None])
def test_update_done_not_a_bool_refused(session, bad):
    t = svc.create_task(session, "a")
    with pytest.raises(RuleError) as exc:
        svc.update_task(session, t.id, {"done": bad})
    assert exc.value.field == "done"
    assert svc.get_task(session, t.id).done is False


def test_update_with_empty_changes_changes_nothing(session):
    t = svc.create_task(session, "a", date(2030, 1, 1))
    out = svc.update_task(session, t.id, {})
    assert out.title == "a"
    assert out.due_date == date(2030, 1, 1)
    assert out.done is False


@pytest.mark.parametrize("key", ["id", "created_at", "colour"])
def test_update_unknown_or_protected_key_refused(session, key):
    t = svc.create_task(session, "a")
    with pytest.raises(RuleError) as exc:
        svc.update_task(session, t.id, {key: 5})
    assert exc.value.field == key
    assert svc.get_task(session, t.id).id == t.id


# ---------- delete ----------

def test_delete_removes_task_from_list(session):
    a = svc.create_task(session, "one")
    b = svc.create_task(session, "two")
    svc.delete_task(session, a.id)
    page = svc.list_tasks(session)
    assert [t.id for t in page.items] == [b.id]
    assert page.total == 1


def test_delete_twice_raises_not_found(session):
    a = svc.create_task(session, "one")
    svc.delete_task(session, a.id)
    with pytest.raises(NotFoundError):
        svc.delete_task(session, a.id)


def test_delete_missing_raises_not_found(session):
    with pytest.raises(NotFoundError):
        svc.delete_task(session, 999)


# ---------- list: paging ----------

def make_many(session, n):
    return [svc.create_task(session, f"task {i:02d}") for i in range(n)]


def test_list_defaults_with_25_tasks(session):
    make_many(session, 25)
    page = svc.list_tasks(session)
    assert len(page.items) == 20
    assert page.page == 1
    assert page.page_size == 20
    assert page.total == 25


def test_list_page_2_has_5_tasks(session):
    make_many(session, 25)
    page = svc.list_tasks(session, page=2, page_size=20)
    assert len(page.items) == 5
    assert page.page == 2
    assert page.total == 25


def test_list_pages_do_not_overlap_and_cover_all(session):
    made = make_many(session, 25)
    p1 = svc.list_tasks(session, page=1, page_size=20)
    p2 = svc.list_tasks(session, page=2, page_size=20)
    ids = [t.id for t in p1.items] + [t.id for t in p2.items]
    assert sorted(ids) == sorted(t.id for t in made)
    assert len(set(ids)) == 25


def test_list_page_past_the_end_is_empty_with_real_total(session):
    make_many(session, 25)
    page = svc.list_tasks(session, page=5, page_size=20)
    assert page.items == []
    assert page.total == 25


def test_list_empty_database(session):
    page = svc.list_tasks(session)
    assert page.items == []
    assert page.total == 0


def test_list_page_size_101_refused(session):
    with pytest.raises(RuleError) as exc:
        svc.list_tasks(session, page_size=101)
    assert exc.value.field == "page_size"
    assert "page_size" in exc.value.message


def test_list_page_size_100_allowed(session):
    make_many(session, 3)
    page = svc.list_tasks(session, page_size=100)
    assert page.page_size == 100
    assert len(page.items) == 3


@pytest.mark.parametrize("size", [0, -1])
def test_list_page_size_below_1_refused(session, size):
    with pytest.raises(RuleError) as exc:
        svc.list_tasks(session, page_size=size)
    assert exc.value.field == "page_size"


@pytest.mark.parametrize("page", [0, -3])
def test_list_page_below_1_refused(session, page):
    with pytest.raises(RuleError) as exc:
        svc.list_tasks(session, page=page)
    assert exc.value.field == "page"


def test_list_page_size_one_returns_one(session):
    make_many(session, 3)
    page = svc.list_tasks(session, page_size=1, page=3)
    assert len(page.items) == 1
    assert page.total == 3


def test_constants_have_documented_values():
    assert svc.DEFAULT_PAGE_SIZE == 20
    assert svc.MAX_PAGE_SIZE == 100
    assert tuple(svc.SORT_FIELDS) == ("created_at", "due_date", "title")
    assert tuple(svc.ORDERS) == ("asc", "desc")


# ---------- list: search ----------

def test_search_finds_only_matching_title(session):
    svc.create_task(session, "Buy milk")
    svc.create_task(session, "Call Sam")
    page = svc.list_tasks(session, q="milk")
    assert titles(page) == ["Buy milk"]
    assert page.total == 1


def test_search_is_case_insensitive(session):
    svc.create_task(session, "Buy Milk")
    svc.create_task(session, "Call Sam")
    assert titles(svc.list_tasks(session, q="MILK")) == ["Buy Milk"]
    assert titles(svc.list_tasks(session, q="buy m")) == ["Buy Milk"]


def test_search_is_contains_match(session):
    svc.create_task(session, "Buy milk today")
    assert titles(svc.list_tasks(session, q="milk")) == ["Buy milk today"]


def test_search_percent_is_literal(session):
    svc.create_task(session, "100% done")
    svc.create_task(session, "plain")
    assert titles(svc.list_tasks(session, q="%")) == ["100% done"]


def test_search_underscore_is_literal(session):
    svc.create_task(session, "a_b")
    svc.create_task(session, "axb")
    assert titles(svc.list_tasks(session, q="a_b")) == ["a_b"]
    assert titles(svc.list_tasks(session, q="_")) == ["a_b"]


def test_search_backslash_is_literal(session):
    svc.create_task(session, "a\\b")
    svc.create_task(session, "ab")
    assert titles(svc.list_tasks(session, q="\\")) == ["a\\b"]


def test_search_empty_or_blank_means_no_filter(session):
    svc.create_task(session, "one")
    svc.create_task(session, "two")
    assert svc.list_tasks(session, q="").total == 2
    assert svc.list_tasks(session, q="   ").total == 2


def test_search_is_stripped(session):
    svc.create_task(session, "Buy milk")
    svc.create_task(session, "Call Sam")
    assert titles(svc.list_tasks(session, q="  milk ")) == ["Buy milk"]


def test_search_no_match_gives_empty_and_zero_total(session):
    svc.create_task(session, "Buy milk")
    page = svc.list_tasks(session, q="zzz")
    assert page.items == []
    assert page.total == 0


def test_search_with_sql_text_is_treated_as_plain_text(session):
    svc.create_task(session, "keep me")
    page = svc.list_tasks(session, q="'; DROP TABLE tasks; --")
    assert page.total == 0
    assert svc.list_tasks(session).total == 1


def test_search_total_counts_only_matches_across_pages(session):
    for i in range(5):
        svc.create_task(session, f"milk {i}")
    for i in range(4):
        svc.create_task(session, f"other {i}")
    page = svc.list_tasks(session, q="milk", page=1, page_size=2)
    assert len(page.items) == 2
    assert page.total == 5


# ---------- list: done filter ----------

def test_done_false_returns_open_tasks(session):
    a = svc.create_task(session, "a")
    svc.create_task(session, "b")
    svc.create_task(session, "c")
    svc.update_task(session, a.id, {"done": True})
    page = svc.list_tasks(session, done=False)
    assert page.total == 2
    assert len(page.items) == 2
    assert all(t.done is False for t in page.items)


def test_done_true_returns_done_tasks(session):
    a = svc.create_task(session, "a")
    svc.create_task(session, "b")
    svc.update_task(session, a.id, {"done": True})
    page = svc.list_tasks(session, done=True)
    assert [t.id for t in page.items] == [a.id]
    assert page.total == 1


def test_done_none_returns_everything(session):
    a = svc.create_task(session, "a")
    svc.create_task(session, "b")
    svc.update_task(session, a.id, {"done": True})
    assert svc.list_tasks(session, done=None).total == 2


# ---------- list: due date range ----------

def test_due_before_returns_only_earlier_task(session):
    svc.create_task(session, "jan", date(2030, 1, 10))
    svc.create_task(session, "feb", date(2030, 2, 10))
    page = svc.list_tasks(session, due_before=date(2030, 1, 31))
    assert titles(page) == ["jan"]
    assert page.total == 1


def test_due_after_returns_only_later_task(session):
    svc.create_task(session, "jan", date(2030, 1, 10))
    svc.create_task(session, "feb", date(2030, 2, 10))
    page = svc.list_tasks(session, due_after=date(2030, 1, 31))
    assert titles(page) == ["feb"]


def test_due_bounds_are_inclusive(session):
    svc.create_task(session, "on-start", date(2030, 1, 10))
    svc.create_task(session, "on-end", date(2030, 1, 20))
    svc.create_task(session, "outside", date(2030, 1, 21))
    page = svc.list_tasks(session, due_after=date(2030, 1, 10), due_before=date(2030, 1, 20))
    assert sorted(titles(page)) == ["on-end", "on-start"]
    assert page.total == 2


def test_tasks_without_due_date_left_out_when_due_before_used(session):
    svc.create_task(session, "none")
    svc.create_task(session, "jan", date(2030, 1, 10))
    assert titles(svc.list_tasks(session, due_before=date(2031, 1, 1))) == ["jan"]


def test_tasks_without_due_date_left_out_when_due_after_used(session):
    svc.create_task(session, "none")
    svc.create_task(session, "jan", date(2030, 1, 10))
    assert titles(svc.list_tasks(session, due_after=date(2000, 1, 1))) == ["jan"]


def test_tasks_without_due_date_included_when_no_range_used(session):
    svc.create_task(session, "none")
    svc.create_task(session, "jan", date(2030, 1, 10))
    assert svc.list_tasks(session).total == 2


def test_due_after_later_than_due_before_gives_empty_not_error(session):
    svc.create_task(session, "jan", date(2030, 1, 10))
    page = svc.list_tasks(session, due_after=date(2030, 3, 1), due_before=date(2030, 1, 1))
    assert page.items == []
    assert page.total == 0


def test_filters_combine(session):
    a = svc.create_task(session, "Buy milk", date(2030, 1, 10))
    svc.create_task(session, "Buy bread", date(2030, 1, 10))
    svc.create_task(session, "Buy milk later", date(2030, 6, 10))
    svc.update_task(session, a.id, {"done": True})
    page = svc.list_tasks(session, q="milk", done=True, due_before=date(2030, 1, 31))
    assert [t.id for t in page.items] == [a.id]
    assert page.total == 1


# ---------- list: sorting ----------

def test_sort_due_date_ascending_puts_january_first(session):
    svc.create_task(session, "feb", date(2030, 2, 10))
    svc.create_task(session, "jan", date(2030, 1, 10))
    page = svc.list_tasks(session, sort="due_date", order="asc")
    assert titles(page) == ["jan", "feb"]


def test_sort_due_date_descending_puts_february_first(session):
    svc.create_task(session, "jan", date(2030, 1, 10))
    svc.create_task(session, "feb", date(2030, 2, 10))
    page = svc.list_tasks(session, sort="due_date", order="desc")
    assert titles(page) == ["feb", "jan"]


@pytest.mark.parametrize("order", ["asc", "desc"])
def test_sort_due_date_nulls_come_last_in_both_directions(session, order):
    svc.create_task(session, "none")
    svc.create_task(session, "jan", date(2030, 1, 10))
    svc.create_task(session, "feb", date(2030, 2, 10))
    page = svc.list_tasks(session, sort="due_date", order=order)
    assert titles(page)[-1] == "none"


def test_sort_title_ascending_and_descending(session):
    for name in ["banana", "cherry", "apple"]:
        svc.create_task(session, name)
    assert titles(svc.list_tasks(session, sort="title", order="asc")) == ["apple", "banana", "cherry"]
    assert titles(svc.list_tasks(session, sort="title", order="desc")) == ["cherry", "banana", "apple"]


def test_sort_created_at_ascending_is_creation_order(session):
    made = [svc.create_task(session, n) for n in ["x", "a", "m"]]
    page = svc.list_tasks(session, sort="created_at", order="asc")
    assert [t.id for t in page.items] == [t.id for t in made]


def test_sort_created_at_descending_is_newest_first(session):
    made = [svc.create_task(session, n) for n in ["x", "a", "m"]]
    page = svc.list_tasks(session, sort="created_at", order="desc")
    assert [t.id for t in page.items] == [t.id for t in reversed(made)]


def test_default_order_is_oldest_first(session):
    made = [svc.create_task(session, n) for n in ["z", "y", "x"]]
    page = svc.list_tasks(session)
    assert [t.id for t in page.items] == [t.id for t in made]


def test_ties_broken_by_id_in_same_direction_ascending(session):
    made = [svc.create_task(session, "same", date(2030, 1, 1)) for _ in range(4)]
    page = svc.list_tasks(session, sort="due_date", order="asc")
    assert [t.id for t in page.items] == [t.id for t in made]


def test_ties_broken_by_id_in_same_direction_descending(session):
    made = [svc.create_task(session, "same", date(2030, 1, 1)) for _ in range(4)]
    page = svc.list_tasks(session, sort="due_date", order="desc")
    assert [t.id for t in page.items] == [t.id for t in reversed(made)]


def test_paging_over_tied_values_is_stable_and_complete(session):
    made = [svc.create_task(session, "same", date(2030, 1, 1)) for _ in range(5)]
    seen = []
    for p in (1, 2, 3):
        seen += [t.id for t in svc.list_tasks(session, sort="title", page=p, page_size=2).items]
    assert seen == [t.id for t in made]


def test_sort_by_unknown_field_refused_and_names_sort(session):
    with pytest.raises(RuleError) as exc:
        svc.list_tasks(session, sort="colour")
    assert exc.value.field == "sort"
    assert "sort" in exc.value.message


def test_sort_by_unknown_field_with_sql_text_refused(session):
    with pytest.raises(RuleError) as exc:
        svc.list_tasks(session, sort="title; DROP TABLE tasks")
    assert exc.value.field == "sort"


def test_unknown_order_refused_and_names_order(session):
    with pytest.raises(RuleError) as exc:
        svc.list_tasks(session, order="sideways")
    assert exc.value.field == "order"


def test_page_is_a_frozen_value_with_expected_fields(session):
    make_many(session, 2)
    page = svc.list_tasks(session)
    assert hasattr(page, "items") and hasattr(page, "total")
    assert hasattr(page, "page") and hasattr(page, "page_size")
    with pytest.raises(Exception):
        page.total = 99


# ---------- layering ----------

def test_service_module_does_not_import_fastapi():
    spec = importlib.util.find_spec("app.services.task_service")
    with open(spec.origin, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "fastapi" not in imported
    assert "starlette" not in imported

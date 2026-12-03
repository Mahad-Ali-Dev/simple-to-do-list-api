from datetime import date

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import sessionmaker

from app.db.migrations import run_migrations
from app.db.models import Task
from app.db.session import make_engine
from app.repositories import task_repository as repo
from app.services import task_service as svc


@pytest.fixture
def env():
    engine = make_engine("sqlite://")
    run_migrations(engine)
    maker = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    s = maker()
    yield engine, s
    s.close()
    engine.dispose()


@pytest.fixture
def session(env):
    return env[1]


def lst(session, **kw):
    args = dict(page=1, page_size=100, q=None, done=None, due_after=None,
                due_before=None, sort="created_at", order="asc")
    args.update(kw)
    return repo.list_tasks(session, **args)


def cnt(session, **kw):
    args = dict(q=None, done=None, due_after=None, due_before=None)
    args.update(kw)
    return repo.count_tasks(session, **args)


# ---------- create / get ----------

def test_create_returns_task_with_id_done_false_and_created_at(session):
    t = repo.create_task(session, "Buy milk", date(2030, 1, 31))
    assert isinstance(t, Task)
    assert t.id is not None
    assert t.title == "Buy milk"
    assert t.due_date == date(2030, 1, 31)
    assert t.done is False
    assert t.created_at is not None


def test_create_with_null_due_date(session):
    assert repo.create_task(session, "x", None).due_date is None


def test_get_returns_task(session):
    t = repo.create_task(session, "x", None)
    assert repo.get_task(session, t.id).title == "x"


def test_get_missing_returns_none(session):
    assert repo.get_task(session, 999) is None


# ---------- update ----------

def test_update_sets_given_keys_only(session):
    t = repo.create_task(session, "x", date(2030, 1, 1))
    out = repo.update_task(session, t, {"done": True})
    assert out.done is True
    assert out.title == "x"
    assert out.due_date == date(2030, 1, 1)


def test_update_sets_none_value_as_given(session):
    t = repo.create_task(session, "x", date(2030, 1, 1))
    out = repo.update_task(session, t, {"due_date": None})
    assert out.due_date is None
    assert repo.get_task(session, t.id).due_date is None


# ---------- delete ----------

def test_delete_returns_true_then_false(session):
    t = repo.create_task(session, "x", None)
    assert repo.delete_task(session, t.id) is True
    assert repo.delete_task(session, t.id) is False
    assert repo.get_task(session, t.id) is None


def test_delete_missing_returns_false(session):
    assert repo.delete_task(session, 999) is False


def test_delete_removes_only_that_task(session):
    a = repo.create_task(session, "a", None)
    b = repo.create_task(session, "b", None)
    repo.delete_task(session, a.id)
    assert [t.id for t in lst(session)] == [b.id]


# ---------- list ----------

def test_sort_columns_whitelist():
    assert set(repo.SORT_COLUMNS) == {"created_at", "due_date", "title"}


def test_list_unknown_sort_raises_value_error(session):
    with pytest.raises(ValueError):
        lst(session, sort="colour")


def test_list_unknown_order_raises_value_error(session):
    with pytest.raises(ValueError):
        lst(session, order="sideways")


def test_list_offset_and_limit(session):
    made = [repo.create_task(session, f"t{i}", None) for i in range(7)]
    p1 = lst(session, page=1, page_size=3)
    p2 = lst(session, page=2, page_size=3)
    p3 = lst(session, page=3, page_size=3)
    p4 = lst(session, page=4, page_size=3)
    assert [t.id for t in p1] == [t.id for t in made[0:3]]
    assert [t.id for t in p2] == [t.id for t in made[3:6]]
    assert [t.id for t in p3] == [t.id for t in made[6:7]]
    assert p4 == []


def test_list_empty(session):
    assert lst(session) == []
    assert cnt(session) == 0


def test_list_desc_title_with_id_tiebreak(session):
    a = repo.create_task(session, "same", None)
    b = repo.create_task(session, "same", None)
    c = repo.create_task(session, "zzz", None)
    out = lst(session, sort="title", order="desc")
    assert [t.id for t in out] == [c.id, b.id, a.id]
    out = lst(session, sort="title", order="asc")
    assert [t.id for t in out] == [a.id, b.id, c.id]


@pytest.mark.parametrize("order", ["asc", "desc"])
def test_list_due_date_sort_nulls_last(session, order):
    repo.create_task(session, "none", None)
    repo.create_task(session, "jan", date(2030, 1, 1))
    repo.create_task(session, "feb", date(2030, 2, 1))
    out = lst(session, sort="due_date", order=order)
    assert out[-1].title == "none"
    assert [t.title for t in out[:2]] == (["jan", "feb"] if order == "asc" else ["feb", "jan"])


# ---------- filters ----------

def test_search_case_insensitive(session):
    repo.create_task(session, "Buy Milk", None)
    repo.create_task(session, "Call Sam", None)
    assert [t.title for t in lst(session, q="milk")] == ["Buy Milk"]


def test_search_escapes_percent_underscore_backslash(session):
    repo.create_task(session, "50% off", None)
    repo.create_task(session, "a_b", None)
    repo.create_task(session, "axb", None)
    repo.create_task(session, "back\\slash", None)
    repo.create_task(session, "plain", None)
    assert [t.title for t in lst(session, q="%")] == ["50% off"]
    assert [t.title for t in lst(session, q="_")] == ["a_b"]
    assert [t.title for t in lst(session, q="\\")] == ["back\\slash"]
    assert cnt(session, q="%") == 1
    assert cnt(session, q="_") == 1
    assert cnt(session, q="\\") == 1


def test_search_none_and_empty_mean_no_filter(session):
    repo.create_task(session, "a", None)
    repo.create_task(session, "b", None)
    assert len(lst(session, q=None)) == 2
    assert len(lst(session, q="")) == 2
    assert cnt(session, q="") == 2


def test_search_injection_text_is_bound_not_executed(session):
    repo.create_task(session, "x'; DROP TABLE tasks; --", None)
    repo.create_task(session, "other", None)
    out = lst(session, q="'; DROP TABLE tasks; --")
    assert [t.title for t in out] == ["x'; DROP TABLE tasks; --"]
    assert cnt(session) == 2


def test_done_filter(session):
    a = repo.create_task(session, "a", None)
    repo.create_task(session, "b", None)
    repo.create_task(session, "c", None)
    repo.update_task(session, a, {"done": True})
    assert len(lst(session, done=False)) == 2
    assert len(lst(session, done=True)) == 1
    assert len(lst(session, done=None)) == 3


def test_due_range_inclusive_and_excludes_null(session):
    repo.create_task(session, "none", None)
    repo.create_task(session, "before", date(2030, 1, 9))
    repo.create_task(session, "start", date(2030, 1, 10))
    repo.create_task(session, "end", date(2030, 1, 20))
    repo.create_task(session, "after", date(2030, 1, 21))
    out = lst(session, due_after=date(2030, 1, 10), due_before=date(2030, 1, 20))
    assert sorted(t.title for t in out) == ["end", "start"]
    only_before = lst(session, due_before=date(2030, 1, 10))
    assert sorted(t.title for t in only_before) == ["before", "start"]
    only_after = lst(session, due_after=date(2030, 1, 20))
    assert sorted(t.title for t in only_after) == ["after", "end"]


def test_due_after_later_than_due_before_is_empty(session):
    repo.create_task(session, "a", date(2030, 1, 10))
    assert lst(session, due_after=date(2030, 2, 1), due_before=date(2030, 1, 1)) == []
    assert cnt(session, due_after=date(2030, 2, 1), due_before=date(2030, 1, 1)) == 0


# ---------- count ----------

def test_count_ignores_paging_and_matches_filters(session):
    for i in range(30):
        repo.create_task(session, f"milk {i}" if i % 2 == 0 else f"other {i}", date(2030, 1, 1 + i % 28))
    for kw in [
        {},
        {"q": "milk"},
        {"due_before": date(2030, 1, 10)},
        {"due_after": date(2030, 1, 20)},
        {"q": "milk", "due_after": date(2030, 1, 5), "due_before": date(2030, 1, 25)},
    ]:
        assert cnt(session, **kw) == len(lst(session, **kw)), kw


def test_count_matches_done_filter(session):
    a = repo.create_task(session, "a", None)
    repo.create_task(session, "b", None)
    repo.update_task(session, a, {"done": True})
    assert cnt(session, done=True) == 1
    assert cnt(session, done=False) == 1
    assert cnt(session) == 2


# ---------- query shape ----------

def test_service_list_runs_one_count_query_and_one_select(env):
    engine, session = env
    for i in range(5):
        svc.create_task(session, f"t{i}")
    statements = []

    def grab(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", grab)
    try:
        svc.list_tasks(session, page=1, page_size=2, q="t")
    finally:
        event.remove(engine, "before_cursor_execute", grab)
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    counts = [s for s in selects if "COUNT(" in s.upper()]
    assert len(counts) == 1
    assert len(selects) == 2


def test_queries_use_bound_parameters_not_inlined_values(env):
    engine, session = env
    repo.create_task(session, "needle-value", date(2030, 1, 1))
    statements = []

    def grab(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", grab)
    try:
        lst(session, q="needle-value", due_after=date(2030, 1, 1))
        cnt(session, q="needle-value", due_after=date(2030, 1, 1))
    finally:
        event.remove(engine, "before_cursor_execute", grab)
    assert statements
    for s in statements:
        assert "needle-value" not in s
        assert "2030-01-01" not in s


def test_tasks_table_still_exists_after_injection_attempts(env):
    engine, session = env
    lst(session, q="'; DROP TABLE tasks; --")
    cnt(session, q="'; DROP TABLE tasks; --")
    rows = session.execute(text("SELECT COUNT(*) FROM tasks")).scalar()
    assert rows == 0

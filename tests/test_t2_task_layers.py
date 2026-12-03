from collections.abc import Iterator
from datetime import date, datetime

import pytest
from sqlalchemy.orm import Session

from app.db.migrations import run_migrations
from app.db.session import SessionLocal, engine
from app.errors import NotFoundError, RuleError
from app.repositories import task_repository as repo
from app.services import task_service as service

NO_FILTERS = {"q": None, "done": None, "due_after": None, "due_before": None}
LIST_DEFAULTS = {**NO_FILTERS, "page": 1, "page_size": 20, "sort": "created_at", "order": "asc"}


@pytest.fixture
def session() -> Iterator[Session]:
    engine.dispose()
    run_migrations(engine)
    with SessionLocal() as s:
        yield s
    engine.dispose()


def _make(session: Session, title: str, due: date | None = None, done: bool = False):
    task = repo.create_task(session, title, due)
    if done:
        repo.update_task(session, task, {"done": True})
    return task


def _titles(tasks) -> list[str]:
    return [t.title for t in tasks]


def _repo_list(session: Session, **overrides):
    return repo.list_tasks(session, **{**LIST_DEFAULTS, **overrides})


# ---- repository ----

def test_repo_create_sets_id_done_created_at(session: Session) -> None:
    task = repo.create_task(session, "Buy milk", date(2030, 1, 31))
    assert task.id == 1
    assert task.done is False
    assert task.due_date == date(2030, 1, 31)
    assert task.created_at is not None


def test_repo_get_missing_is_none(session: Session) -> None:
    assert repo.get_task(session, 999) is None


def test_repo_get_returns_task(session: Session) -> None:
    task = _make(session, "a")
    assert repo.get_task(session, task.id) is task


def test_repo_update_sets_none_as_given(session: Session) -> None:
    task = _make(session, "a", date(2030, 1, 1))
    repo.update_task(session, task, {"due_date": None, "title": "b"})
    assert task.due_date is None
    assert task.title == "b"


def test_repo_delete_returns_flag(session: Session) -> None:
    task = _make(session, "a")
    assert repo.delete_task(session, task.id) is True
    assert repo.delete_task(session, task.id) is False
    assert repo.get_task(session, task.id) is None


def test_repo_paging_offset_and_limit(session: Session) -> None:
    for i in range(5):
        _make(session, f"t{i}")
    assert _titles(_repo_list(session, page=2, page_size=2)) == ["t2", "t3"]
    assert _titles(_repo_list(session, page=3, page_size=2)) == ["t4"]


def test_repo_search_is_case_insensitive(session: Session) -> None:
    _make(session, "Buy milk")
    _make(session, "Call Sam")
    assert _titles(_repo_list(session, q="MILK")) == ["Buy milk"]


def test_repo_search_escapes_wildcards(session: Session) -> None:
    _make(session, "100% done")
    _make(session, "100 done")
    _make(session, "a_b")
    _make(session, "axb")
    _make(session, "back\\slash")
    assert _titles(_repo_list(session, q="%")) == ["100% done"]
    assert _titles(_repo_list(session, q="_")) == ["a_b"]
    assert _titles(_repo_list(session, q="\\")) == ["back\\slash"]


def test_repo_search_with_quote_is_bound(session: Session) -> None:
    _make(session, "it's")
    assert _titles(_repo_list(session, q="'; DROP TABLE tasks; --")) == []
    assert _titles(_repo_list(session, q="it's")) == ["it's"]


def test_repo_done_filter(session: Session) -> None:
    _make(session, "a", done=True)
    _make(session, "b")
    _make(session, "c")
    assert len(_repo_list(session, done=False)) == 2
    assert _titles(_repo_list(session, done=True)) == ["a"]


def test_repo_due_range_is_inclusive_and_skips_null(session: Session) -> None:
    _make(session, "none")
    _make(session, "jan", date(2030, 1, 10))
    _make(session, "feb", date(2030, 2, 10))
    assert _titles(_repo_list(session, due_before=date(2030, 1, 31))) == ["jan"]
    assert _titles(_repo_list(session, due_after=date(2030, 1, 10))) == ["jan", "feb"]
    assert _titles(_repo_list(session, due_after=date(2030, 2, 10), due_before=date(2030, 2, 10))) == ["feb"]


def test_repo_sort_due_date_nulls_last_both_ways(session: Session) -> None:
    _make(session, "none")
    _make(session, "feb", date(2030, 2, 10))
    _make(session, "jan", date(2030, 1, 10))
    assert _titles(_repo_list(session, sort="due_date", order="asc")) == ["jan", "feb", "none"]
    assert _titles(_repo_list(session, sort="due_date", order="desc")) == ["feb", "jan", "none"]


def test_repo_sort_title_with_id_tiebreak(session: Session) -> None:
    first = _make(session, "same")
    second = _make(session, "same")
    _make(session, "alpha")
    asc = _repo_list(session, sort="title", order="asc")
    assert [t.id for t in asc] == [3, first.id, second.id]
    desc = _repo_list(session, sort="title", order="desc")
    assert [t.id for t in desc] == [second.id, first.id, 3]


def test_repo_unknown_sort_or_order_raises(session: Session) -> None:
    with pytest.raises(ValueError):
        _repo_list(session, sort="colour")
    with pytest.raises(ValueError):
        _repo_list(session, order="sideways")


def test_repo_count_uses_same_filters(session: Session) -> None:
    _make(session, "Buy milk", date(2030, 1, 10), done=True)
    _make(session, "Call Sam", date(2030, 2, 10))
    _make(session, "none")
    assert repo.count_tasks(session, **NO_FILTERS) == 3
    assert repo.count_tasks(session, **{**NO_FILTERS, "q": "milk"}) == 1
    assert repo.count_tasks(session, **{**NO_FILTERS, "done": False}) == 2
    assert repo.count_tasks(session, **{**NO_FILTERS, "due_before": date(2030, 12, 31)}) == 2


# ---- service: create ----

def test_service_create_with_due_date(session: Session) -> None:
    task = service.create_task(session, "Buy milk", date(2030, 1, 31))
    assert (task.id, task.title, task.due_date, task.done) == (1, "Buy milk", date(2030, 1, 31), False)


def test_service_create_without_due_date(session: Session) -> None:
    assert service.create_task(session, "Call Sam").due_date is None


def test_service_create_trims_title(session: Session) -> None:
    assert service.create_task(session, "  Buy milk  ").title == "Buy milk"


@pytest.mark.parametrize("title", ["", "   ", "x" * 201, None, 5])
def test_service_create_bad_title(session: Session, title) -> None:
    with pytest.raises(RuleError) as exc:
        service.create_task(session, title)
    assert exc.value.field == "title"
    assert exc.value.message == "title must be 1 to 200 characters long"
    assert repo.count_tasks(session, **NO_FILTERS) == 0


def test_service_create_title_limits_ok(session: Session) -> None:
    assert len(service.create_task(session, "x" * 200).title) == 200
    assert service.create_task(session, "x").title == "x"


@pytest.mark.parametrize("due", ["31/01/2030", datetime(2030, 1, 31, 8, 0)])
def test_service_create_bad_due_date(session: Session, due) -> None:
    with pytest.raises(RuleError) as exc:
        service.create_task(session, "ok", due)
    assert exc.value.field == "due_date"


def test_service_create_allows_past_due_date(session: Session) -> None:
    assert service.create_task(session, "old", date(2000, 1, 1)).due_date == date(2000, 1, 1)


# ---- service: get ----

def test_service_get_returns_task(session: Session) -> None:
    created = service.create_task(session, "Buy milk")
    assert service.get_task(session, created.id).title == "Buy milk"


def test_service_get_missing_raises(session: Session) -> None:
    with pytest.raises(NotFoundError) as exc:
        service.get_task(session, 999)
    assert exc.value.message == "task was not found"
    assert exc.value.field == "id"


# ---- service: update ----

def test_service_update_done_true(session: Session) -> None:
    task = service.create_task(session, "a")
    assert service.update_task(session, task.id, {"done": True}).done is True
    assert service.list_tasks(session).items[0].done is True


def test_service_update_title_keeps_done(session: Session) -> None:
    task = service.create_task(session, "Buy milk")
    service.update_task(session, task.id, {"done": True})
    updated = service.update_task(session, task.id, {"title": " Buy oat milk "})
    assert updated.title == "Buy oat milk"
    assert updated.done is True


def test_service_update_due_date_to_null_and_done_back(session: Session) -> None:
    task = service.create_task(session, "a", date(2030, 1, 1))
    service.update_task(session, task.id, {"done": True})
    updated = service.update_task(session, task.id, {"due_date": None, "done": False})
    assert updated.due_date is None
    assert updated.done is False


def test_service_update_past_due_date_allowed(session: Session) -> None:
    task = service.create_task(session, "a")
    assert service.update_task(session, task.id, {"due_date": date(2000, 1, 1)}).due_date == date(2000, 1, 1)


def test_service_update_empty_changes_change_nothing(session: Session) -> None:
    task = service.create_task(session, "a")
    assert service.update_task(session, task.id, {}).title == "a"


def test_service_update_missing_raises(session: Session) -> None:
    with pytest.raises(NotFoundError):
        service.update_task(session, 999, {"done": True})


def test_service_update_bad_title_leaves_data_unchanged(session: Session) -> None:
    task = service.create_task(session, "keep", date(2030, 1, 1))
    with pytest.raises(RuleError) as exc:
        service.update_task(session, task.id, {"done": True, "title": ""})
    assert exc.value.field == "title"
    stored = service.get_task(session, task.id)
    assert (stored.title, stored.done) == ("keep", False)


def test_service_update_title_none_refused(session: Session) -> None:
    task = service.create_task(session, "keep")
    with pytest.raises(RuleError) as exc:
        service.update_task(session, task.id, {"title": None})
    assert exc.value.field == "title"


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"done": "yes"}, "done"),
        ({"done": None}, "done"),
        ({"due_date": "2030-01-01"}, "due_date"),
        ({"id": 5}, "id"),
    ],
)
def test_service_update_bad_values(session: Session, changes, field: str) -> None:
    task = service.create_task(session, "a")
    with pytest.raises(RuleError) as exc:
        service.update_task(session, task.id, changes)
    assert exc.value.field == field


# ---- service: delete ----

def test_service_delete_removes_task(session: Session) -> None:
    first = service.create_task(session, "one")
    service.create_task(session, "two")
    service.delete_task(session, first.id)
    page = service.list_tasks(session)
    assert _titles(page.items) == ["two"]
    assert page.total == 1


def test_service_delete_twice_raises(session: Session) -> None:
    task = service.create_task(session, "one")
    service.delete_task(session, task.id)
    with pytest.raises(NotFoundError):
        service.delete_task(session, task.id)
    with pytest.raises(NotFoundError):
        service.get_task(session, task.id)


# ---- service: list ----

def test_service_list_empty(session: Session) -> None:
    page = service.list_tasks(session)
    assert (page.items, page.total, page.page, page.page_size) == ([], 0, 1, 20)


def test_service_list_defaults_and_second_page(session: Session) -> None:
    for i in range(25):
        service.create_task(session, f"t{i}")
    first = service.list_tasks(session)
    assert (len(first.items), first.total, first.page, first.page_size) == (20, 25, 1, 20)
    assert first.items[0].title == "t0"
    assert len(service.list_tasks(session, page=2, page_size=20).items) == 5


def test_service_list_page_past_end(session: Session) -> None:
    service.create_task(session, "a")
    page = service.list_tasks(session, page=5)
    assert page.items == []
    assert page.total == 1


def test_service_list_max_page_size_ok(session: Session) -> None:
    assert service.list_tasks(session, page_size=100).page_size == 100


@pytest.mark.parametrize(
    ("options", "field"),
    [
        ({"page": 0}, "page"),
        ({"page_size": 101}, "page_size"),
        ({"page_size": 0}, "page_size"),
        ({"sort": "colour"}, "sort"),
        ({"order": "up"}, "order"),
    ],
)
def test_service_list_bad_options(session: Session, options, field: str) -> None:
    with pytest.raises(RuleError) as exc:
        service.list_tasks(session, **options)
    assert exc.value.field == field


def test_service_list_search_and_blank_search(session: Session) -> None:
    service.create_task(session, "Buy milk")
    service.create_task(session, "Call Sam")
    assert _titles(service.list_tasks(session, q=" milk ").items) == ["Buy milk"]
    assert service.list_tasks(session, q="   ").total == 2


def test_service_list_done_filter(session: Session) -> None:
    done = service.create_task(session, "a")
    service.create_task(session, "b")
    service.create_task(session, "c")
    service.update_task(session, done.id, {"done": True})
    page = service.list_tasks(session, done=False)
    assert (len(page.items), page.total) == (2, 2)


def test_service_list_due_before_and_sort(session: Session) -> None:
    service.create_task(session, "feb", date(2030, 2, 10))
    service.create_task(session, "jan", date(2030, 1, 10))
    assert _titles(service.list_tasks(session, due_before=date(2030, 1, 31)).items) == ["jan"]
    assert _titles(service.list_tasks(session, sort="due_date", order="asc").items) == ["jan", "feb"]


def test_service_list_inverted_range_is_empty(session: Session) -> None:
    service.create_task(session, "a", date(2030, 1, 10))
    page = service.list_tasks(session, due_after=date(2030, 2, 1), due_before=date(2030, 1, 1))
    assert (page.items, page.total) == ([], 0)

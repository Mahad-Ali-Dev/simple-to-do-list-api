"""Task rules and application logic. Plain Python; no web imports."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Task
from app.errors import NotFoundError, RuleError
from app.repositories import task_repository as repo

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
SORT_FIELDS = ("created_at", "due_date", "title")
ORDERS = ("asc", "desc")
TITLE_MAX = 200
UPDATABLE_FIELDS = ("title", "due_date", "done")


@dataclass(frozen=True)
class TaskPage:
    items: list[Task]
    total: int
    page: int
    page_size: int


def _clean_title(title: Any) -> str:
    """Trim the title and check it is 1 to 200 characters."""
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= TITLE_MAX:
        raise RuleError("title", "title must be 1 to 200 characters long")
    return title.strip()


def _check_due_date(due_date: Any) -> date | None:
    """Accept a date or None; a datetime is not a date here."""
    if due_date is None:
        return None
    if not isinstance(due_date, date) or isinstance(due_date, datetime):
        raise RuleError("due_date", "due_date must be a date in the form YYYY-MM-DD")
    return due_date


def _check_done(done: Any) -> bool:
    if not isinstance(done, bool):
        raise RuleError("done", "done must be true or false")
    return done


def _validate_changes(changes: dict[str, Any]) -> dict[str, Any]:
    """Check every change and return cleaned values; nothing is applied here."""
    cleaned: dict[str, Any] = {}
    for key, value in changes.items():
        if key == "title":
            cleaned[key] = _clean_title(value)
        elif key == "due_date":
            cleaned[key] = _check_due_date(value)
        elif key == "done":
            cleaned[key] = _check_done(value)
        else:
            raise RuleError(str(key), f"{key} cannot be changed")
    return cleaned


def _check_list_options(page: int, page_size: int, sort: str, order: str) -> None:
    if page < 1:
        raise RuleError("page", "page must be 1 or more")
    if not 1 <= page_size <= MAX_PAGE_SIZE:
        raise RuleError("page_size", f"page_size must be 1 to {MAX_PAGE_SIZE}")
    if sort not in SORT_FIELDS:
        raise RuleError("sort", "sort must be one of created_at, due_date, title")
    if order not in ORDERS:
        raise RuleError("order", "order must be asc or desc")


def create_task(session: Session, title: str, due_date: date | None = None) -> Task:
    """Create a task after checking the title and due date."""
    clean_title = _clean_title(title)
    clean_due = _check_due_date(due_date)
    return repo.create_task(session, clean_title, clean_due)


def get_task(session: Session, task_id: int) -> Task:
    """Return a task or raise NotFoundError."""
    task = repo.get_task(session, task_id)
    if task is None:
        raise NotFoundError()
    return task


def update_task(session: Session, task_id: int, changes: dict[str, Any]) -> Task:
    """Apply a partial update: only keys present in changes are touched."""
    task = get_task(session, task_id)
    cleaned = _validate_changes(changes)
    return repo.update_task(session, task, cleaned)


def delete_task(session: Session, task_id: int) -> None:
    """Delete a task or raise NotFoundError."""
    if not repo.delete_task(session, task_id):
        raise NotFoundError()


def list_tasks(
    session: Session,
    *,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
    q: str | None = None,
    done: bool | None = None,
    due_after: date | None = None,
    due_before: date | None = None,
    sort: str = "created_at",
    order: str = "asc",
) -> TaskPage:
    """Return one page of tasks with the total number matching the filters."""
    _check_list_options(page, page_size, sort, order)
    text = (q or "").strip() or None
    total = repo.count_tasks(
        session, q=text, done=done, due_after=due_after, due_before=due_before
    )
    items = repo.list_tasks(
        session,
        page=page,
        page_size=page_size,
        q=text,
        done=done,
        due_after=due_after,
        due_before=due_before,
        sort=sort,
        order=order,
    )
    return TaskPage(items=items, total=total, page=page, page_size=page_size)

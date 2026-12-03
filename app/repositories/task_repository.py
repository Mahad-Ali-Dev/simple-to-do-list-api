"""The only code that builds task queries. All values are bound parameters."""

from datetime import date
from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from app.db.models import Task

SORT_COLUMNS = {
    "created_at": Task.created_at,
    "due_date": Task.due_date,
    "title": Task.title,
}
ORDERS = ("asc", "desc")
LIKE_ESCAPE = "\\"


def _escape_like(text: str) -> str:
    """Escape the backslash first, then % and _, so they match themselves."""
    return (
        text.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
        .replace("%", LIKE_ESCAPE + "%")
        .replace("_", LIKE_ESCAPE + "_")
    )


def _apply_filters(
    stmt: Select[Any],
    q: str | None,
    done: bool | None,
    due_after: date | None,
    due_before: date | None,
) -> Select[Any]:
    """Add the shared list and count filters to a statement."""
    if q:
        stmt = stmt.where(Task.title.ilike(f"%{_escape_like(q)}%", escape=LIKE_ESCAPE))
    if done is not None:
        stmt = stmt.where(Task.done == done)
    if due_after is not None or due_before is not None:
        stmt = stmt.where(Task.due_date.is_not(None))
    if due_after is not None:
        stmt = stmt.where(Task.due_date >= due_after)
    if due_before is not None:
        stmt = stmt.where(Task.due_date <= due_before)
    return stmt


def _order_by_clauses(sort: str, order: str) -> list[Any]:
    """Build the sort keys: chosen column, then id in the same direction."""
    if sort not in SORT_COLUMNS:
        raise ValueError("unknown sort field")
    if order not in ORDERS:
        raise ValueError("unknown sort order")
    column = SORT_COLUMNS[sort]
    direction = (lambda c: c.asc()) if order == "asc" else (lambda c: c.desc())
    clauses: list[Any] = []
    if sort == "due_date":
        clauses.append(column.is_(None))  # tasks without a due date come last
    clauses.append(direction(column))
    clauses.append(direction(Task.id))
    return clauses


def create_task(session: Session, title: str, due_date: date | None) -> Task:
    """Insert a task and return it with id, done and created_at set."""
    task = Task(title=title, due_date=due_date)
    session.add(task)
    session.flush()
    session.refresh(task)
    return task


def get_task(session: Session, task_id: int) -> Task | None:
    """Return the task with this id, or None."""
    return session.execute(select(Task).where(Task.id == task_id)).scalar_one_or_none()


def update_task(session: Session, task: Task, changes: dict[str, Any]) -> Task:
    """Set each changed field on the task and flush."""
    for key, value in changes.items():
        setattr(task, key, value)
    session.flush()
    return task


def delete_task(session: Session, task_id: int) -> bool:
    """Delete by id; True if a row was removed."""
    result = session.execute(delete(Task).where(Task.id == task_id))
    return result.rowcount > 0


def list_tasks(
    session: Session,
    *,
    page: int,
    page_size: int,
    q: str | None,
    done: bool | None,
    due_after: date | None,
    due_before: date | None,
    sort: str,
    order: str,
) -> list[Task]:
    """Return one page of tasks. Unknown sort or order raises ValueError."""
    clauses = _order_by_clauses(sort, order)
    stmt = _apply_filters(select(Task), q, done, due_after, due_before)
    stmt = stmt.order_by(*clauses).offset((page - 1) * page_size).limit(page_size)
    return list(session.execute(stmt).scalars())


def count_tasks(
    session: Session,
    *,
    q: str | None,
    done: bool | None,
    due_after: date | None,
    due_before: date | None,
) -> int:
    """Count tasks matching the same filters as list_tasks."""
    stmt = _apply_filters(select(func.count()).select_from(Task), q, done, due_after, due_before)
    return session.execute(stmt).scalar_one()

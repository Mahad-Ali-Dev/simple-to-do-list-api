"""The /tasks routes. They check input, call the service and shape the answer."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    MAX_ID,
    MAX_PAGE,
    MIN_ID,
    IsoDate,
    TaskCreate,
    TaskListOut,
    TaskOut,
    TaskUpdate,
    split_sort,
)
from app.db.session import get_session
from app.services import task_service as service

router = APIRouter(prefix="/tasks", tags=["tasks"])

SessionDep = Annotated[Session, Depends(get_session)]
TaskId = Annotated[int, Path(alias="id", ge=MIN_ID, le=MAX_ID)]


@router.post("", status_code=201, response_model=TaskOut)
def create_task(body: TaskCreate, session: SessionDep) -> TaskOut:
    task = service.create_task(session, body.title, body.due_date)
    return TaskOut.model_validate(task)


@router.get("", response_model=TaskListOut)
def list_tasks(
    session: SessionDep,
    page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    page_size: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = service.DEFAULT_PAGE_SIZE,
    q: Annotated[str | None, Query(max_length=200)] = None,
    done: bool | None = None,
    due_before: Annotated[IsoDate, Query()] = None,
    due_after: Annotated[IsoDate, Query()] = None,
    sort: str = "created_at",
) -> TaskListOut:
    field, order = split_sort(sort)
    result = service.list_tasks(
        session,
        page=page,
        page_size=page_size,
        q=q,
        done=done,
        due_after=due_after,
        due_before=due_before,
        sort=field,
        order=order,
    )
    return TaskListOut(
        items=[TaskOut.model_validate(task) for task in result.items],
        page=result.page,
        page_size=result.page_size,
        total=result.total,
    )


@router.get("/{id}", response_model=TaskOut)
def read_task(task_id: TaskId, session: SessionDep) -> TaskOut:
    return TaskOut.model_validate(service.get_task(session, task_id))


@router.patch("/{id}", response_model=TaskOut)
def update_task(task_id: TaskId, body: TaskUpdate, session: SessionDep) -> TaskOut:
    task = service.update_task(session, task_id, body.model_dump(exclude_unset=True))
    return TaskOut.model_validate(task)


@router.delete("/{id}", status_code=204)
def delete_task(task_id: TaskId, session: SessionDep) -> None:
    service.delete_task(session, task_id)

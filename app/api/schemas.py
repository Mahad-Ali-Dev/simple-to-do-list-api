"""Pydantic 2 models and small parsers for the task routes."""

import re
from datetime import date, datetime, timezone
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from app.errors import RuleError
from app.services.task_service import SORT_FIELDS

TITLE_MIN = 1
TITLE_MAX = 200
MIN_ID = -(2**63)
MAX_ID = 2**63 - 1
MAX_PAGE = 2**31 - 1
DATE_FORM = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def parse_strict_date(value: Any) -> date | None:
    """Accept None, a plain date, or a string that is exactly YYYY-MM-DD and a real date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        raise ValueError("value must be a date")
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not DATE_FORM.fullmatch(value):
        raise ValueError("value must be written as YYYY-MM-DD")
    return date.fromisoformat(value)  # raises ValueError for dates that do not exist


def split_sort(value: str) -> tuple[str, str]:
    """Turn 'due_date' or '-due_date' into (field, 'asc' or 'desc'); refuse other fields."""
    descending = value.startswith("-")
    field = value[1:] if descending else value
    if field not in SORT_FIELDS:
        raise RuleError("sort", f"sort must be one of {', '.join(SORT_FIELDS)}")
    return field, "desc" if descending else "asc"


IsoDate = Annotated[date | None, BeforeValidator(parse_strict_date)]
TitleText = Annotated[str, Field(min_length=TITLE_MIN, max_length=TITLE_MAX)]


class TaskCreate(BaseModel):
    """Body of POST /tasks."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: TitleText
    due_date: IsoDate = None


class TaskUpdate(BaseModel):
    """Body of PATCH /tasks/{id}; only the fields that are sent are changed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: TitleText | None = None
    due_date: IsoDate = None
    done: StrictBool | None = None

    @field_validator("title", "done")
    @classmethod
    def refuse_null(cls, value: Any) -> Any:
        """title and done may be left out, but never set to null."""
        if value is None:
            raise ValueError("value must not be null")
        return value

    @model_validator(mode="after")
    def require_a_change(self) -> "TaskUpdate":
        """An empty body changes nothing, so it is refused."""
        if not self.model_fields_set:
            raise ValueError("at least one field must be given")
        return self


class TaskOut(BaseModel):
    """One task as the API returns it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    due_date: date | None
    done: bool
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def ensure_utc(cls, value: datetime) -> datetime:
        """Stored times are UTC; some databases hand them back without a zone."""
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class TaskListOut(BaseModel):
    """One page of tasks."""

    items: list[TaskOut]
    page: int
    page_size: int
    total: int

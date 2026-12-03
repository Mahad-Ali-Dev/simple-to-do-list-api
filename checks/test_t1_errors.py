import subprocess
import sys
from pathlib import Path

import pytest

from app.errors import NotFoundError, RuleError

ROOT = Path(__file__).resolve().parents[1]


def test_rule_error_carries_field_and_message():
    err = RuleError("title", "title must be 1 to 200 characters long")
    assert err.field == "title"
    assert err.message == "title must be 1 to 200 characters long"


def test_rule_error_is_an_exception_and_str_is_the_message():
    err = RuleError("due_date", "due_date must be a valid date")
    assert isinstance(err, Exception)
    assert str(err) == "due_date must be a valid date"


def test_rule_error_can_be_raised_and_caught_with_its_field():
    with pytest.raises(RuleError) as info:
        raise RuleError("title", "bad title")
    assert info.value.field == "title"


def test_not_found_error_defaults():
    err = NotFoundError()
    assert err.message == "task was not found"
    assert err.field == "id"
    assert str(err) == "task was not found"
    assert isinstance(err, Exception)


def test_not_found_error_custom_message_and_field():
    err = NotFoundError("no such thing", "other")
    assert err.message == "no such thing"
    assert err.field == "other"
    assert str(err) == "no such thing"


def test_not_found_error_custom_message_keeps_default_field():
    err = NotFoundError("gone")
    assert err.message == "gone"
    assert err.field == "id"


def test_errors_module_does_not_import_the_web_layer():
    code = (
        "import sys; import app.errors; "
        "bad = [m for m in ('fastapi', 'starlette') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, timeout=60
    )
    assert result.returncode == 0, result.stderr.decode()

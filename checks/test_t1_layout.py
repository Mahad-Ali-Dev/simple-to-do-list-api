import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

WRITES = [
    "requirements.txt",
    "app/__init__.py",
    "app/config.py",
    "app/errors.py",
    "app/db/__init__.py",
    "app/db/models.py",
    "app/db/session.py",
    "app/db/migrations.py",
]

ALLOWED = {
    "fastapi", "starlette", "pydantic", "pydantic-settings", "sqlalchemy",
    "httpx", "python-multipart", "email-validator", "pytest",
}
REQUIRED = {"fastapi", "pydantic", "pydantic-settings", "sqlalchemy", "httpx"}


def _requirement_names():
    names = set()
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[<>=!~;\[ ]", line, maxsplit=1)[0]
        names.add(name.lower().replace("_", "-"))
    return names


def test_all_listed_files_exist():
    missing = [p for p in WRITES if not (ROOT / p).is_file()]
    assert missing == []


def test_requirements_lists_the_needed_packages():
    assert REQUIRED <= _requirement_names()


def test_requirements_lists_only_allowed_packages():
    assert _requirement_names() <= ALLOWED


def test_packages_are_importable():
    import app
    import app.db
    assert app is not None and app.db is not None


def test_no_credentials_embedded_in_urls_in_source():
    pattern = re.compile(r"://[^/\s:@'\"]+:[^/\s@'\"]+@")
    offenders = [
        p for p in WRITES
        if p.endswith(".py") and pattern.search((ROOT / p).read_text())
    ]
    assert offenders == []

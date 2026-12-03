# Simple To-Do List API

Built by Forge. Status of the build: passed.

## How to run it

You need Python 3.12. Run `pip install -r requirements.txt pytest`. Then `python -m pytest --import-mode=importlib` runs the developer's tests in `tests/` and the tester's independent tests in `checks/`, and `uvicorn app.main:app --reload` starts the app. Open http://127.0.0.1:8000/docs to try it.

## What is in here

- `docs/requirements.md` and `docs/plan.md`: what was asked for and how it was built.
- `docs/test-and-security-report.md`: what the tests and the security checks found.
- `checks/`: tests written by a tester who never saw the code.
- Everything else: the code and the developer's own tests.

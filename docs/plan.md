# Plan

Version 1, approved.

## How it is put together

One small FastAPI app in the package app/, split into four layers: routes, application logic, data access, and the database. Tasks live in one table reached only through SQLAlchemy. A single error handler turns every failure, including FastAPI's own 422 answers, into the same shape of code, message and field. (Layered monolith (one deployable app, no separate services))

### Parts

- **Settings** (app/config.py with pydantic-settings): Reads DATABASE_URL and other settings from the environment, falling back to in-memory SQLite, and holds no secrets in code.
- **App entry point** (app/main.py with FastAPI): Creates the FastAPI object named app, attaches the routers and the error handlers, and runs the database migrations at startup.
- **Task routes** (app/api/tasks.py with FastAPI routers and Pydantic 2 models in app/api/schemas.py): Defines the /tasks routes, checks input at the edge (types, lengths, page limits, sort names, dates) and maps results to JSON.
- **Health route** (app/api/health.py): Answers GET /health with a fixed 'ok' reply without touching the database.
- **Error handling** (app/api/errors.py with FastAPI exception handlers): Turns validation errors, domain errors, unknown routes, wrong methods and unexpected crashes into one JSON shape, logs the real cause on the server only, and never shows inner details.
- **Task service** (app/services/task_service.py, plain Python): Holds the application logic and business rules: trims and checks the title, applies partial updates, raises NotFoundError or RuleError, and never imports FastAPI.
- **Task repository** (app/repositories/task_repository.py with SQLAlchemy 2): Is the only code that builds queries: create, get, list with filters, search, sort and paging, update and delete. All queries use bound parameters.
- **Database and migrations** (app/db/session.py, app/db/migrations.py, app/db/models.py with SQLAlchemy 2): Builds the engine and per-request session (commit on success, rollback on any error) and applies numbered schema steps once each.
- **Domain errors** (app/errors.py, plain Python): Defines the errors the inner layers may raise (not found, rule broken with a field name), so inner layers do not depend on the web layer.
- **Tests** (pytest with fastapi.testclient.TestClient): Check each story through the real app with an in-memory database that is reset for each test.

### Records

- **Task**: id: whole number, starts at 1, assigned by the database, never reused by the app, title: text, 1 to 200 characters after trimming spaces, required, due_date: calendar date or null, optional, done: true or false, starts false, created_at: date and time in UTC, set by the server when the task is created. Stands alone, with no links to other records. Indexes on created_at, due_date and done keep list calls fast.
- **SchemaMigration**: version: whole number of the schema step that was applied, applied_at: UTC time the step ran. Internal bookkeeping so each schema step runs only once. It is never shown through the API.

### Main API routes

- POST /tasks: add a task from title and optional due_date (YYYY-MM-DD); answers 201 with the task (id, title, due_date, done false, created_at)
- GET /tasks: list tasks; query page (default 1, at least 1), page_size (default 20, 1 to 100), q (text in title, case-insensitive), done (true or false), due_after and due_before (YYYY-MM-DD, both inclusive; tasks with no due date are left out when either is used), sort (created_at, due_date or title; a leading '-' means descending, for example -due_date; default created_at, with id as tie-break); answers 200 with items, page, page_size, total
- GET /tasks/{id}: read one task; 404 not_found if unknown
- PATCH /tasks/{id}: change any of title, due_date (may be set to null) or done; fields not sent stay as they are; an empty body, null title, null done or unknown field is refused; 404 if unknown
- DELETE /tasks/{id}: delete a task; answers 204; 404 not_found if unknown, including a second delete
- GET /health: answers 200 with {'status':'ok'} and does no database lookup
- Every error: {'code':'validation_error|not_found|method_not_allowed|internal_error','message':'plain English','field':'name or null'} with status 422, 404, 405 or 500

### Decisions

- **One app or several services?** One layered FastAPI app. Routes call the service, the service calls the repository, and the repository calls the database. Inner layers never import outer ones.. Why: The requirements are one table and five routes, so several services would only add cost. The layers still let each part be built and tested alone. We give up independent scaling, which this API does not need.
- **How does the database change over time without Alembic?** A small app/db/migrations.py holds numbered steps. At startup it creates the SchemaMigration table, then runs each step not yet recorded. Step 1 creates the tasks table and its indexes. Later changes must be new steps, never edits to old ones.. Why: Alembic is not among the allowed packages, but the database must change only through migrations. This keeps that rule using only SQLAlchemy. It is less powerful than Alembic, with no automatic diffing or downgrade.
- **How does the default in-memory SQLite work with tests?** For sqlite in-memory URLs, the engine uses StaticPool and check_same_thread=False so every request shares one connection. Tests rebuild the database for each test through a fixture that disposes the engine and runs the migrations again.. Why: By default each SQLite connection to ':memory:' gets its own empty database, and FastAPI runs sync routes in different threads, so tables would seem to vanish. A shared connection fixes this. Real databases set in DATABASE_URL use normal pooling.
- **How are errors made uniform?** Handlers for RequestValidationError, Starlette HTTPException (unknown route, wrong method), our own domain errors and a catch-all Exception all return {code, message, field}. The field comes from the last part of the error location (for example title, due_date, page_size, sort, id). Messages are written by us per field, for example 'title must be 1 to 200 characters long', and never repeat the caller's input or Pydantic internals. The catch-all logs the real error on the server and sends a generic message.. Why: One place guarantees F7, Q4 and Q5, and the 422 default is fully replaced. The cost is a small table of messages to keep up to date.
- **Do callers need to sign in?** No. The requirements say there are no accounts, so the API has no sign-in and every route is open to any caller who can reach it. The app is meant to run on a private network or behind a gateway that limits access.. Why: Adding keys or accounts is out of scope. This is a known gap for ASVS level 2 and is listed under risks so the owner chooses deliberately. Adding an API key later would be one dependency on the router.
- **How are the two open questions treated until answered?** A due date in the past is allowed, because the API cannot know the caller's time zone and old tasks are still real. A done task may go back to not done, because PATCH sets done to true or false freely. Both are single rules in the service and can be changed in one place.. Why: This is the least restrictive choice and does not block the build. If the owner says otherwise, one check in task_service.py changes and its test is updated.

### Risks

- Anyone who can reach the API can read, change or delete every task, because there is no sign-in. Guard: deploy only on a private network or behind a gateway, and add one API key dependency if the owner wants it.
- SQL injection through search or sort. Guard: all queries use SQLAlchemy with bound parameters, sort is chosen from a fixed list of three columns, and the q text has its % and _ characters escaped so it is matched literally.
- Inner details leaking in errors. Guard: the catch-all handler returns a fixed message, details go only to the server log, FastAPI debug mode is off, and the tests check that error bodies hold only code, message and field.
- Dates read too loosely (Pydantic and Python accept some other date forms). Guard: due_date, due_after and due_before must match YYYY-MM-DD exactly before they are parsed, and impossible dates such as 2030-02-30 are refused with the field name.
- Half-saved data after a refused request. Guard: input is validated before the service runs, and each request uses one session that commits only on success and rolls back on any error.
- In-memory SQLite loses all data when the process stops, and each process has its own copy. Guard: the default is only for tests and local trials; any real deployment must set DATABASE_URL, and the settings log a warning at startup when the fallback is used.
- Slow list calls as data grows. Guard: paging is capped at 100, indexes cover the sort and filter columns, and the total uses one count query with the same filters. Title search scans rows, which is fine at around 1000 tasks and within 300 ms.
- Health check hiding a broken database. Guard: this is accepted on purpose, since Q2 forbids a lookup that can fail. A separate readiness route can be added later if needed.
- Oversized or odd input, such as huge ids or unknown body fields. Guard: ids are limited to the 64-bit range, bodies reject unknown fields, and the title length is capped at 200.

## The work

### Foundations

The app package exists with settings, domain errors, a database session and numbered migrations that create the tasks table.

- **T1 Set up package, settings, domain errors and database** (size L, led by developer): Create the app/ package with app/__init__.py and a requirements.txt. Add app/config.py (pydantic-settings reads DATABASE_URL, falls back to in-memory SQLite and logs a warning when the fallback is used). Add app/errors.py with NotFoundError and RuleError (which carries a field name). Add app/db/models.py (Task and SchemaMigration), app/db/session.py (engine, StaticPool and check_same_thread=False for in-memory SQLite, one session per request that commits on success and rolls back on any error) and app/db/migrations.py (numbered steps run once each; step 1 creates the tasks table with indexes on created_at, due_date and done). No secrets in code.

### Must-have features

A working API: add, list, read, change and delete tasks, search, filter and sort, one error shape, and a health check.

- **T2 Build task repository and task service** (size L, led by developer): app/repositories/task_repository.py is the only code that builds queries: create, get, update, delete, and list with page, page size, text search (case-insensitive, with % and _ escaped), done filter, due_after and due_before (inclusive, tasks with no due date left out when either is used), sort by created_at, due_date or title in either direction (id as tie-break), and one count query with the same filters. All queries use bound parameters. app/services/task_service.py trims and checks the title (1 to 200 characters), applies partial updates (due_date may be set to null, done may go back to false, past due dates allowed), and raises NotFoundError or RuleError. It never imports FastAPI. Waits for T1. Delivers F1, F2, F3, F4, F5, F6.
- **T3 Build error handling, health route and app entry point** (size M, led by developer): app/api/errors.py has handlers that turn validation errors, domain errors, unknown routes, wrong methods and unexpected crashes into one JSON shape: code, message, field (statuses 422, 404, 405, 500). The field comes from the last part of the error location. Messages are written by us per field, for example 'title must be 1 to 200 characters long', and never repeat caller input or show stack traces, paths or SQL. The catch-all logs the real cause on the server only. app/api/health.py answers GET /health with {'status':'ok'} and no database lookup. app/main.py creates the FastAPI object named app with debug off, attaches the health router and the error handlers, and runs the migrations at startup, so 'from app.main import app' works. Waits for T1. Delivers F7, F8.
- **T4 Build task routes and input models** (size L, led by developer): app/api/schemas.py has the Pydantic 2 models. They reject unknown body fields, and due_date, due_after and due_before must match YYYY-MM-DD exactly and be real dates. Ids are limited to the 64-bit range. app/api/tasks.py has POST /tasks (201), GET /tasks (page default 1, page_size default 20 and at most 100, q, done, due_before, due_after, sort with an allowed list and a leading '-' for descending; answers items, page, page_size, total), GET /tasks/{id}, PATCH /tasks/{id} (an empty body, null title, null done or unknown field is refused) and DELETE /tasks/{id} (204, 404 on a second delete). Update app/main.py to attach the tasks router. Waits for T2, T3. Delivers F1, F2, F3, F4, F5, F6, F7.

### Checks

Every story is proven through the real app and the app is checked for security problems.

- **T5 Write the whole-app test suite** (size L, led by tester): tests/conftest.py gives a TestClient on the real app with an in-memory database rebuilt for each test. Tests cover every story S1 to S7 and their 'done when' lines: create, validation errors, paging (25 tasks, page size 101), mark done, partial update, not_found on change, read and double delete, search, filters, sorting, bad sort name, health with no tasks. Also check that every error body holds only code, message and field with no inner details, and that a refused change leaves the stored data unchanged. Run with 'python -m pytest'. Waits for T4.
- **T6 Security check of the finished app** (size M, led by security_reviewer): Review the app for SQL injection through q and sort, secrets in code or messages, inner details in error answers, loose date parsing, oversized input, and the in-memory fallback warning. Write a short report of findings and fixes needed, and note the open gap that there is no sign-in, so the owner can choose deliberately. Waits for T5.

## Before building, set up

- None

## Rough estimate

- Tasks: 6
- Cost: about $4.28 to $10.70, priced with claude-sonnet-5-5
- Time one task at a time: about 108 minutes
- Time with independent tasks side by side: about 98 minutes

This is a rough guide worked out from task sizes, not a quote.

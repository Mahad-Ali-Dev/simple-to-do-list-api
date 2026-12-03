# Simple To-Do List API: requirements

Version 1, approved.

A small web API for one shared to-do list. Callers can add a task with a title and an optional due date, list tasks, mark a task done, and delete a task. There are no accounts and no sign-in.

## Goals

- Let a caller manage one to-do list through a clear HTTP API
- Refuse bad input with a clear message that names what was wrong
- Keep the first version small and easy to test

## In this version

- Create, read, change and delete tasks
- A task list in pages, with text search, filters and sorting
- One error shape for every error
- A health check
- Settings read from the environment

## Left out on purpose

- Accounts, sign-in and separate lists for different people
- Several lists, tags, priorities, reminders or repeating tasks
- A web page or app screen
- Sharing tasks or sending notifications

## Who uses it

- **Caller**: Add a task; List and search tasks; Read one task; Change a task, including marking it done; Delete a task; Check that the app is running

## What it must do

- **F1** (Must have): The API creates a task from a title of 1 to 200 characters and an optional due date in the form YYYY-MM-DD, and returns the new task with its id and done set to false.
- **F2** (Must have): The API lists tasks in pages, with a default page size of 20 and a largest page size of 100, and the answer includes the page, the page size and the total number of tasks.
- **F3** (Should have): The task list can be searched by text in the title, filtered by done status and by due date range, and sorted by created time, due date or title in either direction.
- **F4** (Should have): The API returns one task when given its id.
- **F5** (Must have): The API changes the title, due date or done status of an existing task, so a task can be marked done.
- **F6** (Must have): The API deletes a task by its id, and the task no longer appears in the list.
- **F7** (Must have): Every error, such as wrong input or an unknown task id, is returned in one shape with a short code, a plain message and the field name when there is one, and never shows inner system details.
- **F8** (Should have): A health check answers at once and says the app is running.

## How well it must do it

- **Q1** (performance): Each request, including a list of 100 tasks out of 1000 stored, answers in under 300 milliseconds.
- **Q2** (performance): The health check answers in under 100 milliseconds and does not need a database lookup that can fail.
- **Q3** (security): All settings and secrets are read from the environment, and no secret is written in the code or in error messages.
- **Q4** (security): Error answers never contain stack traces, file paths, SQL text or other inner details.
- **Q5** (usability): Every error message is plain English and names the field that was wrong, for example 'title must be 1 to 200 characters long'.
- **Q6** (reliability): A task that was created is still there on the next list call, and a deleted task is gone, with no half-saved data after a refused request.

## User stories

### S1 (Must have)

As a caller, I want to add a task with a title and an optional due date, so that I can keep track of what I need to do. Covers F1, F7.

Done when:

- Given an empty list, when I add a task with title 'Buy milk' and due date '2030-01-31', then the answer shows a new id, the same title and due date, and done false.
- When I add a task with title 'Call Sam' and no due date, then the task is created with a due date of null.
- When I add a task with an empty title, then the request is refused with code 'validation_error', field 'title' and a plain message.
- When I add a task with a title of 201 characters, then the request is refused and the message names 'title'.
- When I add a task with due date '31/01/2030', then the request is refused and the message names 'due_date'.

### S2 (Must have)

As a caller, I want to see my tasks in pages, so that I can read the list without getting too much at once. Covers F2, F7.

Done when:

- Given 25 tasks, when I list with no options, then I get 20 tasks, page 1, page size 20 and total 25.
- Given 25 tasks, when I ask for page 2 with page size 20, then I get 5 tasks.
- When I ask for page size 101, then the request is refused and the message names 'page_size'.
- Given no tasks, when I list, then I get an empty list and total 0.

### S3 (Must have)

As a caller, I want to mark a task done, so that I can see what is finished. Covers F5, F7.

Done when:

- Given a task with id 1 that is not done, when I change it with done true, then the answer shows done true.
- Given the same task, when I list tasks, then task 1 shows done true.
- When I change the title of task 1 to 'Buy oat milk', then the title is updated and done stays as it was.
- When I change task 999 that does not exist, then I get a 'not_found' error in the standard shape.
- When I change task 1 with title '', then the change is refused, the field is 'title', and the stored title is unchanged.

### S4 (Must have)

As a caller, I want to delete a task, so that my list only has tasks I still care about. Covers F6, F7.

Done when:

- Given tasks 1 and 2, when I delete task 1, then the list shows only task 2 and total 1.
- When I delete task 1 a second time, then I get a 'not_found' error in the standard shape.
- When I read task 1 after it was deleted, then I get a 'not_found' error.

### S5 (Should have)

As a caller, I want to search, filter and sort the list, so that I can find a task quickly. Covers F3, F7.

Done when:

- Given tasks 'Buy milk' and 'Call Sam', when I search for 'milk', then only 'Buy milk' is returned.
- Given one done task and two open tasks, when I filter with done=false, then 2 tasks are returned.
- Given tasks due '2030-01-10' and '2030-02-10', when I filter with due_before '2030-01-31', then only the January task is returned.
- Given tasks due '2030-02-10' and '2030-01-10', when I sort by due_date ascending, then the January task comes first.
- When I sort by a field that is not allowed, such as 'colour', then the request is refused and the message names 'sort'.

### S6 (Should have)

As a caller, I want to read one task by its id, so that I can check its details. Covers F4, F7.

Done when:

- Given task 1 titled 'Buy milk', when I read task 1, then I get its title, due date, done status and created time.
- When I read task 999, then I get a 'not_found' error in the standard shape.

### S7 (Should have)

As a caller, I want to check that the app is running, so that I know it is ready to use. Covers F8.

Done when:

- When I call the health check, then I get a success answer that says the app is running.
- When I call the health check with no tasks stored, then it still succeeds.

## What must be stored

- Task: id, title (1 to 200 characters), due date (optional, a calendar date), done (true or false, starts false), created time

## What the API must offer

- POST /tasks: add a task
- GET /tasks: list tasks with page, page_size, q (search text), done, due_before, due_after and sort
- GET /tasks/{id}: read one task
- PATCH /tasks/{id}: change title, due date or done
- DELETE /tasks/{id}: delete a task
- GET /health: say the app is running
- Every error uses the shape: code, message, field (field is null when no single field applies)

## Outside services

- None

## Technical limits

- Python 3.12 with FastAPI, Pydantic 2 and SQLAlchemy 2, in the package app/ with app/__init__.py
- The FastAPI object is named app and lives in app/main.py, so 'from app.main import app' works
- Tests use fastapi.testclient.TestClient and run with 'python -m pytest'
- All stored data goes through SQLAlchemy
- The database address comes from the DATABASE_URL environment variable and falls back to SQLite in memory, which the tests use
- Settings are read from the environment with pydantic-settings
- FastAPI's own 422 validation answers must be replaced so they use the standard error shape
- Only FastAPI, Starlette, Pydantic, pydantic-settings, SQLAlchemy, httpx, python-multipart, email-validator and the standard library may be used, with no network access
- Keep the build to at most 6 tasks

## Open questions

- May a task have a due date in the past, or must the date be today or later?
- Should a done task be allowed to go back to not done, or is done final?

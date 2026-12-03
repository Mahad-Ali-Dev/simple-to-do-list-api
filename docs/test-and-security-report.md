# Simple To-Do List API: test and security report

Status of the build: passed.

Every line here comes from a check that code ran in a locked box with no network. No AI wrote or changed any result.

## Test report

**Passed.** 557 tests pass. 5 of 5 must-have requirements are proved by passing tests (8 of 8 requirements in all).

The tests come from two sides: the developer's own, and tests written by a tester who never saw the code. A separate reviewer checked the tester's tests before any code was written.

| Task | Result | Runs | What the tool said |
| --- | --- | --- | --- |
| T1 Set up package, settings, domain errors and database | passed | 1 | 71 passed |
| T2 Build task repository and task service | passed | 2 | 299 passed |
| T3 Build error handling, health route and app entry point | passed | 1 | 118 passed |
| T4 Build task routes and input models | passed | 1 | 455 passed |
| T5 Write the whole-app test suite | passed | 1 | 557 passed |

## Security report

**Passed.**

### No passwords or keys in the code (gitleaks)

Looks for passwords, keys and tokens left in the code. Tool: gitleaks. Passed.

| Task | Result | Runs | What the tool said |
| --- | --- | --- | --- |
| T1 Set up package, settings, domain errors and database | passed | 1 | no secrets found |
| T2 Build task repository and task service | passed | 2 | no secrets found |
| T3 Build error handling, health route and app entry point | passed | 1 | no secrets found |
| T4 Build task routes and input models | passed | 1 | no secrets found |
| T5 Write the whole-app test suite | passed | 1 | no secrets found |
| T6 Security check of the finished app | passed | 2 | no secrets found |

### Security scan of the code (bandit)

Looks for unsafe ways of writing code, such as running text as a command. Tool: bandit. Passed.

| Task | Result | Runs | What the tool said |
| --- | --- | --- | --- |
| T1 Set up package, settings, domain errors and database | passed | 1 | nothing found of medium or high weight |
| T2 Build task repository and task service | passed | 2 | nothing found of medium or high weight |
| T3 Build error handling, health route and app entry point | passed | 1 | nothing found of medium or high weight |
| T4 Build task routes and input models | passed | 1 | nothing found of medium or high weight |
| T5 Write the whole-app test suite | passed | 1 | nothing found of medium or high weight |

### Known weaknesses in the packages the app uses

0 package(s) were checked against the public list at osv.dev. None has a known weakness.

These lines of requirements.txt name no exact version, so they could not be checked: `fastapi>=0.110`, `starlette>=0.36`, `pydantic>=2.5`, `pydantic-settings>=2.1`, `SQLAlchemy>=2.0`, `httpx>=0.25`, `python-multipart>=0.0.9`, `email-validator>=2.1`, `pytest>=8.0`.

### What was not checked

- Attacks on the running app from outside (a penetration test).
- Who may see and change what, beyond what the tests of this build check.
- The host the app will run on, and how it is set up there.

A scan by tools is not a review by a security expert. Have one before real users' data goes in.

## Code quality

Looks for mistakes a program can spot by reading the code, such as a name that is never set. Tool: ruff. Passed.

| Task | Result | Runs | What the tool said |
| --- | --- | --- | --- |
| T1 Set up package, settings, domain errors and database | passed | 1 | no mistakes found |
| T2 Build task repository and task service | passed | 2 | no mistakes found |
| T3 Build error handling, health route and app entry point | passed | 1 | no mistakes found |
| T4 Build task routes and input models | passed | 1 | no mistakes found |
| T5 Write the whole-app test suite | passed | 1 | no mistakes found |

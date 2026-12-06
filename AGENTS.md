# AGENTS.md — Repository Agent Instructions (Source of Truth)

This file defines the canonical coding directives for this repository.

Keep this file within 300 lines, including blank lines. Remove repeated guidance before shortening the project index.

If other instruction files exist and conflict with this file, follow this file and treat the others as stale.

## Table of contents

- [Project basics](#project-basics)
- [How to run code](#how-to-run-code)
- [Coding directives (Python)](#coding-directives-python)
- [Django architecture conventions](#django-architecture-conventions)
- [Front-end change guidance](#front-end-change-guidance)
- [Tests](#tests)
- [Change workflow expectations](#change-workflow-expectations)
- [Privacy and publication](#privacy-and-publication)
- [If instructions are missing or ambiguous](#if-instructions-are-missing-or-ambiguous)
- [Agent project index](#agent-project-index)

## Project basics

- Primary language: Python
- Target runtime: Python 3.12.16 and Django 5.2 LTS, as specified by `pyproject.toml`.
- Dependency and execution tool for Docker, local, and server work: `uv`
- The repository root is the directory containing this file, `.git/`, and `manage.py`.
- Keep Docker's uv-managed Python patch in sync with `pyproject.toml`.

## How to run code

- Assume the user is in the repository root.
- Do not activate a virtual environment or source shell settings files.
- Run a script via: `uv run ./path_to_script.py --help`
- Run tests via: `uv run ./run_tests.py`
- Run a selected test via: `uv run ./run_tests.py disa_app.tests.test_module`
- Run Django management commands via: `uv run ./manage.py THE-COMMAND`
- Settings come from the outer `../.env`. Docker mounts `../docker/` and creates its missing `.env` from `sample_dot_env.txt`. The outer dotenv path points to that file inside the container. File values override inherited application settings.
- Local SQLite setup uses the same sample with `DISA_DJ__DATABASE_URL` changed in the copied `../.env`, for example to `sqlite:///../DBs/DISA.sqlite`.
- Docker commands use `docker compose exec web uv run --locked --offline --group local ...`. Rebuild after dependency changes.

## Coding directives (Python)

### Type hints and imports

- Annotate new functions and important variables using Python 3.12 syntax. Prefer built-in types such as `list[str]` and unions such as `str | None`.
- Avoid adding imports that are not needed at runtime or for meaningful type clarity.

### Script structure

- Structure runnable modules as:
  - `def main() -> None: ...`
  - `if __name__ == '__main__': main()`
- Keep `main()` simple: parse arguments and coordinate helper functions.
- Put substantive logic into top-level helpers; do not define functions inside other functions.
- Prefer shallow, explicit call paths.

### Functions and control flow

- Prefer a local result and a final return when that improves clarity.
- Do not define functions inside other functions.
- Favor clarity and explicitness over cleverness.

### Settings

- Keep fixed, non-secret values in code. Read secrets and values that vary by environment from the outer dotenv file.
- Read required values with `os.environ['NAME']` and JSON values with `json.loads(os.environ['NAME'])`.
- Group related settings under short comments. Keep Django settings in `config/settings.py` and application settings in `disa_app/settings_app.py`. Preserve the separate settings used by the guarded test runner.

### Logging

- When adding a log statement, when possible, format variable values as a label, followed by a comma and a space, with the value enclosed in double backticks.
- Prefer a label that matches the variable name. For example: ```log.debug(f'branch_and_commit, ``{branch_and_commit}``')```

### HTTP and networking

- The existing application uses `requests`; do not introduce another HTTP library without a documented reason.

### Docstrings

- Use triple-quoted docstrings.
- Write docstrings in present tense, with triple quotes on their own lines.
- End non-test function docstrings with `Called by: the_caller_function()` or the fully qualified caller.
- Start test-function docstring text with `Checks...`.
- For header comments inside functions, start the comment with two hashes.

### Additional coding directives

- Inspect `/ruff.toml` for line length, quote style, and related settings.

### Markdown formatting

- Do not use hard line breaks in Markdown files; let paragraphs wrap naturally.
- When a Markdown file has more than three top-level `##` headings, add a contents list near the top with links to those headings.

## Django architecture conventions

### View-layer responsibilities

- Write new application endpoints as function-based views.
- `disa_app/views.py` should contain only view functions that directly handle endpoints listed in `config/urls.py`.
- Views should parse request input, perform minimal validation, delegate substantive work to `disa_app/lib/`, and create the response.

### Business logic placement

- Put domain logic, integrations, and reusable operations in `disa_app/lib/`, not in `disa_app/views.py`.
- Prefer testable functions that accept ordinary Python values rather than Django request objects when practical.

### Imports and dependencies

- Keep view imports limited to needed Django primitives and application helpers.
- Do not create a second collection of business-logic helpers inside `views.py`.

## Front-end change guidance

- Use JavaScript only where it is required.
- Prefer CSS, Python, or Django-template changes when they can provide the requested behavior.

## Tests

- Use Django's test framework.
- Tests are development-only. `run_tests.py` creates separate temporary SQLite databases for Django and SQLAlchemy-backed tests and removes them after the run.
- `config/settings_test.py` replaces Django's normal database with in-memory SQLite and redirects SQLAlchemy when the guarded runner supplies its temporary fixture URL.
- `run_tests.py` displays the configured database targets without credentials. Manual runs require the exact response `yes`; automated development deployments require the exact startup environment value `DISA_DJ__AUTOMATED_TEST_AUTHORIZATION=run-development-tests`.
- Never run the test suite against production data.
- New behavior should usually include a focused success case and at least one failure or edge case.

## Change workflow expectations

1. Read relevant surrounding code and match existing conventions.
2. Make the smallest correct change that satisfies the request.
3. Update tests and run `uv run ./run_tests.py` against the generated test fixtures.
4. If tests cannot run, state the reason and the exact command that remains to be run.

### Local work and GitHub

- Preserve the user's edits. Leave local changes uncommitted for review unless the user explicitly asks for a commit. Pushing changes, opening pull requests, posting comments, and closing issues each require authorization.
- For authorized issue work, read the issue and comments first. Identify Codex visibly on new or edited posts. Begin new issue descriptions with `Created by Codex at the user's request.` and comments with `Codex response`.
- Preserve an explicitly requested prompt record in the user's words, subject to the privacy rules below. Clearly distinguish the user's request from Codex's report.
- Verify posted text and links. Report what changed, which checks ran, and what still needs review. Keep issues open unless the user asks for closure.

### Commit messages

- Do not commit on your own. Use the bullets below only when asked to prepare commits and commit.
- Group related files into focused commits; do not require a separate commit for every file.
- Keep each commit message brief, with no more than ten words.
- Write messages in the present tense so they complete the phrase "This commit..." Begin with a fitting verb such as "Adds," "Implements," or "Updates."

## Privacy and publication

- Review tracked files, GitHub text, and attachments for private information before sharing. Keep server identities, credentials, personal information, and sensitive working notes out of public and private repositories alike. Use relative paths in documentation and examples.
- Discuss security findings privately with the user. Describe general improvements and check results in repository updates. If wording could reveal sensitive information, show the user the proposed wording privately and wait for confirmation before posting.
- Keep server deployment instructions outside READMEs.

## If instructions are missing or ambiguous

- Do not ask questions unless necessary to proceed safely.
- Make reasonable assumptions, state them explicitly, and continue.
- If blocked, provide what was tried, what was found, and the smallest concrete next step.

## Agent project index

- `manage.py`: Django command entry point.
- `config/settings.py`: loads the outer `.env` unconditionally for host, server, and Docker work.
- `config/settings_test.py`: replaces Django's database with in-memory SQLite and accepts the temporary SQLAlchemy fixture URL from `run_tests.py`.
- `config/passenger_wsgi.py`: WSGI entry point. Uses the same dotenv settings loader.
- `config/urls.py`: endpoint routing.
- `disa_app/views.py`: endpoint handlers.
- `disa_app/lib/`: most application and data-handling logic.
- `disa_app/models.py`: Django-managed user-profile and deletion-marker models.
- `disa_app/models_sqlalchemy.py`: SQLAlchemy mappings for the main historical data.
- `disa_app/settings_app.py`: application settings read from `DISA_DJ__...` environment variables.
- `disa_app/tests/`: Django tests; SQLAlchemy-backed tests use the generated SQLite fixture.
- `disa_app/tests/sqlalchemy_fixture_builder.py`: creates the SQLAlchemy schema and synthetic rows required by tests.
- `disa_app/static/data/`: generated browse and denormalized JSON files; large generated files are ignored.
- `pyproject.toml` and `uv.lock`: authoritative dependency declarations for Docker, local, and server work.
- The enclosing outer directory contains `.env`, databases, logs, caches, and the deployment caller. Do not copy sensitive outer-directory values into this public repository.

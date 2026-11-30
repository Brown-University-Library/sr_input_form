# AGENTS.md — Repository Agent Instructions (Source of Truth)

This file defines the canonical coding directives for this repository.

Keep this file within 300 lines, including blank lines. Trim repeated guidance first so the project-specific instructions and index stay useful.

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
- Target runtime: Python 3.8, as specified by `pyproject.toml`
- Dependency and execution tool for Docker, local, and server work: `uv`
- The repository root is the directory containing this file, `.git/`, and `manage.py`.
- Docker installs uv-managed Python 3.8.20; preserve the shared TOML Python range unless explicitly asked to change it.

## How to run code

- Assume the user is in the repository root.
- Do not activate a virtual environment or source shell settings files.
- Run a script via: `uv run ./path_to_script.py --help`
- Run tests via: `uv run ./run_tests.py`
- Run a selected test via: `uv run ./run_tests.py disa_app.tests.test_module`
- Run Django management commands via: `uv run ./manage.py THE-COMMAND`
- Host/server settings come from `../.env`; Docker mounts `../docker/`, creates its missing `.env` from the shared `sample_dot_env.txt` (Docker defaults), and exposes it through `/sr_project_stuff/.env`. Existing files are preserved. File values override inherited application settings.
- Local SQLite setup uses the same sample with `DISA_DJ__DATABASE_URL` changed in the copied `../.env`, for example to `sqlite:///../DBs/DISA.sqlite`.
- Docker commands use `docker compose exec web uv run --locked --offline --group local ...`; dependencies live at `/opt/venv`, managed Python at `/opt/python`. Rebuild after dependency changes.

## Coding directives (Python)

### Type hints and imports

- Use type hints that work on Python 3.8.
- Use `typing.List`, `typing.Dict`, `typing.Optional`, and related forms where built-in generics or `X | None` would require a newer Python.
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

- For new projects, use one self-contained `settings.py`. Avoid importing or inheriting settings from a base settings file. Add a separate settings file for GitHub CI only when CI needs one.
- Keep DISA’s existing layout. `config/settings.py` loads the dotenv file, `disa_app/settings_app.py` reads application values, and `config/settings_test.py` supplies the isolated test settings. Apply these preferences as settings are added or changed.
- Put fixed, non-secret values directly in code. Read secrets and values that differ across local, development, and production from each environment’s dotenv file.
- Keep settings modules focused on loading dotenv and making simple assignments. Read required values directly, as in `EMAIL_HOST = os.environ['DISA_DJ__EMAIL_HOST']`, so a missing key raises `KeyError`. Decode required JSON values with `json.loads(os.environ['DISA_DJ__DATABASES_JSON'])`. Put validation and other logic in the code that uses the settings or in a helper.
- Group related settings under short comments such as `## email settings`, with a blank line between groups. In a Django settings file that contains both kinds of settings, put standard Django settings first and application settings second. Use these exact 50-character headers in that order.

  ```python
  ## standard django settings ----------------------
  ## application settings --------------------------
  ```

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

- `disa_app/views.py` should contain only view functions that directly handle endpoints listed in `config/urls.py`.
- Use function-based views for new application endpoints. Django handles the admin routes and the root redirect directly in `config/urls.py`.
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

### Git and GitHub actions

- Work locally from the user's request. Leave changes uncommitted for review unless the user explicitly asks you to create or amend a commit for those changes.
- Push changes, create or edit an issue, post a comment or review, and open or merge a pull request only when the user's instructions cover that action.
- Leave an issue open unless the user asks you to close that specific issue. Use ordinary references such as `Refs #123` in commit messages and pull requests. Before merging, check whether GitHub would also close a linked issue. If the user hasn't authorized that closure, leave the merge pending.

### Writing on GitHub

- Identify Codex as the author of every GitHub post or edit. Begin new issue descriptions with `Created by Codex at the user's request.` Begin issue comments with `Codex response` and say whether you are answering a question, proposing a change, or reporting completed work.
- Read the issue and its comments before replying. Summarize the user's request in fresh wording. Attribute the request to the user and distinguish Codex's proposals from decisions the user has made.
- In work reports, name the files changed and the checks actually run. Say whether the changes are local, committed, or pushed, and what still needs review.
- Use a structured body field when available. For multiline text with `gh`, use a temporary file and `--body-file`. After posting or editing, read back the text, verify the attribution, and return the direct link. If a post appears to have failed, check whether it was published before retrying.

### Commit messages

- Group related files into focused commits; do not require a separate commit for every file.
- Keep each commit message brief, with no more than ten words.
- Write messages in the present tense so they complete the phrase "This commit..." Begin with a fitting verb such as "Adds," "Implements," or "Updates."

## Privacy and publication

- These rules cover tracked files, agent notes, GitHub posts and edits, commit messages, and attachments in both public and private repositories. Permission to inspect local files, conversations, and tool output is for the requested work. Keep sensitive working notes outside Git.
- Write a fresh summary for repository posts. Keep private conversation excerpts, raw logs, tracebacks, and configuration out of them. Use generic descriptions, relative paths, or variable names in examples. Omit credentials, tokens, session data, personal information, hostnames, server IP addresses, private endpoints, and full server filesystem paths.
- Discuss suspected security problems privately with the user. In repository updates, describe the general improvement and what you checked. Keep details about affected systems and ways to exploit a weakness private.
- Before publishing, review the exact text, links, screenshots, and attachments together. If you are unsure what they reveal, show the user sanitized wording in the private conversation and wait for confirmation of that wording. When the user has authorized the post and the content is safe, proceed.
- Keep server deployment instructions, including references to deployment caller scripts, outside READMEs.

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
- The enclosing outer directory contains `.env`, databases, logs, caches, and the deployment caller. Handle material from that directory according to [Privacy and publication](#privacy-and-publication).

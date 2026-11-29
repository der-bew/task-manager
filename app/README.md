# Task Manager API

A FastAPI application for managing user-owned tasks. It uses asynchronous
SQLAlchemy sessions, PostgreSQL, Celery with Redis, password hashing, and JWT
bearer tokens.

## Requirements

- Python 3.14 or newer
- [uv](https://docs.astral.sh/uv/)

Start PostgreSQL and Redis, then run the following commands from the `app`
directory, using credentials appropriate for your local PostgreSQL instance:

```bash
export DATABASE_URL='postgresql+asyncpg://USER:PASSWORD@localhost:5432/taskdb'
export CELERY_BROKER_URL='redis://localhost:6379/0'
uv sync
uv run fastapi dev main.py
```

In separate terminals, with the same environment, start the worker and,
optionally, the scheduler:

```bash
uv run celery -A jobs.celery_app worker --loglevel=INFO
uv run celery -A jobs.celery_app beat --loglevel=INFO
```

Alternatively, follow the Docker Compose instructions in the root README.
The development server starts at `http://127.0.0.1:8000`. Interactive API
documentation is available at `http://127.0.0.1:8000/docs`. Database tables are
created on startup if they do not already exist.

Existing databases created before task attachments were added need a one-time
schema update. Back up the database, then run this from `app` with the same
`DATABASE_URL` and working directory as the API:

```bash
uv run python -m scripts.add_task_attachment_column
```

The update preserves existing tasks and is safe to run again. Restart the API
afterward. Table creation on startup does not update existing tables.

## Configuration

Settings can be provided through environment variables or an `.env` file in
the working directory:

| Setting | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg:///taskmanager` | Async SQLAlchemy PostgreSQL URL. Set explicitly for your server and credentials. |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Redis broker URL, shared by API, worker, and Beat. |
| `SECRET_KEY` | Development value in the source | JWT signing key. Set a unique, secret value before deployment. |
| `ALGORITHM` | `HS256` | JWT signing algorithm. |
| `ACCESS_TOKEN_EXPIRES_MINUTES` | `30` | Access-token lifetime in minutes. |
| `SQL_ECHO` | `false` | Whether SQLAlchemy logs SQL statements. |

Generate a signing key with `uv run python -c "import secrets; print(secrets.token_hex(32))"`
and set it as `SECRET_KEY`. Keep the key and any `.env` file out of version
control. Changing the key invalidates existing tokens.

## Background jobs

The password-reset and attachment placeholders are queued in Redis and run by
Celery workers. The reset job still **only logs the reset token**; it does not
send email. This is unsafe for production: implement a real mail provider and
stop logging tokens before deploying. API and workers must share `SECRET_KEY`.

Beat is configured in `jobs.py` with an empty `beat_schedule`; add actual
periodic tasks and their schedules there when requirements are known. Run
exactly one Beat instance per schedule. Workers can be scaled independently.
Redis has no result backend configured. Jobs use late acknowledgements and may
run more than once, particularly after worker failures or after the one-hour
Redis visibility timeout; make real jobs idempotent and set an appropriate
timeout for their maximum runtime. Failures are logged; tasks do not
automatically retry. Protect Redis from unauthorized access: queued messages
contain email addresses and attachment metadata.

If publishing fails, the API returns 503. For attachments, the file and
database update have already been saved when a publishing failure occurs; the
response says so. Database writes and broker publishing are not atomic, so a
process crash between them can lose the job. Use a transactional outbox if
guaranteed publication is required.

## Import an existing SQLite database

The import is explicit; starting the app does not migrate SQLite data. Back up
the SQLite database and uploads, and stop all writers (including API and
workers) throughout the import. Use a consistent SQLite backup including any
WAL changes. Set `DATABASE_URL` to the destination PostgreSQL database and run:

```bash
uv run python -m scripts.migrate_sqlite_to_postgres /absolute/path/to/tasks.db
```

The destination `users` and `tasks` tables must both be empty. The import reads
SQLite without modifying it, copies users and tasks in a single PostgreSQL
transaction, preserves IDs and resets their sequences. Old schemas without
`attachment_url` are supported; unrecognized or missing columns cause an
error. Naive SQLite timestamps are interpreted as UTC. Other tables are not
imported. Copy the existing uploads separately into the configured `UPLOAD_DIR`
while preserving filenames; database attachment URLs alone do not copy files.
Verify counts, login, and attachments before switching traffic.

For Compose, start `db` and `redis`, build the image, then run the import from
the repository root (adjust the source path):

```bash
docker compose up -d db redis
docker compose build api
docker compose run --rm --no-deps -v "$PWD/app/tasks.db:/source/tasks.db:ro" \
  api python -m scripts.migrate_sqlite_to_postgres /source/tasks.db
```

Copy any old uploads to the Compose `uploads_data` volume separately, then
start the application with `docker compose up -d`. Never delete an existing
PostgreSQL volume to make the destination empty without a verified backup.

## API

Register with an email and password, then log in to receive a bearer token. In
`/docs`, use **Authorize** with the email as the username and the registered
password. Task routes require authentication.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/auth/register` | Register a user. |
| POST | `/api/v1/auth/login` | Obtain an access token using form-encoded credentials. |
| POST | `/api/v1/tasks/` | Create a task for the current user. |
| GET | `/api/v1/tasks/` | List the current user's tasks. |
| GET | `/api/v1/tasks/all` | List all tasks (admin only). |
| GET | `/api/v1/tasks/{task_id}` | Get a task (owner or admin). |
| PATCH | `/api/v1/tasks/{task_id}` | Update a task (owner or admin). |

## Sample tasks and pagination

Start the API and register a user first. From `app`, using the same
`DATABASE_URL` and working directory as the API, run:

```bash
uv run python -m scripts.seed_tasks user@example.com
```

Each run adds 25 tasks with descriptions for that user; it does not change or
remove existing tasks. After
authorizing in `/docs`, request:

```text
GET /api/v1/tasks/?page=1&size=10
GET /api/v1/tasks/?page=2&size=10
GET /api/v1/tasks/?page=3&size=10
```

Responses include `items`, `total`, `page`, `size`, and `pages`. Pagination
defaults to page 1 with 10 items per page; `size` can be between 1 and 100. A
new user with only the seeded tasks will see 10, 10, and 5 items on those pages.

## Tests

Run the test suite from `app`:

```bash
uv run python -m unittest discover -s tests -v
```

The application tests use an in-memory SQLite database.

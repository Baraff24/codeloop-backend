# Operations

[Start here](../README.md) · [Architecture](architecture.md) · [Browser API](api.md)

## Service controls

Run these commands from the repository root with the development stack.

| Command | Use |
| --- | --- |
| `docker compose ps` | Check app, database, Redis, worker and Beat status |
| `docker compose logs -f app celery celery-beat` | Follow grading, event processing and recovery logs |
| `docker compose exec redis redis-cli ping` | Check broker connectivity inside Compose |
| `docker compose exec app python manage.py showmigrations` | Check applied migrations |
| `docker compose down` | Stop the stack and keep named volumes |

Development exposes Django on port 8000 and PostgreSQL on `127.0.0.1:5432`. Redis is reachable
inside the Compose network. The app applies migrations on startup. The worker processes event
tasks and Beat schedules recovery, so keep both services running for the full tutor workflow.
Run one Beat scheduler per deployment.

## Author an exercise

1. Open [Django admin](http://localhost:8000/admin/) as a staff account with content permissions.
2. Create an **Exercise** as a draft. Choose a topic slug, exercise kind, difficulty from 1 to 3
   and base XP. Enter the prompt, the authored solution and the explanation.
3. Create **Hints** for the draft, with order values starting at 1. Each order value is unique
   within that exercise.
4. Activate the exercise. Its content and hints form a published version. To revise one, publish
   a new exercise row and archive the previous row by clearing **Is active**. The previous row
   keeps its original completions, XP and referenced hints.

Write the **Prompt** as one instruction paragraph, a blank line, then only code. The frontend
depends on this shape. A guided completion has exactly one `___` in its code and a quiz has
none. The **Explanation** says in one to three sentences why the solution works. Learners see it
after a correct answer.

For a **code quiz**, set **Options** and **Answer spec** to JSON values such as these.

```json
[{"id":"a","text":"20"},{"id":"b","text":"14"}]
```

```json
{"correct_option":"b"}
```

For a **guided completion**, use `[]` for **Options** and list acceptable text variants in
**Answer spec**. For example, both forms below are valid in a prompt for the first three
characters of a Python string.

```json
{"accepted_answers":[":3","0:3"]}
```

Both kinds accept an optional `feedback` object in **Answer spec**, which maps a wrong answer
to a message of at most 200 characters. Quiz keys are wrong option ids. Guided keys are wrong
texts, normalized like answers, and may not equal an accepted answer.

```json
{"correct_option":"b","feedback":{"a":"Do all the operators have the same priority?"}}
```

The demo seed publishes 32 authored exercises in five topics (`python-basics`, `strings`,
`lists`, `loops`, `functions`) across three levels, and archives the eight from the first
version. Use
`docker compose exec app python manage.py seed_codeloop` to install them.
`--demo-user` additionally creates a verified learner in the development profile when
`CODELOOP_DEMO_PASSWORD` is supplied for account creation.

Run the command again after an upgrade that changes the catalogue. New exercises count as
unsolved; earned XP stays. Published exercises are frozen, so editing a seeded exercise in the
code does not change databases that already have it: add it under a new key and archive the old one.

## Recover a blocked session

A pending event survives a Redis outage in PostgreSQL. Once Redis, the worker and Beat are
available, Beat republishes eligible pending events that are at least ten seconds old. Recovery
runs every ten seconds in batches of up to 100 sessions. A failed head pauses its own session.

| Observation | Check |
| --- | --- |
| Readiness returns HTTP 503 | Check the database service, credentials and Django's database connection |
| Answers return grades, but events remain pending across sessions | Check Redis, the worker, Beat and the `learning_event_dispatch_deferred` log |
| An event is `PENDING` with `blocked_by_event_id` | Inspect the referenced failed event and its processing logs |
| An event is `FAILED` | Check `learning_event_processing_error` logs for the event ID and error type |
| A decision exists but the UI shows an old hint | Compare the response's exercise and event IDs with the current screen |

After addressing a processing failure, open **Telemetry → Learning events** in Django admin.
Filter by **Failed**, select the event, and run **Requeue the selected failed learning events**.
The action requires change permission for learning events. It clears the failure count and
returns the existing event to `PENDING`. Verify that it becomes `PROCESSED` and that the next
event can finish. `learning_event_processed` includes the recorded rule and elapsed milliseconds.

## Deployment and configuration

Use [`.env.example`](../.env.example) as the starting configuration for each environment.

| Setting | Purpose |
| --- | --- |
| `SECRET_KEY`, `DB_*` | Django signing key and PostgreSQL credentials and address |
| `CODELOOP_JWT_SIGNING_KEY` | Optional independent signing secret for browser JWTs. When empty, Simple JWT uses Django's `SECRET_KEY`. |
| `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` | Redis endpoints for Celery |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_CORS_ALLOWED_ORIGINS` | Allowed hosts and comma-separated browser origins |
| `DOMAIN`, `CADDY_EMAIL` | Public hostname and certificate contact for Caddy |
| `CODELOOP_FRONTEND_DIST` | Path to the React build directory, relative to Compose or absolute. Defaults to `../codeloop-frontend/dist`. |
| `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Console mail in development or an SMTP connection for production |
| `EMAIL_USE_SSL`, `EMAIL_USE_TLS`, `EMAIL_TIMEOUT`, `DEFAULT_FROM_EMAIL` | Implicit TLS or STARTTLS, connection timeout in seconds and sender address |
| `SITE_ID` | Django Site record used by account flows. The default is 1 |

For production, set a unique secret key and database credentials, use the public hostname and
HTTPS origins, and configure working SMTP. Compose selects `config.settings.production` with
debug disabled, HTTPS redirects, secure cookies and HSTS. Set the HSTS preload and subdomain
options to match your domain's HTTPS setup. Build the React app with `npm run build` in the
frontend repository before starting Compose. If the repositories have different parent
directories, set `CODELOOP_FRONTEND_DIST` in the backend's `.env` to the absolute path of
the frontend's `dist` directory. Caddy serves that build and forwards `/api/v1/` and
`/admin/` to Django on the same HTTPS origin. It also serves Django's static and media
volumes. PostgreSQL and Redis stay on the internal network. Redis enables AOF persistence
in the production configuration.

```sh
docker compose -f docker-compose.prod.yml up --build -d
docker compose -f docker-compose.prod.yml exec app python manage.py check --deploy
```

Run Django migrations before deploying the Simple JWT flow. The migration removes the
previous custom JWT session table. API clients sign in again for a Simple JWT access token.
Celery Beat runs Simple JWT's `flushexpiredtokens` command daily.

For a domain mailbox hosted on Aruba, use the SMTP backend with `EMAIL_HOST=smtps.aruba.it`,
`EMAIL_PORT=465`, `EMAIL_USE_SSL=True` and `EMAIL_USE_TLS=False`. Use the full mailbox address
for `EMAIL_HOST_USER` and `DEFAULT_FROM_EMAIL`. Set `EMAIL_HOST_PASSWORD` to the mailbox
password or its app password if two-step verification is enabled.

Registration requires email verification. The existing account API's profile-completion
endpoint uses first name, last name, telephone and gender. Account detail requests require a
completed profile, and user listing is reserved for superusers. The allauth browser account pages
live under `/api/v1/auth/account/`. Login uses an email address and password across the browser
API, account pages and Django admin. Google OAuth is paused. The console email backend is
sufficient for local verification links. `LOGIN_URL` and `LOGIN_REDIRECT_URL` control the HTML
account flow. A password reset requested through the API emails a link to the React
page `/reset-password/{uid}/{token}` on the host that received the
request, so call the endpoint through the same-origin proxy. A reset requested from the allauth
browser pages links to the allauth page.

Back up PostgreSQL and media before an existing deployment upgrade. A PostgreSQL 16 template
deployment requires a logical dump and restore into a fresh PostgreSQL 18 volume. The original
PostgreSQL 16 `./data/postgresql` directory remains a separate data source. Reconcile
existing migration history with the committed migrations and verify the restored database.
Use `--fake-initial` only after confirming the initial tables match. `docker compose down -v`
deletes named volumes, including database data.

## Runtime and dependency updates

| Component | Pinned runtime |
| --- | --- |
| Python | 3.14.8 |
| Django / Django REST Framework | 6.1.4 / 3.18.3 |
| dj-rest-auth / django-allauth | 7.2.0 / 65.19.7 |
| Simple JWT | 5.5.1 |
| Celery / Redis server / Redis client | 5.6.3 / 8.10.2 / 6.4.0 |
| PostgreSQL / Psycopg | 18.6 / 3.3.6 |
| Gunicorn / Uvicorn / Uvicorn worker | 26.2.0 / 0.54.0 / 0.4.0 |
| Caddy | 2.11.7 |

Update dependencies through `uv` and commit [`pyproject.toml`](../pyproject.toml) with
[`uv.lock`](../uv.lock). For a specific upgrade, edit the applicable version and run
`uv lock --upgrade-package <package>`, then `uv sync --locked`, `uv pip check` and the
[backend checks](../README.md#verify-changes). Rebuild both development and deployment images
after dependency changes. Kombu's current dependency constrains the Redis Python client to
versions below 6.5.

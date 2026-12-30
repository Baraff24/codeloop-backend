# CodeLoop backend

CodeLoop is an adaptive tutor for programming practice. Django grades quizzes and guided
completions and awards XP on the first correct completion of each exercise version. Celery
offers hints and level changes asynchronously. Learners explicitly reveal hints and accept or decline level proposals. The browser reads the event history and the current session target.

| Start here | What you will find |
| --- | --- |
| [Architecture](docs/architecture.md) | Module boundaries, the attempt lifecycle, data guarantees and adaptation rules |
| [Browser API](docs/api.md) | JWT authentication, endpoint contracts and an end-to-end demo |
| [Deployment](docs/operations.md#deployment-and-configuration) | Serve React locally or connect a separate Vercel frontend |
| [Operations](docs/operations.md) | Exercise authoring, configuration, deployment and event recovery |

## Run locally

From the repository root, copy `.env.example` to `.env` and set a local `SECRET_KEY` and
`DB_PASSWORD`. Then start the development stack.

```sh
docker compose up --build -d
docker compose ps
docker compose exec app python manage.py seed_codeloop
```

The app container applies migrations and collects static files at startup. Once Django is ready,
open [Swagger UI](http://localhost:8000/api/v1/schema/swagger-ui/) or
[Django admin](http://localhost:8000/admin/). Check PostgreSQL connectivity through the
[readiness endpoint](http://localhost:8000/api/v1/health/ready/).

To seed a verified learner, set and export your chosen password as `CODELOOP_DEMO_PASSWORD`
in your shell and run the seed again.

```sh
docker compose exec -e CODELOOP_DEMO_PASSWORD app python manage.py seed_codeloop --demo-user
```

Sign in with `demo@codeloop.example` and your chosen password. The full catalog contains
120 Python exercises across ten topics and three levels. The original eight exercises keep
their IDs. Repeating the seed preserves XP, attempts, archived exercises and the demo password.
See the [learning path](docs/operations.md#python-learning-path). Use
`docker compose exec app python manage.py createsuperuser` to create a separate admin account.
Give it an email address and use that email to sign in to Django admin.

## Verify changes

```sh
docker compose exec app python manage.py check
docker compose exec app python manage.py makemigrations --check --dry-run
docker compose exec app python manage.py test accounts learning
docker compose exec app python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml
docker compose exec app ruff check .
```

Run `uv sync --locked` from the repository root to prepare a host environment using
`.python-version` and `uv.lock`. Run `uv run --locked ruff check app` for a host-side lint check.
The Django test suite uses PostgreSQL to exercise row locks and database constraints.

Use `docker compose restart app celery celery-beat` after Python code changes in the development
mounts. Rebuild the images after dependency changes.

## Repository layout

- [`app/`](app/) contains Django models, HTTP endpoints, application services and worker tasks.
- [`docs/`](docs/) contains the backend guides.
- [`docker-compose.yml`](docker-compose.yml) runs the development stack.
- [`docker-compose.prod.yml`](docker-compose.prod.yml) runs the HTTPS stack with Caddy.
- [`.env.example`](.env.example) lists the environment variables for a new installation.

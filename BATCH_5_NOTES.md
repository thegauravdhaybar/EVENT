# Batch 5 of 5: reports, API docs, security pass, Docker, README

This is the last batch. Read `README.md` first: it covers setup, the API rules, files,
payments, jobs, deploy and the production checklist.

## What was added
- **Admin dashboard and reports** (`adminpanel`): `GET admin/dashboard/`,
  `POST admin/reports/revenue/` (online + manual, by day or month, by plan),
  `admin/reports/requests/` (by status, city, event type and category, connection rate,
  first response time, lead answer rate) and `admin/reports/suppliers/` (supplier performance).
- **CSV exports**: `POST admin/exports/{users,suppliers,payments,requests,audit-logs}/`.
  - The files are streamed and open in Excel.
  - Cells that start with `= + - @` are neutralised, so the files can't run formulas (CSV injection).
  - Every export is audit-logged, and exports are rate limited (`THROTTLE_EXPORTS`).
- **Swagger** at `/api/docs/` and the OpenAPI file at `/api/schema/` (drf-spectacular).
  - Request bodies are read automatically from the input serializers (`config/schema.py`).
  - The views were not changed.
  - APIs are grouped by role and app.
  - Docs are on while DEBUG is on. Use `API_DOCS_ENABLED` to change that.
- **Security pass**:
  - With `DJANGO_DEBUG=false`, the server won't start with a weak or example `DJANGO_SECRET_KEY`.
  - `manage.py check --deploy` passes with production settings. The CSRF check is silenced
    with a reason: the API uses JWT only, no cookies.
  - Optional `DJANGO_HSTS_PRELOAD`.
  - Date filters no longer use MySQL `__date` lookups, which need MySQL's time zone tables.
    They now use plain datetime ranges in India time.
  - Empty `.env` values now fall back to the default for true/false settings too.
  - Tests now check every URL: no ids in URLs, the right role on every `admin/`, `supplier/`
    and `customer/` URL, and only a known list of public URLs.
- **Docker**: `Dockerfile` (multi-stage, runs as a non-root user), `docker-compose.yml` (MySQL, Redis,
  web/gunicorn, Celery worker, Celery beat, nginx), and `docker/` (gunicorn, nginx, entrypoint),
  plus `.dockerignore`.
- **Tests**: `scripts/test_batch_5.py` (19 tests, including one full end-to-end flow through the
  APIs) and `scripts/test_all.py` (runs batches 1–5 and prints one summary).
- **README.md**.

## .env / requirements
- New in `.env.example`: `MYSQL_ROOT_PASSWORD` (Docker only), `API_DOCS_ENABLED`, `WEB_CONCURRENCY`,
  `THROTTLE_EXPORTS` and `DJANGO_HSTS_PRELOAD`.
- New packages: `drf-spectacular` (+ its dependencies), `gunicorn` (used in Docker/Linux) and
  `packaging` (needed by Celery's Redis transport).
- If your own `.env` has `DJANGO_DEBUG=false`, make sure `DJANGO_SECRET_KEY` is 50+ random
  characters, or the server won't start.

# PickPlot WMS

## Level 2 — Async persistence checkpoint

Python 3.12 warehouse configuration and route planning. The WMS lives in `platform/`.

### Decisions

- FastAPI handlers delegate to typed services. Repositories own SQLAlchemy 2.0 async queries.
- PostgreSQL stores validated layouts, location formats, strategies and rules in JSONB. A tenant key authenticates requests, and every warehouse query includes the authenticated tenant ID.
- Writes commit within the request dependency before the response is sent. A conditional revision update detects concurrent edits.
- Alembic owns schema creation. Its first migration adopts the exact Level 1 schema in place or creates it on an empty database. Back up persistent data before migrating.
- Dijkstra finds the shortest path for each leg. The listed-order and nearest-next strategies remain configurable per warehouse.
- Readiness checks PostgreSQL and Redis. PostgreSQL remains the source of truth.

### File tree

- `platform/compose.yaml`, `Dockerfile` — local PostgreSQL, Redis, migration and API services
- `platform/alembic.ini`, `migrations/` — schema changes
- `platform/pickplot/api.py`, `index.html` — HTTP handlers and configuration UI
- `platform/pickplot/db.py`, `repository.py`, `service.py` — typed persistence and use cases
- `platform/pickplot/domain.py`, `__main__.py` — configuration, routing and tenant provisioning
- `platform/pyproject.toml`, `requirements-dev.txt`, `tests/` — pytest, Ruff and strict mypy

### Run

From `platform/`, create `.env` once if needed, start Compose, then provision a tenant.

```sh
python -c "from pathlib import Path; import secrets; Path('.env').open('x').write('POSTGRES_PASSWORD='+secrets.token_hex(24)+'\n')"
docker compose up --build -d
docker compose exec api python -m pickplot tenant "My warehouse company"
```

Open http://127.0.0.1:8000. Connect with the tenant key, configure a warehouse, save, and preview a route. See `/docs` for the API and `/health/ready` for readiness. With standalone PostgreSQL, run `alembic upgrade head` before starting Uvicorn.

### Test

```sh
python -m pip install -r requirements-dev.txt
pytest -q
ruff check .
mypy
```

To include the API test, set `DATABASE_URL` to a dedicated migrated test database and `PICKPLOT_TEST_URL` to the running app that uses it. The test provisions and cleans up two test tenants.

### Status and known issues

- Passed all five pytest tests with PostgreSQL, plus Ruff and strict mypy. Verified a clean migration and an in-place migration with existing Level 1 records.
- Readiness returned 200 with both stores available and 503 after Redis stopped. The Docker Compose build still needs verification on a Docker host.
- Next checkpoint covers arq, OR-Tools, and the Jinja2/HTMX/Alpine installable PWA. Existing route previews run synchronously from the caller's perspective using the current planning algorithm.
- Operational order execution, picker identity, key rotation, offline sync and audit trails are future work. The current tenant key grants tenant-wide administration.

# PickPlot WMS

## Level 1 — Data model, tenant isolation and JWT

Python 3.12, FastAPI, async SQLAlchemy 2.0, Alembic, PostgreSQL, Redis and Docker Compose. The warehouse visualizer remains available in the original repository tree. This WMS uses a fresh database.

### Decisions

- Domain tables cover Tenant, Warehouse, Zone, Location, SKU, Inventory, Order, OrderLine, Task, Worker and AuditLog.
- Tenant IDs and warehouse IDs are enforced on related records with composite foreign keys. Repositories also scope queries using the tenant derived from the authenticated worker.
- Worker passwords use Argon2id. JWTs expire after 15 minutes. The API checks issuer, audience, time claims and signature, then reloads the worker's current role and active status from PostgreSQL.
- Admin, Supervisor and Picker can read their tenant's warehouse configuration. Admin and Supervisor can register locations. Location creation and its audit entry share a transaction.
- Each warehouse stores layout, naming format, picking strategy and business rules as data. Location patterns use uppercase literals, `{L:n}` for letters and `{D:n}` for digits. For instance, `C-{L:1}-{D:2}` accepts `C-A-09`.
- Alembic owns DDL. The disposable test database fixture applies the same migrations as Compose.

### File tree

- `app/api/`, `app/services/`, `app/repositories/` — HTTP endpoints, business rules and scoped SQL
- `app/models/`, `app/schemas/` — SQLAlchemy models and Pydantic API schemas
- `app/main.py`, `app/db.py`, `app/templates/` — application, storage configuration and landing page
- `app/seed.py` — idempotent local demo seed entry point
- `migrations/`, `alembic.ini` — schema revisions
- `Dockerfile`, `compose.yaml`, `requirements*.txt`, `pyproject.toml`, `tests/` — runtime and verification

### Run

From the repository root, create `.env` once and start the stack.

```sh
python -c "import secrets; from pathlib import Path; Path('.env').open('x').write('POSTGRES_PASSWORD='+secrets.token_hex(24)+'\nJWT_SECRET='+secrets.token_hex(32)+'\n')"
docker compose up --build -d
```

Set `PICKPLOT_SEED_PASSWORD` in your terminal to a local demo password of at least 12 characters, then run:

```sh
docker compose exec -e PICKPLOT_SEED_PASSWORD app python -m app.seed
```

Open http://127.0.0.1:8000/docs. Submit `POST /api/v1/auth/token` with the tenant slug, `admin@example.com` and your demo password. Paste the returned access token into **Authorize**. The Supervisor and Picker emails are `supervisor@example.com` and `picker@example.com`.

| Tenant | Warehouse | Locations | Configured strategy |
| --- | --- | ---: | --- |
| `ecom` | Small e-commerce parcel cage | 4 | Discrete |
| `retail` | Large retail distribution centre | 288 | Batch |
| `coldchain` | Frozen and chilled chambers | 16 | Zone |

The seed creates one example SKU, inventory record, order, line and task for each warehouse. Re-running it skips existing demo tenants and preserves their credentials and data.

### Test

```sh
docker compose --profile test run --rm --build test
python -m pip install -r requirements-dev.txt
ruff check .
mypy
```

For a local non-Docker test run, set `DATABASE_URL` to a disposable PostgreSQL server with a role that can create databases, set `PICKPLOT_RUN_DB_TESTS=1`, and run `pytest -q`.

### Status and known issues

- Passed pytest against PostgreSQL, strict mypy and Ruff. Alembic upgrade, downgrade, re-upgrade and model comparison passed.
- Docker Compose was configured but could not be executed in the workspace.
- Picking strategy and rule settings are persisted for subsequent execution levels. Order execution, job queues, OR-Tools and PWA features are outside Level 1.
- The local deployment uses application tenant scoping and database integrity constraints. Database row-level security, external identity, login rate limiting and operational deployment hardening remain future work.

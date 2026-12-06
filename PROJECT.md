# PickPlot WMS

## Level 3 — Order ingestion and picking queue

Python 3.12, FastAPI, async SQLAlchemy 2.0, Alembic, PostgreSQL, Redis and Docker Compose. Level 3 applies migration 0003 to the existing WMS database and retains Level 2 layouts.

### Decisions

- Domain tables cover Tenant, Warehouse, Zone, Location, SKU, Inventory, Order, OrderLine, Task, Worker and AuditLog.
- Tenant IDs and warehouse IDs are enforced on related records with composite foreign keys. Repositories also scope queries using the tenant derived from the authenticated worker.
- Worker passwords use Argon2id. JWTs expire after 15 minutes. The API checks issuer, audience, time claims and signature, then reloads the worker's current role and active status from PostgreSQL.
- Admin, Supervisor and Picker can read their tenant's warehouse configuration. Admin and Supervisor can register locations. Location creation and its audit entry share a transaction.
- Each warehouse stores layout, naming format, picking strategy and business rules as data. Location patterns use uppercase literals, `{L:n}` for letters and `{D:n}` for digits. For instance, `C-{L:1}-{D:2}` accepts `C-A-09`.
- Alembic revision 0002 adds a nullable graph and revision number. Existing warehouses start at revision 0 with no saved graph.
- A NetworkX directed graph uses configured traversal costs. Same-floor aisles can be one-way. Stairs and lifts connect aligned points on different floors. Blocked rectangles remove touching nodes and crossing edges on that floor.
- A mapped pick location must refer to a registered location and be reachable from the entry. Dead ends and blocked edges are warnings unless a mapped location becomes unreachable.
- Graph drafts and imports preserve inventory location coordinates. Zone and rack rectangles annotate the canvas. Blocked areas affect traversal.
- Layout saves check the revision, validate the draft, preserve existing location codes, and write an audit event in the same transaction. The naming builder supports zone, aisle, bay and level tokens with optional numeric padding, alongside Level 1 patterns.

- JSON and multipart CSV share a validated ingestion pipeline. A per-tenant, per-warehouse receipt stores the keyed request hash and response in the same transaction as orders, inventory reservations and task groups.
- Allocation locks matching inventory rows in stable order with `SELECT … FOR UPDATE`, then increments reservations by pick location. Short stock rolls back the entire ingestion request.
- Discrete picking creates one claimable group per order. Batch picking groups orders within one ingestion using the warehouse's order and optional cart capacity limits. Both preserve each order line's allocation.
- Claiming locks an available group and its queued task rows with `FOR UPDATE SKIP LOCKED`. An entire group is assigned to one picker in one transaction.
- Migration 0003 preserves existing assigned tasks and places legacy unassigned queued tasks into individual claimable groups.

### File tree

- `app/api/`, `app/services/`, `app/repositories/` — HTTP endpoints, business rules and scoped SQL
- `app/models/`, `app/schemas/` — SQLAlchemy models and Pydantic API schemas
- `app/main.py`, `app/db.py`, `app/templates/`, `app/static/` — application, layout canvas and import examples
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

### Layout workflow

Open http://127.0.0.1:8000/layout-editor. Sign in as an Admin or Supervisor and select a warehouse. For an immediate example, select the `ecom` tenant and import either example file in the editor. Canvas edits snap to the selected grid. Move aisle points to reposition their connections. Use **Connect points** to set cost, direction and floor transitions, then **Validate** and **Save layout**.

JSON imports use the GraphLayout schema in the API docs. The CSV header includes `type` and columns from the downloadable example. Include one `layout` row (entry and grid), `node` rows (ID, x, y, floor, optional registered location code), `edge` rows (source, target, bidirectional, kind and cost), and optional `area` rows (ID, kind, label, floor, x, y, width and height). Imports create drafts for review. To reload a newer revision after a conflict, use **Reload saved layout**.

### Order ingestion and picking

Use `/docs` with a seeded Admin or Supervisor JWT. All paths below are relative to `/api/v1/warehouses/{warehouse_id}`.

| Method and path | Input |
| --- | --- |
| PUT `/picking-configuration` | `{"strategy":"discrete"}` or `{"strategy":"batch","max_orders_per_batch":2,"cart_capacity_units":12}` |
| POST `/orders/webhook` | `{"orders":[{"external_ref":"DEMO-002","lines":[{"sku":"USB-C","quantity":2}]}]}` |
| POST `/orders/csv` | Multipart field `file` with columns `external_ref,sku,quantity` |
| POST `/tasks/claim` | Picker JWT. Returns the group and all its assigned tasks, or 204 when no group is currently available. |

Send a unique `Idempotency-Key` on each new ingestion. A successful replay returns the original response. Reusing a committed key with different order data returns 409. The e-commerce SKU is `USB-C`, retail is `MUG-12`, and cold-chain is `FZ-PEAS`. The cold-chain seed uses zone picking. Switch it to discrete or batch before ingesting at Level 3.

### Test

```sh
docker compose --profile test run --rm --build test
python -m pip install -r requirements-dev.txt
ruff check .
mypy
```

For a local non-Docker test run, set `DATABASE_URL` to a disposable PostgreSQL server with a role that can create databases, set `PICKPLOT_RUN_DB_TESTS=1`, and run `pytest -q`.

### Status and known issues

- PostgreSQL coverage includes concurrent stock allocation, idempotent replays, CSV batch grouping, and exactly 100 simultaneous successful claims with no duplicate task IDs. A separately locked group was skipped and became claimable after release.
- Migration 0003 was checked against populated Level 2 data. Ruff, strict mypy and all 13 pytest tests passed.
- Docker Compose remains unverified on a Docker host. Reservations and claims remain recorded after a client disconnects. Task completion, stock release, claim recovery, routing optimization, and execution PWA are later levels.
- Batch groups are formed within each ingestion request. Combining orders from separate requests, worker-level login rate limits, and database row-level security remain future work.

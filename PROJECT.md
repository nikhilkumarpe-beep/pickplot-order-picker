# PickPlot WMS

## Level 4 — Directed routing and Redis distance cache

Python 3.12, FastAPI, async SQLAlchemy 2.0, Alembic, PostgreSQL, Redis and Docker Compose. The routing module uses the saved Level 2 graph and Level 3 pick groups. Level 4 requires no schema change.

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

- Dijkstra precomputes directed distances among the entry and mapped pick locations. Redis keys include tenant, warehouse and layout revision. A missing or unavailable cache triggers a rebuild, and cached matrices expire after one hour.
- S-shape alternates aisle direction, and largest gap orders picks from either end on two-way aisles. Both honor one-way aisle orientation. OR-Tools starts from the cheaper feasible heuristic and searches for 100 ms. The response names the solver used.
- Each distinct pick location appears once in the service order. The walking path includes intermediate nodes and can revisit an aisle when the graph requires it.

### File tree

- `app/api/`, `app/services/`, `app/repositories/` — HTTP endpoints, business rules and scoped SQL
- `app/models/`, `app/schemas/` — SQLAlchemy models and Pydantic API schemas
- `app/main.py`, `app/db.py`, `app/templates/`, `app/static/` — application, layout canvas and import examples
- `app/seed.py`, `scripts/benchmark_routing.py` — demo data and repeatable routing benchmark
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

### Routing and benchmark

The `ecom` editor example maps the seeded pick location. Prewarm with `POST /api/v1/warehouses/{id}/routing/matrix`. Send `{"locations":["C-A-01","C-B-01"],"algorithm":"ortools","return_to_entry":true}` to `POST /api/v1/warehouses/{id}/routing/plan` as Admin or Supervisor. The options also accept `s_shape`, `largest_gap`, and `aisle_axis` (`x` groups vertical aisles, `y` groups horizontal ones). Use `POST /api/v1/warehouses/{id}/pick-groups/{group_id}/route` with the routing options for an assigned group. Pickers may route their own assignments.

```sh
python -m scripts.benchmark_routing --orders 30 --lines 50 --seed 42
```

The warm-matrix benchmark uses a fixed-seed, 169-terminal mixed-direction layout. Solver p95 was 2.80 ms for S-shape, 5.84 ms for largest gap, and 111.06 ms for OR-Tools. A separate local HTTP run with PostgreSQL and Redis measured 37.96, 30.68 and 140.73 ms p95 respectively. Cold matrix prewarm took 50.09 ms for this layout.

### Test

```sh
docker compose --profile test run --rm --build test
python -m pip install -r requirements-dev.txt
ruff check .
mypy
```

For a local non-Docker test run, set `DATABASE_URL` to a disposable PostgreSQL server with a role that can create databases, set `PICKPLOT_RUN_DB_TESTS=1`, and run `pytest -q`. Set `PICKPLOT_RUN_REDIS_TESTS=1` and `REDIS_URL` to exercise real cache assertions.

### Status and known issues

- Passed 20 pytest tests, including Hypothesis route properties, one-way and blocked edges, assigned-group visibility and Redis revision keys. Ruff, strict mypy and Alembic model comparison passed.
- The 300 ms target was met for warm routes in the stated benchmark. Cold matrix cost scales with the number of mapped locations. OR-Tools uses a bounded search and does not guarantee global optimality.
- Compose remains unverified on a Docker host. Execution PWA, task completion, claim recovery, and background queue workers remain future work.

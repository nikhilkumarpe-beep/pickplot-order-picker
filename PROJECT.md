# PickPlot WMS

## Level 1 — Configurable warehouse and route previews

A Python service for configuring warehouses and previewing pick routes. The existing browser demo lives at the repository root. Run the WMS from `platform/`.

### Decisions

- FastAPI serves the JSON API and a browser configuration screen.
- PostgreSQL stores tenant keys as SHA-256 digests and warehouse configurations as validated JSONB.
- Tenant identity comes from a provisioned bearer key. Warehouse reads and writes are scoped by that tenant.
- Explicit location segments define the accepted code format. Directed weighted edges define travel.
- Each warehouse selects listed-order routing or the nearest-next heuristic and sets its stop limit and return-to-start rule.
- Dijkstra finds a shortest path for each leg. The nearest-next heuristic does not guarantee a globally optimal tour.
- A revision check prevents concurrent administrators from overwriting one another's changes.
- PostgreSQL is the source of truth. Redis is provisioned and checked by readiness for future queueing work.

### File tree

- `platform/compose.yaml`, `Dockerfile`, `requirements.txt` — runtime
- `platform/pickplot/api.py`, `index.html` — API and browser UI
- `platform/pickplot/db.py`, `schema.sql`, `__main__.py` — storage and tenant provisioning
- `platform/pickplot/domain.py` — configuration validation and weighted routing
- `platform/tests/` — routing and API regression checks

### Run

From `platform/` with Docker Compose installed:

```sh
python -c "from pathlib import Path; import secrets; Path('.env').open('x').write('POSTGRES_PASSWORD='+secrets.token_hex(24)+'\n')"
docker compose up --build -d
docker compose exec api python -m pickplot tenant "My warehouse company"
```

The first command creates `.env` once. Open http://127.0.0.1:8000 and paste the issued key into **Tenant key**. Select **Connect**, load the example or enter a configuration, then save and plan a route. Store the tenant key securely. Swagger is at `/docs` and readiness is at `/health/ready`.

### Test

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Set `PICKPLOT_TEST_URL` to a running test instance and `DATABASE_URL` to its dedicated PostgreSQL database to include API isolation checks. The integration tests provision temporary tenants and delete their records during teardown.

### Status and known issues

- Level 1 supports tenant provisioning, warehouse creation, listing, reading, updating, and route previews.
- Verified four domain tests and one API test against PostgreSQL, including tenant isolation and concurrent revisions. Docker and Redis readiness remain unverified in this workspace.
- PWA installation, offline sync, picker identities, inventory, order execution and audit trails are later levels.
- The tenant key grants tenant-wide administration. Use this build locally. Per-user access, key rotation, managed migrations and operational controls are required for production.

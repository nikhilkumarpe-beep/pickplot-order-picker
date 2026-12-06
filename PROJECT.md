# PickPlot WMS

## Level 6 — Offline picks and live updates

Python 3.12, FastAPI, async SQLAlchemy, PostgreSQL, Redis and Docker Compose. Level 6 adds offline replay and live refresh to the mobile picker.

### Decisions

- PostgreSQL constraints and scoped repositories enforce tenant and warehouse boundaries. JWTs expire after 15 minutes and the active role is checked in the database.
- Zone, rack and aisle data is configured per warehouse. Layout revisions invalidate cached directed distance matrices. Routing offers S-shape, largest-gap and OR-Tools.
- Order CSV and JSON ingestion share warehouse-scoped idempotency. Row locks protect reservations. Queued groups are claimed with `FOR UPDATE SKIP LOCKED`.
- The Jinja2 picker uses HTMX fragments and standard form submission. Its JWT cookie is HttpOnly and SameSite Strict. State-changing forms require the same origin and a session-bound form token.
- The SVG floor map marks the next pick on the planned route from the entry. If a route is unavailable, the picker can use the registered location label.
- Camera scanning uses BarcodeDetector with ZXing fallback. Bluetooth scanners use keyboard mode and an Enter suffix. Typed scans remain available. The offline queue and live refresh have a separate browser module.
- The server locks the assigned task and stock before recording a result. A complete pick needs the original SKU and exact quantity. A short pick needs a lower quantity and reason. A substitute must be approved, in available stock at the same location, and match the requested quantity.
- Each task has one durable outcome. Stock changes, reservation release and audit entry commit together. Migration 0004 adds this outcome record.
- The service worker caches the public shell. IndexedDB keeps up to 200 picks from the last loaded group for up to eight hours and stores pending or rejected scans per worker. It stores neither session tokens nor form secrets.
- The server keys receipts by tenant, worker and event ID. It applies pick side effects and writes the receipt atomically. A matching replay returns the saved response. A reused ID with different data returns HTTP 409.
- Rejected scans keep the server's inventory and assignment state. The device displays the rejection, refreshes the server assignment, and lets the picker dismiss the consumed event and re-scan.
- Redis pub/sub carries private worker refresh hints after transaction commit. WebSockets verify origin and active session. Reconnect refreshes current state because Redis events are not durable.

### File tree

- `app/api/`, `app/services/`, `app/repositories/` — endpoints, execution rules and scoped SQL
- `app/models/`, `app/schemas/` — database models and request validation
- `app/templates/picker/`, `app/static/picker*` — mobile screens, scanner, theme, offline shell and IndexedDB queue
- `app/api/picker_realtime.py`, `app/services/picker_events.py` — authenticated worker updates
- `app/seed.py`, `scripts/benchmark_routing.py` — demo seed and routing benchmark
- `migrations/`, `tests/`, `compose.yaml`, `Dockerfile` — schema, verification and local launch

### Run

From the repository root, create `.env` once, then start Compose.

```sh
python -c "import secrets; from pathlib import Path; Path('.env').open('x').write('POSTGRES_PASSWORD='+secrets.token_hex(24)+'\nJWT_SECRET='+secrets.token_hex(32)+'\n')"
docker compose up --build -d
```

Set `PICKPLOT_SEED_PASSWORD` in your terminal to a local demo password of at least 12 characters and run `docker compose exec -e PICKPLOT_SEED_PASSWORD app python -m app.seed`. Seeded tenants are `ecom`, `retail` and `coldchain`. The seed leaves existing tenants intact.

Open http://127.0.0.1:8000/picker. Sign in as `picker@example.com` in tenant `ecom` with the seeded password. The initial assignment is 3 × `USB-C` at `C-A-01`. A fresh e-commerce seed approves `USB-C-ALT` and stocks it at that location. Admins or Supervisors can set approval lists through `PUT /api/v1/warehouses/{id}/substitutions` with `{"substitutions":{"USB-C":["USB-C-ALT"]}}`.

To preview the map, use http://127.0.0.1:8000/layout-editor as the e-commerce Admin, import the supplied example and save. Use `/docs` for JWT login, order ingestion and route previews. Migration 0005 adds replay receipts and leaves existing pick outcomes in place.

Use HTTPS on phones and set `PICKPLOT_ORIGIN` to the public origin when proxying TLS. Use the browser's install or Add to Home Screen menu. Pair Bluetooth scanners at the OS level in HID keyboard mode and focus a scan input.

### Offline workflow

Open the picker online first so the service worker can install and the device can save the assigned group. While offline, enter scans and quantities for those picks. A queued scan is pending until the server confirms it. On reconnect, the picker sends queued scans when the same worker is signed in. Conflicts remain visible for review.

`POST /picker/sync` accepts `event_id`, `warehouse_id`, `task_id` and `scan`. It requires a picker cookie and the current `X-Picker-CSRF` form token. `/picker/events` is a same-origin WebSocket. The client reloads assignments after a live event or reconnect, except while a scan form is being edited.

### Test

```sh
docker compose --profile test run --rm --build test
python -m pip install -r requirements-dev.txt
ruff check .
mypy
```

For tests without Docker, set `DATABASE_URL` to a disposable PostgreSQL server with a role that can create databases, set `PICKPLOT_RUN_DB_TESTS=1`, and run `pytest -q`. Add `PICKPLOT_RUN_REDIS_TESTS=1` and `REDIS_URL` for real cache assertions.

### Status and known issues

- Verified the migration against seeded Level 5 data, 25 pytest tests with PostgreSQL and Redis, strict mypy, Ruff, and a mobile Chromium run with two offline picks and a live second tab.
- PostgreSQL tests cover concurrent duplicate submissions, stale picks and stable conflicts. Redis tests check worker-specific delivery and verify that a replay emits no duplicate refresh hint.
- The offline shell can queue saved assignments with manual input or a keyboard scanner. New claims, routing, and inventory changes require the server. Sign-out clears the visible assignment snapshot. The worker's pending scans stay on the device for a later sign-in.
- Browser-local storage assumes a trusted device. Clearing site data discards queued scans. Physical scanners, managed-device behavior, and Docker Compose remain unverified on a Docker host.

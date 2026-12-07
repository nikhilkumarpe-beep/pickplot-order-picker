# PickPlot WMS

## Level 11 — Security, verification, and delivery

Python 3.12, FastAPI, async SQLAlchemy, PostgreSQL, Redis and Docker Compose. The supervisor console brings warehouse status, pick activity, exception review, and release controls together.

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

- Warehouse-scoped supervisor updates use authenticated WebSockets and HTMX fragments. The dashboard also polls every 30 seconds so a missed Redis hint or advancing SLA clock cannot leave it stale.
- Order status derives from task progress. The rate counts lines whose allocations all have confirmations, with at least one confirmation in the past hour. Accuracy is exact confirmations divided by all confirmations in that hour.
- SLA risk counts unfinished orders due by the configured threshold. The default is 60 minutes. The JSON webhook accepts a timezone-aware `due_at` and a priority from 0 to 100.
- Groups are immediately claimable by default. Set `manual_release: true` through picking configuration to hold newly generated groups. Supervisors release selected groups together under row locks as a named wave. Claims rank released groups by the highest current order priority.
- Short and substitute outcomes enter the inbox. Acknowledgement and priority overrides are audited. Release and review operations preserve tenant and warehouse scope.

- Admin rules are warehouse-scoped JSON with typed conditions and actions. The first matching action per field wins. Zone rules restrict stock selection. Priority and same-day UTC deadlines feed the supervisor dashboard.
- Zone splits an order by its allocated locations' zones, Wave creates held groups, and Cluster gives each order a dedicated tote label within a group. Capacity checks use configured unit weight and cube. Optional sequencing puts heavy items first and fragile items last.
- Open **Picking rules** from the Admin dashboard to set SKU profiles, create rules and preview a sample without writing any data.

- Ingestion reserves exact inventory lots using FIFO or FEFO, excluding expired lots. The scanner validates assigned lots. Optional in-pick cycle counts record physical and expected quantities before stock changes.
- Configure min/max pick faces, inspect or transfer pending replenishments, adjust balances with a reason, and read movement audit and count records through the warehouse inventory endpoints in `/docs`.
- The arq worker checks replenishment every 15 minutes and computes ABC slotting daily at 02:00 UTC from 30 days of picked units. Slotting produces advice for existing locations and leaves inventory in place.

- The SimPy simulator freezes the published layout and allocated orders for a selected UTC date, then compares strategies and picker counts over 24 hours. It measures completed orders per hour, traveled meters including return legs, and misses among orders with due times within the replay day.
- Simulation runs are tenant-scoped and persisted before arq dispatch. A periodic dispatcher retries queued runs after Redis outages and reclaims expired worker leases. Simulations read snapshots and never change live stock.

- Redis enforces per-peer request and authentication budgets. The ASGI middleware applies security headers, logs JSON request summaries, and records Prometheus counters and latency. Metrics require a scraper token or a loopback connection.

### File tree

- `app/observability.py`, `tests/test_security.py`, `tests/test_browser_e2e.py`, `perf/`, `.github/workflows/wms.yml` — security, load and delivery checks
- `app/api/`, `app/services/`, `app/repositories/` — endpoints, execution rules and scoped SQL
- `app/models/`, `app/schemas/` — database models and request validation
- `app/templates/picker/`, `app/static/picker*` — mobile screens, scanner, theme, offline shell and IndexedDB queue
- `app/api/simulation.py`, `app/services/simulator.py`, `app/templates/supervisor/simulation*.html` — persisted replay and Chart.js comparisons
- `app/api/inventory_control.py`, `app/jobs.py`, `app/services/slotting.py` — inventory operations and scheduled work
- `app/api/rules.py`, `app/schemas/rules.py`, `app/services/rules.py` — typed rule builder and evaluation
- `app/api/supervisor.py`, `app/repositories/supervisor.py`, `app/services/supervisor.py` — dashboard queries, access and operator actions
- `app/templates/supervisor/`, `app/static/supervisor.*` — Chart.js and live dashboard
- `app/api/picker_realtime.py`, `app/services/picker_events.py` — authenticated worker updates
- `app/seed.py`, `scripts/benchmark_routing.py` — demo seed and routing benchmark
- `migrations/`, `tests/`, `compose.yaml`, `Dockerfile` — schema, verification and local launch

### Run

On Windows, see the README quick start. `Start-PickPlot.ps1` creates local settings and waits for the app to respond. The optional `-Port` argument changes the local browser address. For manual setup, create `.env` once in the repository root, then start Compose.

```sh
python -c "import secrets; from pathlib import Path; Path('.env').open('x').write('POSTGRES_PASSWORD='+secrets.token_hex(24)+'\nJWT_SECRET='+secrets.token_hex(32)+'\n')"
docker compose up --build -d
```

Set `PICKPLOT_SEED_PASSWORD` in your terminal to a local demo password of at least 12 characters and run `docker compose exec -e PICKPLOT_SEED_PASSWORD app python -m app.seed`. Seeded tenants are `ecom`, `retail` and `coldchain`. The seed leaves existing tenants intact.

Open http://127.0.0.1:8000/picker. Sign in as `picker@example.com` in tenant `ecom` with the seeded password. The initial assignment is 3 × `USB-C` at `C-A-01`. A fresh e-commerce seed approves `USB-C-ALT` and stocks it at that location. Admins or Supervisors can set approval lists through `PUT /api/v1/warehouses/{id}/substitutions` with `{"substitutions":{"USB-C":["USB-C-ALT"]}}`.

To preview the map, use http://127.0.0.1:8000/layout-editor as the e-commerce Admin, import the supplied example and save. Use `/docs` for JWT login, order ingestion and route previews. Migration 0005 adds replay receipts and leaves existing pick outcomes in place.

Use HTTPS on phones and set `PICKPLOT_ORIGIN` to the public origin when proxying TLS. Use the browser's install or Add to Home Screen menu. Pair Bluetooth scanners at the OS level in HID keyboard mode and focus a scan input.

### Supervisor walkthrough

Open http://127.0.0.1:8000/supervisor and sign in as `supervisor@example.com` with a seeded tenant and password. Open another tab at `/picker` as the picker and confirm the seeded assignment to see rate, scan position, and activity change. A short pick appears in the exceptions inbox.

To demo a release, use the Admin or Supervisor bearer token in `/docs` to set a warehouse's picking configuration to `{"strategy":"discrete","manual_release":true,"sla_risk_minutes":60}`. Ingest orders with distinct references, select their held groups on the dashboard, and enter a wave name. The picker can then claim that work. Migration 0006 adds wave, priority, SLA, and review data while leaving existing groups claimable.

### Inventory and simulation

Use the inventory endpoints under the selected warehouse in `/docs` for lot receiving, audited adjustments, replenishment, and cycle-count review. The picker prompts for lots and the configured cycle count. A discrepancy records the count but requires a separate inventory adjustment.

For a simulation, publish the layout first. The Parcel cage demo can use the included `app/static/layout-example.json`. Keep the Compose `worker` running, open **Simulator**, and choose the UTC date on which the warehouse received its allocated orders. Compare two scenarios in the browser or submit up to five through the API. Adjust meters per coordinate to the layout scale.

### Practice pick

The home and picker sign-in pages link to `app/static/practice.html`. Select **Show me the way** to replay the walk from the entrance to the packing area, with written directions and a reduced-motion option. The Parcel cage demo also has a live map, including for existing untouched demo warehouses after migration 0010. It also opens directly from the extracted project, uses no account or server, and leaves real orders unchanged. Windows users can double-click `Open-PickPlot.cmd` to start the full app and opt in to sample account setup.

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

For integration tests without Docker, start disposable PostgreSQL and Redis. Set `DATABASE_URL` to a role that can create databases, set `REDIS_URL`, `PICKPLOT_RUN_DB_TESTS=1` and `PICKPLOT_RUN_REDIS_TESTS=1`, then run `pytest -q`.

- Updated the picker and team screens with plain-language controls, colour-coded statuses, search, and a same-size team comparison shortcut.

### Status and known issues

- Level 11 verified 36 PostgreSQL/Redis tests, Python Playwright picker-to-dashboard E2E, Ruff, strict mypy, and the runtime dependency audit. The read-only Locust smoke run had 47 requests and zero failures. Local Docker builds remain unverified.
- Verified the Level 9 to 10 migration with seeded data, all 33 PostgreSQL and Redis tests, Ruff and strict mypy. Chromium verified rule preview and three charts from a replay processed by a separate arq worker.
- Level 9 was verified with 31 PostgreSQL and Redis tests, including lot selection, cycle counts, replenishment, and inventory audit.
- Simulations compare allocated demand and assume uniform walking and pick speeds. They do not model stock contention, shift breaks, equipment failures, or labor sharing across warehouses. Old order timestamps are backfilled from the earliest linked pick group when available.
- Verified migration from seeded Level 6 data, all 27 PostgreSQL and Redis tests, Ruff, strict mypy, and Chromium chart rendering, live order refresh, priority override, and wave release.
- Live picker positions report the last confirmed scan in this warehouse. The aisle heatmap measures scan activity over 15 minutes and assigns activity to an incident aisle segment. Locations without a mapped segment appear by location code. This is a congestion proxy.
- PostgreSQL tests cover concurrent duplicate submissions, stale picks and stable conflicts. Redis tests check worker-specific delivery and verify that a replay emits no duplicate refresh hint.
- The offline shell can queue saved assignments with manual input or a keyboard scanner. New claims, routing, and inventory changes require the server. Sign-out clears the visible assignment snapshot. The worker's pending scans stay on the device for a later sign-in.
- Browser-local storage assumes a trusted device. Clearing site data discards queued scans. Physical scanners, managed-device behavior, and Docker Compose remain unverified on a Docker host.

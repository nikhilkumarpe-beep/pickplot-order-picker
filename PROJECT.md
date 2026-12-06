# PickPlot WMS

## Level 5 — Mobile picker PWA

Python 3.12, FastAPI, async SQLAlchemy, PostgreSQL, Redis and Docker Compose. Level 5 builds on the configured warehouse layout, picking queue and routing engine.

### Decisions

- PostgreSQL constraints and scoped repositories enforce tenant and warehouse boundaries. JWTs expire after 15 minutes and the active role is checked in the database.
- Zone, rack and aisle data is configured per warehouse. Layout revisions invalidate cached directed distance matrices. Routing offers S-shape, largest-gap and OR-Tools.
- Order CSV and JSON ingestion share warehouse-scoped idempotency. Row locks protect reservations. Queued groups are claimed with `FOR UPDATE SKIP LOCKED`.
- The Jinja2 picker uses HTMX fragments and standard form submission. Its JWT cookie is HttpOnly and SameSite Strict. State-changing forms require the same origin and a session-bound form token.
- The SVG floor map marks the next pick on the planned route from the entry. If a route is unavailable, the picker can use the registered location label.
- Camera scanning uses BarcodeDetector with ZXing fallback. Bluetooth scanners use keyboard mode and an Enter suffix. Typed scans remain available. The picker and service worker contain 160 lines of custom JavaScript.
- The server locks the assigned task and stock before recording a result. A complete pick needs the original SKU and exact quantity. A short pick needs a lower quantity and reason. A substitute must be approved, in available stock at the same location, and match the requested quantity.
- Each task has one durable outcome. Stock changes, reservation release and audit entry commit together. Migration 0004 adds this outcome record.
- The service worker caches only the public UI shell. Fetching assignments and changing inventory require connectivity.

### File tree

- `app/api/`, `app/services/`, `app/repositories/` — endpoints, execution rules and scoped SQL
- `app/models/`, `app/schemas/` — database models and request validation
- `app/templates/picker/`, `app/static/picker*` — mobile screens, scanner, theme, icons and offline shell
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

To preview the map, use http://127.0.0.1:8000/layout-editor as the e-commerce Admin, import the supplied example and save. Use `/docs` for JWT login, order ingestion and route previews. Existing Level 4 samples still work after migration.

Use HTTPS on phones and set `PICKPLOT_ORIGIN` to the public origin when proxying TLS. Use the browser's install or Add to Home Screen menu. Pair Bluetooth scanners at the OS level in HID keyboard mode and focus a scan input.

### Test

```sh
docker compose --profile test run --rm --build test
python -m pip install -r requirements-dev.txt
ruff check .
mypy
```

For tests without Docker, set `DATABASE_URL` to a disposable PostgreSQL server with a role that can create databases, set `PICKPLOT_RUN_DB_TESTS=1`, and run `pytest -q`. Add `PICKPLOT_RUN_REDIS_TESTS=1` and `REDIS_URL` for real cache assertions.

### Status and known issues

- All 22 pytest tests passed. Tested wrong scans, exact quantities, duplicate confirmation, short picks, substitutions, stock accounting and CSRF. Migration 0004 was tested against populated Level 4 data. Ruff and strict mypy passed.
- Mobile Chromium verified HTMX, ZXing QR decoding from a simulated camera stream, scanner-style keyboard input, dark mode and the offline shell.
- Physical camera and Bluetooth devices and Docker Compose remain unverified. HTMX and the ZXing fallback use pinned CDN assets. Normal forms remain available if HTMX cannot load.
- Short picks record the discrepancy and release the remaining reservation. Automatic shortage reassignment, fulfillment and job workers remain future levels.

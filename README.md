# PickPlot WMS

[![WMS CI](https://github.com/nikhilkumarpe-beep/pickplot-order-picker/actions/workflows/wms.yml/badge.svg?branch=main)](https://github.com/nikhilkumarpe-beep/pickplot-order-picker/actions/workflows/wms.yml)

PickPlot is a multi-tenant warehouse order-picking platform. Warehouse operators configure locations and routing, ingest orders, release work, and monitor picking. The installable mobile picker supports barcode scanning and stores scans locally during connectivity loss.

| Mobile picker | Supervisor dashboard |
| --- | --- |
| ![Mobile picker showing a scan form for three USB-C cables](docs/screenshots/picker.webp) | ![Supervisor dashboard after a completed pick with order status, SLA risk, and picker location](docs/screenshots/supervisor.webp) |

![Picking-plan comparison with charts for orders per hour, distance walked, and late orders](docs/screenshots/simulator.webp)

## Architecture

```mermaid
flowchart TD
    Picker["Picker PWA and IndexedDB"] --> API["FastAPI and Jinja2"]
    Supervisor["Supervisor and Admin console"] --> API
    API --> DB["PostgreSQL"]
    API --> Redis["Redis"]
    Redis --> Worker["arq worker"]
    Worker --> DB
    API --> Metrics["Prometheus scrape endpoint"]
```

PostgreSQL holds tenant-scoped stock, reservations, orders, audit history and simulation snapshots. Redis supports rate limiting, routing cache, WebSocket notifications and arq jobs. The worker runs replenishment planning, slotting recommendations and SimPy replays.

## Try a pick

Open `app/static/practice.html` from the extracted project and follow the three steps in your browser. It uses sample data and works without Docker or a login. The map shows the walk from the entrance to the packing area. `C-A-01` is the label on the sample shelf. The same route appears on the first assigned pick in the full Parcel cage demo.

## Run locally

### Windows quick start

1. Open Docker Desktop and wait for it to finish starting.
2. In the extracted PickPlot folder, double-click **Open-PickPlot.cmd**. Choose **Y** to create sample accounts and an order, or press Enter to open the app directly.

You can also launch it from PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start-PickPlot.ps1
```

The script creates the local settings on first use, starts the app, and opens the browser after the app is ready. If another app uses port 8000, add `-Port 8010` to the command.

If the app still does not open, run `docker compose ps -a` and `docker compose logs --tail 60 app migrate` in the same project folder. The `migrate` service normally exits after setting up the database. The `app` service should keep running.

### Manual setup

Requires Python 3.12 and Docker Compose.

```sh
git clone https://github.com/nikhilkumarpe-beep/pickplot-order-picker.git
cd pickplot-order-picker
python -c "import secrets; from pathlib import Path; Path('.env').open('x').write('POSTGRES_PASSWORD='+secrets.token_hex(24)+'\nJWT_SECRET='+secrets.token_hex(32)+'\n')"
docker compose up --build -d
```

Set `PICKPLOT_SEED_PASSWORD` to a local demo password of at least 12 characters before seeding. Pass it into the container with `docker compose exec -e PICKPLOT_SEED_PASSWORD app python -m app.seed`.

| Screen | Local URL | Demo account in tenant `ecom` |
| --- | --- | --- |
| Picker | [Open picker](http://127.0.0.1:8000/picker) | `picker@example.com` |
| Supervisor | [Open dashboard](http://127.0.0.1:8000/supervisor) | `supervisor@example.com` |
| Rules and simulation | Dashboard navigation | `admin@example.com` for rules |
| API and inventory | [Open OpenAPI](http://127.0.0.1:8000/docs) | Bearer token from `POST /api/v1/auth/token` |

[PROJECT.md](PROJECT.md) covers offline picking, warehouse layout, waves, stock controls and the simulator. The original BFS visualizer remains available by opening [index.html](index.html).

## Testing and releases

```sh
docker compose --profile test run --rm --build test
python -m pip install -r requirements-dev.txt
ruff check .
mypy
pip-audit -r requirements.txt
```

On a freshly seeded disposable instance, install Chromium with `python -m playwright install chromium`. Set `PICKPLOT_E2E_URL` and `PICKPLOT_SEED_PASSWORD`, then run `pytest -q tests/test_browser_e2e.py`.

For a read-only load smoke test, install `perf/requirements.txt`, set the seed password in the environment, then run:

```sh
locust -f perf/locustfile.py --headless -u 4 -r 2 -t 30s --host http://127.0.0.1:8000
```

GitHub Actions runs linting, strict typing, dependency audit, PostgreSQL and Redis tests, browser E2E and an image build. A `v*` tag publishes an image to GHCR after verification.

## Security and operations

- Redis sets per-peer budgets of 15 sign-in attempts, 600 writes, 1,200 reads and 60 WebSocket handshakes per minute. The application uses the server-provided peer address. Configure the ASGI server to trust forwarded addresses only from your reverse proxy.
- Structured JSON request logs include generated request IDs, route templates, status and latency. Prometheus metrics use bounded labels. `/metrics` is loopback-only by default. For a separate scraper, configure `PICKPLOT_METRICS_TOKEN` and use its bearer token.
- Security coverage includes tenant isolation, role checks, cookie and origin checks, and OWASP-aligned response-header assertions. Use HTTPS and set `PICKPLOT_ORIGIN` for proxied TLS. See the [OWASP Secure Headers Project](https://owasp.org/projects/secure-headers-project).

### Supervisor handover

On the supervisor dashboard, combine the order search and status with **Deadline** to isolate open orders due soon, overdue, or missing a due date. **Export matches** downloads only matching rows currently loaded in the panel as CSV. Deadline flags reflect the last dashboard refresh. With Playwright and Chromium installed, run `python tests/check_deadlines.py` for an isolated panel check.

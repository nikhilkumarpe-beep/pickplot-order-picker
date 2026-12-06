from dataclasses import dataclass
from itertools import product
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.demo.parcel_cage import parcel_cage_v1
from app.models import (
    SKU,
    AuditLog,
    Inventory,
    Location,
    Order,
    OrderLine,
    Role,
    Task,
    Tenant,
    Warehouse,
    Worker,
    Zone,
)
from app.services.auth import hash_password
from app.services.naming import location_rule


@dataclass(frozen=True)
class Site:
    slug: str
    name: str
    code: str
    pattern: str
    strategy: str
    layout: dict[str, object]
    rules: dict[str, object]
    zones: dict[str, tuple[tuple[str, int, int, int], ...]]
    sku: str
    product: str
    substitute: tuple[str, str] | None = None


SITES = (
    Site(
        "ecom",
        "Parcel cage",
        "CAGE",
        "C-{L:1}-{D:2}",
        "discrete",
        {
            "kind": "cage",
            "width_m": 8,
            "length_m": 6,
            "staging": [0, 0],
            "entry": [0, 1],
        },
        {
            "max_order_lines": 8,
            "scan_required": True,
            "substitutions": {"USB-C": ["USB-C-ALT"]},
        },
        {
            "PACK": (("C-A-01", 1, 1, 0), ("C-A-02", 1, 3, 0)),
            "SHELF": (("C-B-01", 3, 4, 1), ("C-B-02", 5, 4, 1)),
        },
        "USB-C",
        "USB-C cable",
        ("USB-C-ALT", "Alternate USB-C cable"),
    ),
    Site(
        "retail",
        "Regional retail DC",
        "RDC",
        "R-{D:2}-{D:3}-{D:1}",
        "batch",
        {
            "kind": "parallel_aisles",
            "width_m": 160,
            "length_m": 220,
            "cross_aisles_m": [0, 110, 220],
        },
        {"max_orders_per_batch": 24, "cart_capacity_units": 120, "scan_required": True},
        {
            f"AREA-{area}": tuple(
                (f"R-{aisle:02d}-{bay:03d}-{level}", aisle * 8, bay * 10, level)
                for aisle, bay, level in product(
                    range(start, start + 4), range(1, 13), range(3)
                )
            )
            for area, start in (("N", 1), ("S", 9))
        },
        "MUG-12",
        "Ceramic mug case",
    ),
    Site(
        "coldchain",
        "Cold-chain facility",
        "COLD",
        "{L:2}-{D:3}-{L:1}",
        "zone",
        {
            "kind": "temperature_chambers",
            "width_m": 46,
            "length_m": 34,
            "airlock": [2, 2],
        },
        {
            "temperature_zones_c": {"FROZEN": -18, "CHILLED": 4},
            "max_exposure_seconds": 300,
            "scan_required": True,
            "require_lot_scan": True,
        },
        {
            "FROZEN": tuple((f"FZ-{bay:03d}-A", 4, bay * 3, 0) for bay in range(1, 9)),
            "CHILLED": tuple(
                (f"CH-{bay:03d}-B", 16, bay * 3, 1) for bay in range(1, 9)
            ),
        },
        "FZ-PEAS",
        "Frozen peas",
    ),
)


async def add_site(session: AsyncSession, site: Site, password_hash: str) -> None:
    tenant = Tenant(slug=site.slug, name=site.name)
    session.add(tenant)
    await session.flush()
    tenant_id: UUID = tenant.id
    demo_layout = parcel_cage_v1() if site.slug == "ecom" else None
    warehouse = Warehouse(
        tenant_id=tenant_id,
        code=site.code,
        name=site.name,
        location_pattern=site.pattern,
        layout=site.layout,
        layout_graph=demo_layout.model_dump(mode="json") if demo_layout else None,
        layout_revision=1 if demo_layout else 0,
        picking_strategy=site.strategy,
        rules=site.rules,
    )
    workers = [
        Worker(
            tenant_id=tenant_id,
            email=f"{role.value}@example.com",
            display_name=role.value.title(),
            role=role,
            password_hash=password_hash,
        )
        for role in Role
    ]
    sku = SKU(tenant_id=tenant_id, code=site.sku, name=site.product)
    session.add_all([warehouse, sku, *workers])
    await session.flush()
    format_rule = location_rule(site.pattern)
    locations = []
    for zone_code, cells in site.zones.items():
        zone = Zone(
            tenant_id=tenant_id,
            warehouse_id=warehouse.id,
            code=zone_code,
            name="Packing area"
            if site.slug == "ecom" and zone_code == "PACK"
            else zone_code.title(),
        )
        session.add(zone)
        await session.flush()
        for code, x, y, level in cells:
            if not format_rule.fullmatch(code):
                raise ValueError(
                    f"Seed location {code} does not match the configured pattern."
                )
            locations.append(
                Location(
                    tenant_id=tenant_id,
                    warehouse_id=warehouse.id,
                    zone_id=zone.id,
                    code=code,
                    x=x,
                    y=y,
                    level=level,
                )
            )
    session.add_all(locations)
    order = Order(
        tenant_id=tenant_id,
        warehouse_id=warehouse.id,
        external_ref=f"{site.code}-DEMO-001",
    )
    session.add(order)
    await session.flush()
    line = OrderLine(
        tenant_id=tenant_id,
        warehouse_id=warehouse.id,
        order_id=order.id,
        sku_id=sku.id,
        quantity=3,
    )
    session.add_all(
        [
            line,
            Inventory(
                tenant_id=tenant_id,
                location_id=locations[0].id,
                sku_id=sku.id,
                on_hand=100,
                reserved=3,
            ),
        ]
    )
    await session.flush()
    if site.substitute is not None:
        alt_code, alt_label = site.substitute
        alternative = SKU(tenant_id=tenant_id, code=alt_code, name=alt_label)
        session.add(alternative)
        await session.flush()
        session.add(
            Inventory(
                tenant_id=tenant_id,
                location_id=locations[0].id,
                sku_id=alternative.id,
                on_hand=15,
                reserved=0,
            )
        )
    picker = next(worker for worker in workers if worker.role == Role.PICKER)
    session.add_all(
        [
            Task(
                tenant_id=tenant_id,
                warehouse_id=warehouse.id,
                order_line_id=line.id,
                location_id=locations[0].id,
                worker_id=picker.id,
                quantity=3,
                status="assigned",
            ),
            AuditLog(
                tenant_id=tenant_id,
                worker_id=None,
                action="warehouse.seeded",
                entity_type="warehouse",
                entity_id=warehouse.id,
                details={"scenario": site.slug},
            ),
        ]
    )


async def seed(session: AsyncSession, password: str) -> list[str]:
    if not 12 <= len(password) <= 256:
        raise ValueError(
            "PICKPLOT_SEED_PASSWORD must have between 12 and 256 characters."
        )
    password_hash = hash_password(password)
    await session.execute(text("SELECT pg_advisory_xact_lock(18451170)"))
    existing = set(
        await session.scalars(
            select(Tenant.slug).where(Tenant.slug.in_([site.slug for site in SITES]))
        )
    )
    created = []
    for site in SITES:
        if site.slug not in existing:
            await add_site(session, site, password_hash)
            created.append(site.slug)
    return created

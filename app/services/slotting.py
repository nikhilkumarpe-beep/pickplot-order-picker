from datetime import UTC, datetime, timedelta
from uuid import UUID

import networkx as nx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SKU, PickOutcome, SlottingSnapshot
from app.repositories.inventory_control import InventoryRepository
from app.schemas.graph import GraphLayout
from app.services.picking import PickingService
from app.services.routing_graph import compile_layout


def classify(velocity: list[tuple[str, int]]) -> list[dict[str, object]]:
    ordered = sorted(
        ((sku, units) for sku, units in velocity if units > 0),
        key=lambda row: (-row[1], row[0]),
    )
    total = sum(units for _, units in ordered)
    consumed = 0
    results: list[dict[str, object]] = []
    for code, quantity in ordered:
        ratio = consumed / total
        band = "A" if ratio < 0.8 else "B" if ratio < 0.95 else "C"
        results.append(
            {
                "sku": code,
                "units": quantity,
                "class": band,
                "placement": {"A": "near_entry", "B": "mid_aisle", "C": "reserve"}[
                    band
                ],
            }
        )
        consumed += quantity
    return results


async def recommend(session: AsyncSession, tenant: UUID, warehouse: UUID) -> None:
    repo = InventoryRepository(session, tenant, warehouse)
    site = await PickingService(repo).warehouse()
    now = datetime.now(UTC)
    rows = await session.execute(
        select(SKU.code, func.sum(PickOutcome.quantity))
        .join(
            SKU,
            (SKU.tenant_id == PickOutcome.tenant_id) & (SKU.id == PickOutcome.sku_id),
        )
        .where(
            PickOutcome.tenant_id == tenant,
            PickOutcome.warehouse_id == warehouse,
            PickOutcome.created_at >= now - timedelta(days=30),
        )
        .group_by(SKU.code)
    )
    recommendations = classify([(code, units) for code, units in rows.tuples()])
    if site.layout_graph and recommendations:
        layout = compile_layout(GraphLayout.model_validate(site.layout_graph))
        distances = nx.single_source_dijkstra_path_length(
            layout.network, layout.entry, weight="weight"
        )
        known: dict[str, list[tuple[float, str]]] = {}
        for _, code, sku in await repo.stock():
            node = layout.codes.get(code)
            if node is not None and node in distances:
                known.setdefault(sku, []).append((float(distances[node]), code))
        for item in recommendations:
            candidates = sorted(set(known.get(str(item["sku"]), [])))
            if candidates:
                rank = (
                    0
                    if item["class"] == "A"
                    else len(candidates) // 2
                    if item["class"] == "B"
                    else -1
                )
                item["suggested_existing_location"] = candidates[rank][1]
    statement = insert(SlottingSnapshot).values(
        tenant_id=tenant,
        warehouse_id=warehouse,
        generated_at=now,
        recommendations=recommendations,
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["tenant_id", "warehouse_id"],
            set_={
                "generated_at": statement.excluded.generated_at,
                "recommendations": statement.excluded.recommendations,
            },
        )
    )

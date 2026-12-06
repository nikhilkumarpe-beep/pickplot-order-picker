import hashlib
import json

from app.repositories.sync import SyncRepository
from app.schemas.execution import SyncEvent, SyncResult
from app.services.errors import Conflict, InvalidConfiguration, MissingResource
from app.services.execution import ExecutionService


async def reconcile(
    receipts: SyncRepository, execution: ExecutionService, event: SyncEvent
) -> tuple[SyncResult, bool]:
    payload = event.model_dump(
        mode="json",
        exclude={
            "scan": {
                field
                for field in ("lot", "counted")
                if getattr(event.scan, field) is None
            }
        },
    )
    normalized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    checksum = hashlib.sha256(normalized.encode()).hexdigest()
    receipt, fresh = await receipts.start(event.event_id, checksum)
    if not fresh:
        if receipt.checksum != checksum:
            raise Conflict("This scan ID was already submitted with different data.")
        if receipt.result is None:
            raise Conflict("This scan ID has no completed receipt.")
        return SyncResult.model_validate(receipt.result), False
    try:
        # Preserve the receipt if a stale scan loses while rolling back any pick writes.
        async with receipts.session.begin_nested():
            outcome = await execution.confirm(event.task_id, event.scan)
            await receipts.session.flush()
        result = SyncResult(
            event_id=event.event_id,
            status="applied",
            outcome=outcome,
            detail=f"Recorded {outcome.mode}: {outcome.quantity} × {outcome.item}.",
        )
    except (Conflict, InvalidConfiguration, MissingResource) as error:
        result = SyncResult(
            event_id=event.event_id, status="conflict", detail=str(error)
        )
    receipt.result = result.model_dump(mode="json")
    return result, True

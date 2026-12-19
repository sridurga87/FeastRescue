"""Retry-safe export of committed SQLite delivery audit events to DynamoDB Local.

SQLite remains authoritative. This is an explicit, repeatable audit export,
not a distributed transaction, live dispatch or synchronization of inventory.
"""
import re
from datetime import datetime

EVENT_TYPES = {"RESERVED", "PICKED_UP", "DELIVERED", "CANCELLED"}


def build_delivery_event(row, workspace, sandbox_id=None):
    if workspace not in ("Live database", "Delivery sandbox"):
        raise ValueError("Only current delivery workspaces can export events.")
    if workspace == "Delivery sandbox":
        if not isinstance(sandbox_id, str) or not re.fullmatch(r"[0-9a-f]{32}", sandbox_id):
            raise ValueError("A valid sandbox ID is required.")
    elif sandbox_id is not None:
        raise ValueError("Live events cannot carry a sandbox ID.")
    event_id = row["event_id"]
    assignment_id = row["assignment_id"]
    event_type = row["event_type"]
    created_at = row["created_at"]
    if not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{32}", event_id):
        raise ValueError("Invalid local event ID.")
    match = re.fullmatch(r"(.+)-A[0-9]{3,}", assignment_id)
    if not match or event_type not in EVENT_TYPES:
        raise ValueError("Invalid assignment or delivery event type.")
    stamp = datetime.fromisoformat(created_at)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Audit timestamps must include a timezone.")
    simulated = workspace == "Delivery sandbox"
    return {
        "event_id": "DELIVERY-" + event_id,
        "event_type": "DELIVERY_" + event_type,
        "description": ("Simulated" if simulated else "Recorded") + " delivery: " + event_type,
        "plan_id": match.group(1),
        "created_at": created_at,
        "source": "FeastRescue SQLite audit",
        "details": {
            "local_event_id": event_id,
            "assignment_id": assignment_id,
            "workspace": workspace,
            "sandbox_id": sandbox_id or "",
            "simulated": simulated,
        },
    }


def sync_delivery_events(events, workspace, sandbox_id=None, *, table=None):
    """Export immutable events. Duplicate keys are accepted only if data match.

    Report confirmed writes, matching existing records and unconfirmed events.
    A partially successful batch can be retried safely without deletion.
    """
    rows = events.to_dict("records") if hasattr(events, "to_dict") else list(events)
    payloads = [build_delivery_event(row, workspace, sandbox_id) for row in rows]
    result = {"total": len(payloads), "inserted": 0, "already_synced": 0, "failed": []}
    if not payloads:
        return result
    if table is None:
        from src.aws_database import get_dynamodb, EVENTS_TABLE
        table = get_dynamodb().Table(EVENTS_TABLE)
    for event in payloads:
        try:
            table.put_item(Item=event, ConditionExpression="attribute_not_exists(event_id)")
            result["inserted"] += 1
        except Exception as error:
            code = getattr(error, "response", {}).get("Error", {}).get("Code")
            if code == "ConditionalCheckFailedException":
                try:
                    existing = table.get_item(
                        Key={"event_id": event["event_id"]}, ConsistentRead=True
                    ).get("Item")
                    if existing != event:
                        raise ValueError("Existing event differs; refusing to overwrite.")
                    result["already_synced"] += 1
                    continue
                except Exception as verification_error:
                    error = verification_error
            result["failed"].append({"event_id": event["event_id"], "reason": str(error)})
    return result

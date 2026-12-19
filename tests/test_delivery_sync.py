"""Independent audit-export tests: no user tables or network touched."""
import unittest
from copy import deepcopy
from src.delivery_sync import build_delivery_event, sync_delivery_events

SANDBOX = "a" * 32

def event(i=1, kind="RESERVED"):
    return {"event_id": f"{i:032x}", "assignment_id": "PLAN-example-A001",
            "event_type": kind, "created_at": "2026-12-18T08:17:03+00:00"}

class Duplicate(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}

class FakeTable:
    def __init__(self):
        self.items = {}
        self.fail = set()
    def put_item(self, *, Item, ConditionExpression):
        assert ConditionExpression == "attribute_not_exists(event_id)"
        key = Item["event_id"]
        if key in self.fail:
            raise RuntimeError("Offline")
        if key in self.items:
            raise Duplicate()
        self.items[key] = deepcopy(Item)
    def get_item(self, *, Key, ConsistentRead):
        assert ConsistentRead is True
        return {"Item": deepcopy(self.items.get(Key["event_id"]))}

class TestDeliverySync(unittest.TestCase):
    def test_sandbox_label_and_plan(self):
        item = build_delivery_event(event(), "Delivery sandbox", SANDBOX)
        self.assertTrue(item["details"]["simulated"])
        self.assertEqual(item["plan_id"], "PLAN-example")
        self.assertEqual(item["created_at"], event()["created_at"])
    def test_live_label(self):
        self.assertFalse(build_delivery_event(event(), "Live database")["details"]["simulated"])
    def test_idempotence(self):
        table = FakeTable()
        rows = [event(1), event(2, "PICKED_UP"), event(3, "DELIVERED"), event(4, "CANCELLED")]
        self.assertEqual(sync_delivery_events(rows, "Delivery sandbox", SANDBOX, table=table)["inserted"], 4)
        second = sync_delivery_events(rows, "Delivery sandbox", SANDBOX, table=table)
        self.assertEqual((second["inserted"], second["already_synced"], len(table.items)), (0, 4, 4))
    def test_partial_failure_and_retry(self):
        table = FakeTable()
        rows = [event(1), event(2)]
        table.fail.add("DELIVERY-" + rows[1]["event_id"])
        first = sync_delivery_events(rows, "Live database", table=table)
        self.assertEqual((first["inserted"], len(first["failed"])), (1, 1))
        table.fail.clear()
        second = sync_delivery_events(rows, "Live database", table=table)
        self.assertEqual((second["inserted"], second["already_synced"], second["failed"]), (1, 1, []))
    def test_conflict_preserves_existing(self):
        table = FakeTable()
        sync_delivery_events([event()], "Live database", table=table)
        result = sync_delivery_events([event()], "Delivery sandbox", SANDBOX, table=table)
        self.assertEqual(len(result["failed"]), 1)
        self.assertFalse(next(iter(table.items.values()))["details"]["simulated"])
    def test_replay_and_malformed_rejected(self):
        for workspace, sandbox in [("Day 1 synthetic replay", None), ("Delivery sandbox", None), ("Live database", SANDBOX)]:
            with self.assertRaises(ValueError):
                build_delivery_event(event(), workspace, sandbox)
        table = FakeTable()
        with self.assertRaises(ValueError):
            sync_delivery_events([event(), event(2, "INVALID")], "Live database", table=table)
        self.assertEqual(table.items, {})
    def test_empty_batch(self):
        self.assertEqual(sync_delivery_events([], "Live database")["total"], 0)

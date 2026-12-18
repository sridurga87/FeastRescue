"""Delivery tests use a fresh temporary SQLite database, never live records."""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

import pytest

from src import database
from src.delivery_manager import (
    DeliveryError, reserve_plan, update_delivery,
    get_planning_snapshot, get_delivery_events,
)

NOW = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATA_DIR", tmp_path)
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "delivery_test.db")
    database.initialize_database()
    database.add_donation({
        "donation_id": "D1", "donor_name": "Demo", "event_type": "Winter Wedding",
        "food_type": "Vegetarian meals", "quantity": 100, "location": "Donor",
        "latitude": 16.50, "longitude": 80.64,
        "prepared_at": (NOW - timedelta(minutes=30)).isoformat(),
        "pickup_deadline": (NOW + timedelta(hours=2)).isoformat(),
        "handling_verified": 1, "packaging_verified": 1, "status": "Available",
    })
    for sid in ("S1", "S2"):
        database.add_shelter({
            "shelter_id": sid, "shelter_name": "Demo shelter", "location": "Shelter",
            "latitude": 16.51, "longitude": 80.65, "meal_demand": 80,
            "receiving_capacity": 80, "urgency": "High", "accepts_non_veg": 0,
            "available": 1, "received_meals": 0,
        })
    for vid in ("V1", "V2"):
        database.add_volunteer({
            "volunteer_id": vid, "volunteer_name": "Demo volunteer", "location": "Donor",
            "latitude": 16.50, "longitude": 80.64, "vehicle_type": "Car",
            "meal_capacity": 80, "available": 1, "status": "Idle",
        })
    return database.DB_PATH


def row(meals=60, shelter="S1", volunteer="V1"):
    return {"donation_id": "D1", "shelter_id": shelter,
            "volunteer_id": volunteer, "allocated_meals": meals}


def reserve(store, plan="P1", rows=None, mode="Live database", now=NOW):
    return reserve_plan(plan, [row()] if rows is None else rows,
                        mode, db_path=store, current_time=now)


def transition(store, assignment, status, now=NOW):
    return update_delivery(assignment, status, db_path=store, current_time=now)


def test_reservation(store):
    ids = reserve(store)
    assert len(ids) == 1
    assert database.get_assignments().iloc[0]["status"] == "Reserved"
    assert database.get_volunteers().set_index("volunteer_id").loc["V1", "status"] == "Busy"


def test_duplicate_plan(store):
    reserve(store)
    with pytest.raises(DeliveryError):
        reserve(store)
    assert len(database.get_assignments()) == 1


def test_duplicate_volunteer(store):
    reserve(store)
    with pytest.raises(DeliveryError):
        reserve(store, "P2", [row(20, "S2", "V1")])


def test_stock_limit(store):
    reserve(store)
    with pytest.raises(DeliveryError):
        reserve(store, "P2", [row(50, "S2", "V2")])


def test_demand_limit(store):
    reserve(store)
    with pytest.raises(DeliveryError):
        reserve(store, "P2", [row(30, "S1", "V2")])


def test_vehicle_capacity(store):
    with pytest.raises(DeliveryError):
        reserve(store, rows=[row(81)])


def test_expired_plan(store):
    with pytest.raises(DeliveryError):
        reserve(store, now=NOW + timedelta(hours=3))


def test_replay_blocked(store):
    with pytest.raises(DeliveryError):
        reserve(store, mode="Day 1 synthetic replay")
    assert database.get_assignments().empty


def test_whole_plan_rollback(store):
    with pytest.raises(DeliveryError):
        reserve(store, rows=[row(60), row(50, "S2", "V2")])
    assert database.get_assignments().empty
    assert set(database.get_volunteers()["status"]) == {"Idle"}
    assert get_delivery_events(store).empty
    assert len(reserve(store)) == 1  # Plan ID also rolled back.


def test_cancel_releases_resources(store):
    assignment = reserve(store)[0]
    transition(store, assignment, "Cancelled")
    d, s, v = get_planning_snapshot(store)
    assert int(d.iloc[0]["quantity"]) == 100
    assert int(s.set_index("shelter_id").loc["S1", "received_meals"]) == 0
    assert v.set_index("volunteer_id").loc["V1", "status"] == "Idle"
    assert len(reserve(store, "P2")) == 1


def test_delivery_updates_inventory_and_demand(store):
    assignment = reserve(store)[0]
    transition(store, assignment, "Picked Up")
    transition(store, assignment, "Delivered")
    d, s, v = get_planning_snapshot(store)
    assert int(d.iloc[0]["quantity"]) == 40
    assert int(database.get_donations().iloc[0]["quantity"]) == 100
    assert int(s.set_index("shelter_id").loc["S1", "received_meals"]) == 60
    assert v.set_index("volunteer_id").loc["V1", "location"] == "Shelter"
    assert v.set_index("volunteer_id").loc["V1", "status"] == "Idle"
    assert set(get_delivery_events(store)["event_type"]) == {"RESERVED", "PICKED_UP", "DELIVERED"}


def test_invalid_transition(store):
    assignment = reserve(store)[0]
    with pytest.raises(DeliveryError):
        transition(store, assignment, "Delivered")
    transition(store, assignment, "Picked Up")
    with pytest.raises(DeliveryError):
        transition(store, assignment, "Cancelled")
    transition(store, assignment, "Delivered")
    with pytest.raises(DeliveryError):
        transition(store, assignment, "Delivered")
    assert int(database.get_shelters().set_index("shelter_id").loc["S1", "received_meals"]) == 60


def test_expired_pickup_blocked(store):
    assignment = reserve(store)[0]
    with pytest.raises(DeliveryError):
        transition(store, assignment, "Picked Up", NOW + timedelta(hours=3))
    assert database.get_assignments().iloc[0]["status"] == "Reserved"


def test_snapshot_respects_pending_reservations(store):
    reserve(store)
    d, s, v = get_planning_snapshot(store)
    assert int(d.iloc[0]["quantity"]) == 40
    assert int(s.set_index("shelter_id").loc["S1", "received_meals"]) == 60
    assert v.set_index("volunteer_id").loc["V1", "status"] == "Busy"
    assert int(database.get_shelters().set_index("shelter_id").loc["S1", "received_meals"]) == 0


def test_concurrent_reservations(store):
    def attempt(pid):
        try:
            reserve(store, pid)
            return True
        except DeliveryError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, ["P1", "P2"]))
    assert sum(outcomes) == 1
    assert len(database.get_assignments()) == 1

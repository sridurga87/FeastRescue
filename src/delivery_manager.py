"""FeastRescue transactional delivery operations (SQLite).

DynamoDB remains a proposal archive. No cross-database atomicity is
claimed. All delivery state and local audit records use one transaction.
Historical replay plans cannot be reserved against live inventory.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import math
import sqlite3
import uuid

import pandas as pd

from src.database import get_connection
from src.validator import validate_donation, parse_datetime
from src.utils import (
    get_remaining_demand, is_food_compatible, is_journey_feasible,
    is_shelter_available, is_volunteer_available,
)

ACTIVE = ("Reserved", "Picked Up")


class DeliveryError(ValueError):
    """An invalid or stale delivery operation."""


def _now(current_time=None):
    now = current_time or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise DeliveryError("A timezone-aware timestamp is required.")
    return now


@contextmanager
def _transaction(db_path=None):
    conn = get_connection() if db_path is None else sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("BEGIN IMMEDIATE")
        # Existing core tables are created by src.database.
        conn.execute("""CREATE TABLE IF NOT EXISTS delivery_plan_reservations (
            plan_id TEXT PRIMARY KEY, created_at TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS delivery_events (
            event_id TEXT PRIMARY KEY, assignment_id TEXT NOT NULL,
            event_type TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY(assignment_id) REFERENCES assignments(assignment_id))""")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def _one(conn, table, key, value):
    # Table and key are internal constants, not user input.
    row = conn.execute(
        f"SELECT * FROM {table} WHERE {key} = ?", (value,)
    ).fetchone()
    if row is None:
        raise DeliveryError(f"Record not found: {value}")
    return dict(row)


def _event(conn, assignment_id, event_type, now):
    conn.execute(
        "INSERT INTO delivery_events VALUES (?, ?, ?, ?)",
        (uuid.uuid4().hex, assignment_id, event_type, now.isoformat()),
    )


def _stock_committed(conn, donation_id):
    return conn.execute("""SELECT COALESCE(SUM(allocated_meals), 0)
        FROM assignments WHERE donation_id = ? AND status != 'Cancelled'""",
        (donation_id,)).fetchone()[0]


def _demand_reserved(conn, shelter_id):
    return conn.execute("""SELECT COALESCE(SUM(allocated_meals), 0)
        FROM assignments WHERE shelter_id = ? AND status IN ('Reserved','Picked Up')""",
        (shelter_id,)).fetchone()[0]


def _volunteer_reserved(conn, volunteer_id):
    return conn.execute("""SELECT 1 FROM assignments WHERE volunteer_id = ?
        AND status IN ('Reserved','Picked Up') LIMIT 1""",
        (volunteer_id,)).fetchone() is not None


def get_planning_snapshot(db_path=None):
    """Return adjusted copies for both solvers; never modify original stock.

    Delivered meals count against donor stock; shelter received_meals already
    includes deliveries, so only active reservations are added to it.
    """
    with _transaction(db_path) as conn:
        donations = pd.read_sql_query("SELECT * FROM donations", conn)
        shelters = pd.read_sql_query("SELECT * FROM shelters", conn)
        volunteers = pd.read_sql_query("SELECT * FROM volunteers", conn)

        for i, row in donations.iterrows():
            donations.at[i, "quantity"] = max(
                0, int(row["quantity"]) - _stock_committed(conn, row["donation_id"])
            )
        for i, row in shelters.iterrows():
            shelters.at[i, "received_meals"] = int(row["received_meals"]) + _demand_reserved(
                conn, row["shelter_id"]
            )
        for i, row in volunteers.iterrows():
            if _volunteer_reserved(conn, row["volunteer_id"]):
                volunteers.at[i, "status"] = "Busy"
    return donations, shelters, volunteers


def reserve_plan(plan_id, assignments, planning_mode, *, db_path=None, current_time=None):
    """Revalidate and reserve an entire live proposal, or reserve nothing.

    current_time is an injectable clock for isolated tests only; the UI
    must use the default actual time. Do not pass historical replay plans.
    """
    if planning_mode != "Live database":
        raise DeliveryError("Only live database proposals may be reserved.")
    if not isinstance(plan_id, str) or not plan_id.strip():
        raise DeliveryError("Plan ID is required.")
    records = assignments.to_dict("records") if isinstance(assignments, pd.DataFrame) else list(assignments)
    if not records:
        raise DeliveryError("Cannot reserve an empty proposal.")
    ids = []
    with _transaction(db_path) as conn:
        now = _now(current_time)
        if conn.execute("SELECT 1 FROM delivery_plan_reservations WHERE plan_id = ?", (plan_id,)).fetchone():
            raise DeliveryError("This plan has already been reserved.")
        conn.execute("INSERT INTO delivery_plan_reservations VALUES (?, ?)", (plan_id, now.isoformat()))
        for index, row in enumerate(records, 1):
            try:
                raw = row["allocated_meals"]
                amount = float(raw)
                if isinstance(raw, bool) or not math.isfinite(amount) or amount <= 0 or not amount.is_integer():
                    raise ValueError()
                meals = int(amount)
                d = _one(conn, "donations", "donation_id", row["donation_id"])
                s = _one(conn, "shelters", "shelter_id", row["shelter_id"])
                v = _one(conn, "volunteers", "volunteer_id", row["volunteer_id"])
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                if isinstance(exc, DeliveryError):
                    raise
                raise DeliveryError("Invalid proposal record.") from exc

            eligibility = validate_donation(d, current_time=now)
            if not eligibility["eligible"]:
                raise DeliveryError("Donation no longer eligible: " + "; ".join(eligibility["reasons"]))
            if not is_shelter_available(s) or not is_food_compatible(d, s):
                raise DeliveryError("Shelter unavailable or incompatible.")
            if not is_volunteer_available(v) or _volunteer_reserved(conn, v["volunteer_id"]):
                raise DeliveryError("Volunteer is unavailable or already reserved.")
            if meals > int(v["meal_capacity"]):
                raise DeliveryError("Volunteer capacity exceeded.")
            if meals > int(d["quantity"]) - _stock_committed(conn, d["donation_id"]):
                raise DeliveryError("Remaining donation stock exceeded.")
            if meals > get_remaining_demand(s) - _demand_reserved(conn, s["shelter_id"]):
                raise DeliveryError("Remaining shelter demand exceeded.")
            feasible, journey = is_journey_feasible(v, d, s, now)
            if not feasible:
                raise DeliveryError("Estimated pickup cannot meet the declared deadline.")

            assignment_id = f"{plan_id}-A{index:03d}"
            conn.execute("""INSERT INTO assignments
                (assignment_id, donation_id, shelter_id, volunteer_id, allocated_meals,
                 distance_km, estimated_minutes, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'Reserved', ?)""",
                (assignment_id, d["donation_id"], s["shelter_id"], v["volunteer_id"], meals,
                 round(journey["total_distance_km"], 2), round(journey["total_minutes"], 2),
                 now.isoformat()))
            conn.execute("UPDATE volunteers SET status = 'Busy' WHERE volunteer_id = ?", (v["volunteer_id"],))
            _event(conn, assignment_id, "RESERVED", now)
            ids.append(assignment_id)
    return ids


def update_delivery(assignment_id, new_status, *, db_path=None, current_time=None):
    """Reserved -> Picked Up -> Delivered; or Reserved -> Cancelled.

    Cancellation after pickup is deliberately unsupported: food is already
    in custody and must not silently return to available inventory.
    """
    with _transaction(db_path) as conn:
        now = _now(current_time)
        a = _one(conn, "assignments", "assignment_id", assignment_id)
        allowed = {"Reserved": {"Picked Up", "Cancelled"}, "Picked Up": {"Delivered"}}
        if new_status not in allowed.get(a["status"], set()):
            raise DeliveryError(f"Invalid transition: {a['status']} -> {new_status}")
        v = _one(conn, "volunteers", "volunteer_id", a["volunteer_id"])
        if new_status == "Picked Up":
            d = _one(conn, "donations", "donation_id", a["donation_id"])
            s = _one(conn, "shelters", "shelter_id", a["shelter_id"])
            result = validate_donation(d, current_time=now)
            if (not result["eligible"] or not is_shelter_available(s)
                or not is_food_compatible(d, s) or not bool(v["available"])):
                raise DeliveryError("Pickup blocked: current eligibility or availability check failed.")
            if parse_datetime(d["pickup_deadline"]) <= now:
                raise DeliveryError("Declared pickup deadline expired.")
        elif new_status == "Delivered":
            s = _one(conn, "shelters", "shelter_id", a["shelter_id"])
            if int(a["allocated_meals"]) > get_remaining_demand(s):
                raise DeliveryError("Shelter capacity or demand has changed; review manually.")
            conn.execute("UPDATE shelters SET received_meals = received_meals + ? WHERE shelter_id = ?",
                         (a["allocated_meals"], a["shelter_id"]))
            conn.execute("""UPDATE volunteers SET location = ?, latitude = ?, longitude = ?
                WHERE volunteer_id = ?""", (s["location"], s["latitude"], s["longitude"], a["volunteer_id"]))
        conn.execute("UPDATE assignments SET status = ? WHERE assignment_id = ?", (new_status, assignment_id))
        if new_status in ("Delivered", "Cancelled"):
            conn.execute("""UPDATE volunteers SET status = CASE WHEN available = 1
                THEN 'Idle' ELSE 'Unavailable' END WHERE volunteer_id = ?""", (a["volunteer_id"],))
        _event(conn, assignment_id, new_status.upper().replace(" ", "_"), now)
    return new_status


def get_delivery_events(db_path=None):
    with _transaction(db_path) as conn:
        return pd.read_sql_query("SELECT * FROM delivery_events ORDER BY created_at, event_id", conn)

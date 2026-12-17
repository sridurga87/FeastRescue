from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from src.baseline import baseline_allocate
from src.allocator import optimized_allocate
from src.utils import (
    calculate_journey,
    remaining_minutes,
    get_remaining_demand,
    is_food_compatible,
)
from src.validator import validate_donation


NOW = datetime(
    2026, 12, 17, 9, 0,
    tzinfo=timezone.utc
)


def make_donation(
    donation_id="D001",
    quantity=200,
    food_type="Vegetarian meals",
    verified=True,
    deadline_minutes=180
):
    return {
        "donation_id": donation_id,
        "donor_name": "Test Donor",
        "event_type": "Winter Wedding",
        "food_type": food_type,
        "quantity": quantity,
        "location": "Test Location",
        "latitude": 16.50,
        "longitude": 80.64,
        "prepared_at": (
            NOW - timedelta(minutes=30)
        ).isoformat(),
        "pickup_deadline": (
            NOW + timedelta(
                minutes=deadline_minutes
            )
        ).isoformat(),
        "handling_verified": verified,
        "packaging_verified": True,
        "status": "Available",
    }


def make_shelter(
    shelter_id="S001",
    demand=100,
    capacity=100,
    urgency="High",
    accepts_non_veg=True,
    available=True,
    received=0
):
    return {
        "shelter_id": shelter_id,
        "shelter_name": "Test Shelter",
        "location": "Test Location",
        "latitude": 16.51,
        "longitude": 80.65,
        "meal_demand": demand,
        "receiving_capacity": capacity,
        "urgency": urgency,
        "accepts_non_veg": accepts_non_veg,
        "available": available,
        "received_meals": received,
    }


def make_volunteer(
    volunteer_id="V001",
    capacity=100,
    available=True,
    status="Idle"
):
    return {
        "volunteer_id": volunteer_id,
        "volunteer_name": "Test Volunteer",
        "location": "Test Location",
        "latitude": 16.50,
        "longitude": 80.64,
        "vehicle_type": "Car",
        "meal_capacity": capacity,
        "available": available,
        "status": status,
    }


@pytest.fixture(
    params=[
        baseline_allocate,
        optimized_allocate
    ],
    ids=["baseline", "optimized"]
)
def allocator(request):
    return request.param


def run_allocation(
    allocator,
    donations=None,
    shelters=None,
    volunteers=None
):
    if donations is None:
        donations = [make_donation()]

    if shelters is None:
        shelters = [make_shelter()]

    if volunteers is None:
        volunteers = [make_volunteer()]

    return allocator(
        pd.DataFrame(donations),
        pd.DataFrame(shelters),
        pd.DataFrame(volunteers),
        current_time=NOW
    )


def test_valid_allocation(allocator):
    assignments, metrics = run_allocation(
        allocator
    )

    assert not assignments.empty
    assert metrics["allocated_meals"] == 100


def test_donation_supply_limit(allocator):
    assignments, metrics = run_allocation(
        allocator,
        donations=[
            make_donation(quantity=30)
        ]
    )

    assert metrics["allocated_meals"] <= 30


def test_shelter_demand_limit(allocator):
    assignments, metrics = run_allocation(
        allocator,
        shelters=[
            make_shelter(demand=25)
        ]
    )

    assert metrics["allocated_meals"] <= 25


def test_shelter_capacity_limit(allocator):
    assignments, metrics = run_allocation(
        allocator,
        shelters=[
            make_shelter(
                demand=100,
                capacity=35
            )
        ]
    )

    assert metrics["allocated_meals"] <= 35


def test_volunteer_capacity_limit(allocator):
    assignments, metrics = run_allocation(
        allocator,
        volunteers=[
            make_volunteer(capacity=40)
        ]
    )

    assert metrics["allocated_meals"] <= 40


def test_duplicate_volunteer_prevention(allocator):
    assignments, _ = run_allocation(
        allocator,
        donations=[
            make_donation("D001"),
            make_donation("D002"),
        ],
        shelters=[
            make_shelter("S001"),
            make_shelter("S002"),
        ]
    )

    assert len(assignments) <= 1

    assert not assignments[
        "volunteer_id"
    ].duplicated().any()


def test_expired_donation_rejected(allocator):
    assignments, metrics = run_allocation(
        allocator,
        donations=[
            make_donation(
                deadline_minutes=-10
            )
        ]
    )

    assert assignments.empty
    assert metrics["allocated_meals"] == 0


def test_unverified_donation_rejected(allocator):
    assignments, _ = run_allocation(
        allocator,
        donations=[
            make_donation(verified=False)
        ]
    )

    assert assignments.empty


def test_unavailable_volunteer(allocator):
    assignments, _ = run_allocation(
        allocator,
        volunteers=[
            make_volunteer(available=False)
        ]
    )

    assert assignments.empty


def test_busy_volunteer(allocator):
    assignments, _ = run_allocation(
        allocator,
        volunteers=[
            make_volunteer(status="Busy")
        ]
    )

    assert assignments.empty


def test_unavailable_shelter(allocator):
    assignments, _ = run_allocation(
        allocator,
        shelters=[
            make_shelter(available=False)
        ]
    )

    assert assignments.empty


def test_food_compatibility(allocator):
    assignments, _ = run_allocation(
        allocator,
        donations=[
            make_donation(
                food_type="Non-vegetarian meals"
            )
        ],
        shelters=[
            make_shelter(
                accepts_non_veg=False
            )
        ]
    )

    assert assignments.empty


def test_impossible_pickup_deadline(allocator):
    assignments, _ = run_allocation(
        allocator,
        donations=[
            make_donation(
                deadline_minutes=1
            )
        ]
    )

    assert assignments.empty


def test_previously_received_meals(allocator):
    assignments, metrics = run_allocation(
        allocator,
        shelters=[
            make_shelter(
                demand=100,
                capacity=100,
                received=80
            )
        ]
    )

    assert metrics["allocated_meals"] == 20


def test_multiple_volunteers_supply_limit(allocator):
    assignments, metrics = run_allocation(
        allocator,
        donations=[
            make_donation(quantity=75)
        ],
        shelters=[
            make_shelter("S001"),
            make_shelter("S002"),
        ],
        volunteers=[
            make_volunteer("V001"),
            make_volunteer("V002"),
        ]
    )

    assert metrics["allocated_meals"] <= 75


def test_multiple_donations_demand_limit(allocator):
    assignments, metrics = run_allocation(
        allocator,
        donations=[
            make_donation("D001"),
            make_donation("D002"),
        ],
        shelters=[
            make_shelter(
                demand=70,
                capacity=100
            )
        ],
        volunteers=[
            make_volunteer("V001"),
            make_volunteer("V002"),
        ]
    )

    assert metrics["allocated_meals"] <= 70


def test_no_negative_allocations(allocator):
    assignments, _ = run_allocation(
        allocator
    )

    assert (
        assignments["allocated_meals"] > 0
    ).all()


def test_optimization_improves_greedy_case():

    donations = pd.DataFrame([
        make_donation(quantity=140)
    ])

    shelters = pd.DataFrame([
        make_shelter(
            "S001",
            demand=40,
            capacity=40,
            urgency="Low"
        ),
        make_shelter(
            "S002",
            demand=100,
            capacity=100,
            urgency="High"
        ),
    ])

    volunteers = pd.DataFrame([
        make_volunteer(
            "V001", capacity=100
        ),
        make_volunteer(
            "V002", capacity=40
        ),
    ])

    _, baseline = baseline_allocate(
        donations,
        shelters,
        volunteers,
        current_time=NOW
    )

    _, optimized = optimized_allocate(
        donations,
        shelters,
        volunteers,
        current_time=NOW,
        time_limit=5
    )

    assert baseline["allocated_meals"] == 80

    assert optimized["allocated_meals"] == 140

    assert (
        optimized["allocated_meals"]
        > baseline["allocated_meals"]
    )


def test_all_assignment_constraints(allocator):

    donations = [
        make_donation("D001", quantity=150),
        make_donation("D002", quantity=100),
    ]

    shelters = [
        make_shelter("S001", demand=80),
        make_shelter("S002", demand=100),
    ]

    volunteers = [
        make_volunteer("V001", capacity=60),
        make_volunteer("V002", capacity=100),
        make_volunteer("V003", capacity=40),
    ]

    assignments, metrics = run_allocation(
        allocator,
        donations=donations,
        shelters=shelters,
        volunteers=volunteers
    )

    donation_map = {
        d["donation_id"]: d
        for d in donations
    }

    shelter_map = {
        s["shelter_id"]: s
        for s in shelters
    }

    volunteer_map = {
        v["volunteer_id"]: v
        for v in volunteers
    }

    assert not assignments[
        "volunteer_id"
    ].duplicated().any()

    for donation_id, group in assignments.groupby(
        "donation_id"
    ):
        assert (
            group["allocated_meals"].sum()
            <= donation_map[donation_id]["quantity"]
        )

    for shelter_id, group in assignments.groupby(
        "shelter_id"
    ):
        assert (
            group["allocated_meals"].sum()
            <= get_remaining_demand(
                shelter_map[shelter_id]
            )
        )

    for _, row in assignments.iterrows():

        donation = donation_map[
            row["donation_id"]
        ]

        shelter = shelter_map[
            row["shelter_id"]
        ]

        volunteer = volunteer_map[
            row["volunteer_id"]
        ]

        assert validate_donation(
            donation, NOW
        )["eligible"]

        assert is_food_compatible(
            donation, shelter
        )

        assert (
            row["allocated_meals"]
            <= volunteer["meal_capacity"]
        )

        journey = calculate_journey(
            volunteer,
            donation,
            shelter
        )

        assert (
            journey["pickup_minutes"]
            <= remaining_minutes(
                donation["pickup_deadline"],
                NOW
            )
        )

    assert (
        metrics["allocated_meals"]
        == assignments["allocated_meals"].sum()
    )

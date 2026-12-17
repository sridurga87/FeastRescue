from datetime import datetime, timezone
import time
import pandas as pd

from src.validator import get_eligible_donations

from src.utils import (
    is_food_compatible,
    is_shelter_available,
    is_volunteer_available,
    get_remaining_demand,
    is_journey_feasible,
    URGENCY_WEIGHTS,
)


ASSIGNMENT_COLUMNS = [
    "donation_id",
    "shelter_id",
    "volunteer_id",
    "allocated_meals",
    "distance_km",
    "estimated_minutes",
    "urgency",
    "allocation_reason",
]


def baseline_allocate(
    donations,
    shelters,
    volunteers,
    current_time=None
):
    start_time = time.perf_counter()

    now = current_time or datetime.now(timezone.utc)

    eligible_donations = get_eligible_donations(
        donations, now
    )

    available_shelters = [
        row.to_dict()
        for _, row in shelters.iterrows()
        if is_shelter_available(row)
    ]

    available_volunteers = [
        row.to_dict()
        for _, row in volunteers.iterrows()
        if is_volunteer_available(row)
    ]

    remaining_supply = {
        row["donation_id"]: int(row["quantity"])
        for _, row in eligible_donations.iterrows()
    }

    remaining_demand = {
        shelter["shelter_id"]:
        get_remaining_demand(shelter)
        for shelter in available_shelters
    }

    used_volunteers = set()
    assignments = []

    # Sequential first-come, first-served allocation.
    for _, donation_row in eligible_donations.iterrows():

        donation = donation_row.to_dict()
        donation_id = donation["donation_id"]

        for shelter in available_shelters:

            shelter_id = shelter["shelter_id"]

            if remaining_supply[donation_id] <= 0:
                break

            if remaining_demand[shelter_id] <= 0:
                continue

            if not is_food_compatible(
                donation, shelter
            ):
                continue

            for volunteer in available_volunteers:

                volunteer_id = volunteer["volunteer_id"]

                if volunteer_id in used_volunteers:
                    continue

                if remaining_supply[donation_id] <= 0:
                    break

                if remaining_demand[shelter_id] <= 0:
                    break

                feasible, journey = is_journey_feasible(
                    volunteer,
                    donation,
                    shelter,
                    now
                )

                if not feasible:
                    continue

                allocated_meals = min(
                    remaining_supply[donation_id],
                    remaining_demand[shelter_id],
                    int(volunteer["meal_capacity"])
                )

                if allocated_meals <= 0:
                    continue

                assignments.append({
                    "donation_id": donation_id,
                    "shelter_id": shelter_id,
                    "volunteer_id": volunteer_id,
                    "allocated_meals": allocated_meals,
                    "distance_km": round(
                        journey["total_distance_km"], 2
                    ),
                    "estimated_minutes": round(
                        journey["total_minutes"], 2
                    ),
                    "urgency": shelter["urgency"],
                    "allocation_reason": (
                        "First feasible sequential match"
                    ),
                })

                remaining_supply[donation_id] -= (
                    allocated_meals
                )

                remaining_demand[shelter_id] -= (
                    allocated_meals
                )

                used_volunteers.add(volunteer_id)

    result = pd.DataFrame(
        assignments,
        columns=ASSIGNMENT_COLUMNS
    )

    total_supply = int(
        eligible_donations["quantity"].sum()
    )

    total_demand = sum(
        get_remaining_demand(shelter)
        for shelter in available_shelters
    )

    allocated = int(
        result["allocated_meals"].sum()
    )

    weighted_meals = sum(
        int(row["allocated_meals"])
        * URGENCY_WEIGHTS.get(row["urgency"], 1)
        for _, row in result.iterrows()
    )

    metrics = {
        "algorithm": "First-Come First-Served",
        "eligible_supply": total_supply,
        "available_demand": total_demand,
        "allocated_meals": allocated,
        "unallocated_supply": total_supply - allocated,
        "unmet_demand": total_demand - allocated,
        "supply_utilization_percent": round(
            allocated / total_supply * 100, 2
        ) if total_supply else 0,
        "demand_fulfillment_percent": round(
            allocated / total_demand * 100, 2
        ) if total_demand else 0,
        "total_distance_km": round(
            float(result["distance_km"].sum()), 2
        ),
        "total_travel_minutes": round(
            float(result["estimated_minutes"].sum()), 2
        ),
        "volunteers_used": len(used_volunteers),
        "total_assignments": len(result),
        "urgency_weighted_meals": weighted_meals,
        "execution_time_seconds": round(
            time.perf_counter() - start_time, 6
        ),
    }

    return result, metrics


if __name__ == "__main__":
    from pathlib import Path

    from src.database import (
        get_donations,
        get_shelters,
        get_volunteers
    )

    donations = get_donations()
    shelters = get_shelters()
    volunteers = get_volunteers()

    assignments, metrics = baseline_allocate(
        donations,
        shelters,
        volunteers
    )

    print("=" * 65)
    print("FEASTRESCUE - BASELINE ALLOCATION")
    print("=" * 65)

    print("\nALLOCATION RESULTS")
    print("-" * 65)

    if assignments.empty:
        print("No feasible assignments found.")
    else:
        print(assignments[
            [
                "donation_id",
                "shelter_id",
                "volunteer_id",
                "allocated_meals",
                "distance_km"
            ]
        ].to_string(index=False))

    print("\nPERFORMANCE METRICS")
    print("-" * 65)

    for key, value in metrics.items():
        print(f"{key}: {value}")

    results_dir = (
        Path(__file__).resolve().parent.parent
        / "results"
    )

    results_dir.mkdir(
        parents=True, exist_ok=True
    )

    assignments.to_csv(
        results_dir / "baseline_assignments.csv",
        index=False
    )

    pd.DataFrame([metrics]).to_csv(
        results_dir / "baseline_metrics.csv",
        index=False
    )

    print("-" * 65)
    print("Baseline results saved successfully.")
    print("=" * 65)

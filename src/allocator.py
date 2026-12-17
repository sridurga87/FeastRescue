from datetime import datetime, timezone
from collections import defaultdict
from pathlib import Path
import time

import pandas as pd
from ortools.sat.python import cp_model

from src.validator import get_eligible_donations

from src.utils import (
    is_food_compatible,
    is_shelter_available,
    is_volunteer_available,
    get_remaining_demand,
    is_journey_feasible,
    URGENCY_WEIGHTS,
)

from src.baseline import ASSIGNMENT_COLUMNS


def optimized_allocate(
    donations,
    shelters,
    volunteers,
    current_time=None,
    time_limit=20
):
    start_time = time.perf_counter()

    now = current_time or datetime.now(timezone.utc)

    eligible_donations = [
        row.to_dict()
        for _, row in get_eligible_donations(
            donations, now
        ).iterrows()
    ]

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

    supply = {
        d["donation_id"]: int(d["quantity"])
        for d in eligible_donations
    }

    demand = {
        s["shelter_id"]: get_remaining_demand(s)
        for s in available_shelters
    }

    model = cp_model.CpModel()

    candidates = []

    donation_variables = defaultdict(list)
    shelter_variables = defaultdict(list)
    volunteer_variables = defaultdict(list)

    meal_variables = []
    urgency_terms = []
    distance_terms = []

    # Generate feasible donation-shelter-volunteer
    # combinations.
    for donation in eligible_donations:

        donation_id = donation["donation_id"]

        for shelter in available_shelters:

            shelter_id = shelter["shelter_id"]

            if not is_food_compatible(
                donation, shelter
            ):
                continue

            for volunteer in available_volunteers:

                volunteer_id = volunteer["volunteer_id"]

                feasible, journey = is_journey_feasible(
                    volunteer,
                    donation,
                    shelter,
                    now
                )

                if not feasible:
                    continue

                maximum_meals = min(
                    supply[donation_id],
                    demand[shelter_id],
                    int(volunteer["meal_capacity"])
                )

                if maximum_meals <= 0:
                    continue

                key = (
                    f"{donation_id}_"
                    f"{shelter_id}_"
                    f"{volunteer_id}"
                )

                selected = model.NewBoolVar(
                    f"selected_{key}"
                )

                meals = model.NewIntVar(
                    0,
                    maximum_meals,
                    f"meals_{key}"
                )

                # If a route is selected, at least
                # one meal must be allocated.
                model.Add(
                    meals <= maximum_meals * selected
                )

                model.Add(meals >= selected)

                donation_variables[
                    donation_id
                ].append(meals)

                shelter_variables[
                    shelter_id
                ].append(meals)

                volunteer_variables[
                    volunteer_id
                ].append(selected)

                urgency_weight = URGENCY_WEIGHTS.get(
                    shelter["urgency"], 1
                )

                distance_units = round(
                    journey["total_distance_km"] * 100
                )

                meal_variables.append(meals)

                urgency_terms.append(
                    meals * urgency_weight
                )

                distance_terms.append(
                    selected * distance_units
                )

                candidates.append({
                    "donation": donation,
                    "shelter": shelter,
                    "volunteer": volunteer,
                    "journey": journey,
                    "selected": selected,
                    "meals": meals,
                    "distance_units": distance_units,
                })

    # Constraint 1: Food supply.
    for donation_id, variables in (
        donation_variables.items()
    ):
        model.Add(
            sum(variables) <= supply[donation_id]
        )

    # Constraint 2: Shelter demand.
    for shelter_id, variables in (
        shelter_variables.items()
    ):
        model.Add(
            sum(variables) <= demand[shelter_id]
        )

    # Constraint 3: One delivery per volunteer.
    for volunteer_id, variables in (
        volunteer_variables.items()
    ):
        model.Add(sum(variables) <= 1)

    # Track whether each shelter receives meals.
    served_variables = []

    for shelter_id, variables in (
        shelter_variables.items()
    ):
        served = model.NewBoolVar(
            f"served_{shelter_id}"
        )

        total_received = sum(variables)

        model.Add(total_received >= served)

        model.Add(
            total_received
            <= demand[shelter_id] * served
        )

        served_variables.append(served)

    assignments = []

    solver_status = "NO_FEASIBLE_CANDIDATES"

    objective_value = None
    best_objective_bound = None

    if candidates:

        total_meals = sum(meal_variables)
        weighted_meals = sum(urgency_terms)
        shelters_served = sum(served_variables)
        total_distance = sum(distance_terms)

        # Construct objective weights so that
        # higher-priority objectives dominate
        # lower-priority objectives.

        distance_bound = (
            len(available_volunteers)
            * max(
                c["distance_units"]
                for c in candidates
            )
        )

        maximum_possible_meals = min(
            sum(supply.values()),
            sum(demand.values()),
            sum(
                int(v["meal_capacity"])
                for v in available_volunteers
            )
        )

        maximum_urgency = (
            maximum_possible_meals
            * max(URGENCY_WEIGHTS.values())
        )

        coverage_weight = distance_bound + 1

        urgency_weight = (
            len(available_shelters)
            * coverage_weight
            + distance_bound
            + 1
        )

        meal_weight = (
            maximum_urgency * urgency_weight
            + len(available_shelters)
            * coverage_weight
            + distance_bound
            + 1
        )

        model.Maximize(
            total_meals * meal_weight
            + weighted_meals * urgency_weight
            + shelters_served * coverage_weight
            - total_distance
        )

        solver = cp_model.CpSolver()

        solver.parameters.max_time_in_seconds = (
            float(time_limit)
        )

        solver.parameters.num_search_workers = 4
        solver.parameters.random_seed = 42

        status = solver.Solve(model)

        solver_status = solver.StatusName(status)

        if status in (
            cp_model.OPTIMAL,
            cp_model.FEASIBLE
        ):

            objective_value = solver.ObjectiveValue()

            best_objective_bound = (
                solver.BestObjectiveBound()
            )

            for candidate in candidates:

                if solver.Value(
                    candidate["selected"]
                ) != 1:
                    continue

                allocated_meals = solver.Value(
                    candidate["meals"]
                )

                if allocated_meals <= 0:
                    continue

                donation = candidate["donation"]
                shelter = candidate["shelter"]
                volunteer = candidate["volunteer"]
                journey = candidate["journey"]

                assignments.append({
                    "donation_id": donation[
                        "donation_id"
                    ],
                    "shelter_id": shelter[
                        "shelter_id"
                    ],
                    "volunteer_id": volunteer[
                        "volunteer_id"
                    ],
                    "allocated_meals": allocated_meals,
                    "distance_km": round(
                        journey["total_distance_km"], 2
                    ),
                    "estimated_minutes": round(
                        journey["total_minutes"], 2
                    ),
                    "urgency": shelter["urgency"],
                    "allocation_reason": (
                        "Globally optimized feasible match; "
                        f"{shelter['urgency']} urgency; "
                        f"{volunteer['vehicle_type']} capacity "
                        f"{volunteer['meal_capacity']} meals; "
                        "pickup deadline satisfied"
                    ),
                })

    result = pd.DataFrame(
        assignments,
        columns=ASSIGNMENT_COLUMNS
    )

    if not result.empty:
        result = result.sort_values(
            ["shelter_id", "donation_id"]
        ).reset_index(drop=True)

    total_supply = sum(supply.values())
    total_demand = sum(demand.values())

    allocated = int(
        result["allocated_meals"].sum()
    )

    weighted_allocations = sum(
        int(row["allocated_meals"])
        * URGENCY_WEIGHTS.get(row["urgency"], 1)
        for _, row in result.iterrows()
    )

    metrics = {
        "algorithm": "CP-SAT Optimization",
        "solver_status": solver_status,
        "eligible_supply": total_supply,
        "available_demand": total_demand,
        "allocated_meals": allocated,
        "unallocated_supply": (
            total_supply - allocated
        ),
        "unmet_demand": (
            total_demand - allocated
        ),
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
        "volunteers_used": int(
            result["volunteer_id"].nunique()
        ),
        "total_assignments": len(result),
        "shelters_served": int(
            result["shelter_id"].nunique()
        ),
        "urgency_weighted_meals": (
            weighted_allocations
        ),
        "feasible_candidates": len(candidates),
        "objective_value": objective_value,
        "best_objective_bound": best_objective_bound,
        "execution_time_seconds": round(
            time.perf_counter() - start_time, 6
        ),
    }

    return result, metrics


if __name__ == "__main__":

    from src.database import (
        get_donations,
        get_shelters,
        get_volunteers
    )

    donations = get_donations()
    shelters = get_shelters()
    volunteers = get_volunteers()

    assignments, metrics = optimized_allocate(
        donations,
        shelters,
        volunteers
    )

    print("=" * 70)
    print("FEASTRESCUE - ADVANCED CP-SAT OPTIMIZATION")
    print("=" * 70)

    print("\nOPTIMIZED ALLOCATIONS")
    print("-" * 70)

    if assignments.empty:
        print("No feasible assignments found.")
    else:
        print(
            assignments[
                [
                    "donation_id",
                    "shelter_id",
                    "volunteer_id",
                    "allocated_meals",
                    "distance_km",
                    "urgency"
                ]
            ].to_string(index=False)
        )

    print("\nPERFORMANCE METRICS")
    print("-" * 70)

    for key, value in metrics.items():
        print(f"{key}: {value}")

    results_dir = (
        Path(__file__).resolve().parent.parent
        / "results"
    )

    results_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    assignments.to_csv(
        results_dir / "optimized_assignments.csv",
        index=False
    )

    pd.DataFrame([metrics]).to_csv(
        results_dir / "optimized_metrics.csv",
        index=False
    )

    print("-" * 70)
    print("Optimized results saved successfully.")
    print("=" * 70)

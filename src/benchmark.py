from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.database import (
    get_donations,
    get_shelters,
    get_volunteers
)

from src.baseline import baseline_allocate
from src.allocator import optimized_allocate


def run_benchmark(current_time=None):

    now = current_time or datetime.now(timezone.utc)

    donations = get_donations()
    shelters = get_shelters()
    volunteers = get_volunteers()

    baseline_assignments, baseline_metrics = (
        baseline_allocate(
            donations,
            shelters,
            volunteers,
            current_time=now
        )
    )

    optimized_assignments, optimized_metrics = (
        optimized_allocate(
            donations,
            shelters,
            volunteers,
            current_time=now
        )
    )

    baseline_metrics["shelters_served"] = int(
        baseline_assignments["shelter_id"].nunique()
    )

    baseline_metrics["reference_time"] = (
        now.isoformat()
    )

    optimized_metrics["reference_time"] = (
        now.isoformat()
    )

    metric_names = [
        "eligible_supply",
        "available_demand",
        "allocated_meals",
        "unallocated_supply",
        "unmet_demand",
        "supply_utilization_percent",
        "demand_fulfillment_percent",
        "total_distance_km",
        "total_travel_minutes",
        "volunteers_used",
        "total_assignments",
        "shelters_served",
        "urgency_weighted_meals",
        "execution_time_seconds",
    ]

    comparison = []

    for metric in metric_names:

        baseline_value = baseline_metrics[metric]
        optimized_value = optimized_metrics[metric]

        difference = (
            optimized_value - baseline_value
        )

        percentage_change = (
            difference / baseline_value * 100
            if baseline_value != 0
            else None
        )

        comparison.append({
            "metric": metric,
            "baseline": baseline_value,
            "optimized": optimized_value,
            "difference": round(difference, 6),
            "percentage_change": (
                round(percentage_change, 2)
                if percentage_change is not None
                else None
            ),
        })

    comparison_df = pd.DataFrame(comparison)

    results_dir = (
        Path(__file__).resolve().parent.parent
        / "results"
    )

    results_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    baseline_assignments.to_csv(
        results_dir / "baseline_assignments.csv",
        index=False
    )

    optimized_assignments.to_csv(
        results_dir / "optimized_assignments.csv",
        index=False
    )

    pd.DataFrame([baseline_metrics]).to_csv(
        results_dir / "baseline_metrics.csv",
        index=False
    )

    pd.DataFrame([optimized_metrics]).to_csv(
        results_dir / "optimized_metrics.csv",
        index=False
    )

    comparison_df.to_csv(
        results_dir / "algorithm_comparison.csv",
        index=False
    )

    print("=" * 90)
    print("FEASTRESCUE - ALGORITHM BENCHMARK")
    print("=" * 90)

    print(f"Reference time: {now.isoformat()}")

    print(
        f"Solver status: "
        f"{optimized_metrics['solver_status']}"
    )

    print("-" * 90)

    print(comparison_df.to_string(index=False))

    print("-" * 90)

    baseline_meals = baseline_metrics[
        "allocated_meals"
    ]

    optimized_meals = optimized_metrics[
        "allocated_meals"
    ]

    additional_meals = (
        optimized_meals - baseline_meals
    )

    print(f"Baseline allocated meals: {baseline_meals}")

    print(f"Optimized allocated meals: {optimized_meals}")

    print(f"Additional meals allocated: {additional_meals}")

    if baseline_meals > 0:

        improvement = (
            additional_meals / baseline_meals * 100
        )

        print(
            f"Meal allocation improvement: "
            f"{improvement:.2f}%"
        )

    print("Benchmark results saved successfully.")
    print("=" * 90)

    return (
        baseline_assignments,
        optimized_assignments,
        comparison_df
    )


if __name__ == "__main__":
    run_benchmark()

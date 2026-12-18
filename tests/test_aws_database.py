
"""
FeastRescue AWS Integration Tests
---------------------------------
Tests real Amazon DynamoDB Local operations
using the AWS SDK for Python.

All test records are synthetic and are removed
after the tests complete.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pandas as pd
import pytest
from botocore.exceptions import ClientError

from src.aws_database import (
    PLANS_TABLE,
    ASSIGNMENTS_TABLE,
    EVENTS_TABLE,
    check_aws_connection,
    generate_id,
    get_dynamodb,
    get_plan,
    get_saved_plans,
    get_saved_assignments,
    get_operational_events,
    get_aws_database_summary,
    save_optimization_plan,
    log_event,
    to_dynamodb_value,
    from_dynamodb_value,
)


@pytest.fixture(scope="module", autouse=True)
def require_dynamodb():
    """Skip integration tests if DynamoDB is unavailable."""

    connection = check_aws_connection()

    if not connection["ready"]:
        pytest.skip(
            "DynamoDB Local is not running or tables are missing."
        )


@pytest.fixture
def sample_plan():
    """Create isolated synthetic test data."""

    baseline_metrics = {
        "allocated_meals": 80,
        "total_distance_km": 24.5,
        "demand_fulfillment_percent": 40.0,
        "execution_time_seconds": 0.02,
    }

    optimized_metrics = {
        "allocated_meals": 140,
        "total_distance_km": 15.25,
        "demand_fulfillment_percent": 70.0,
        "execution_time_seconds": 0.35,
        "solver_status": "OPTIMAL",
    }

    assignments = pd.DataFrame([
        {
            "donation_id": "TEST-D001",
            "shelter_id": "TEST-S001",
            "volunteer_id": "TEST-V001",
            "allocated_meals": 80,
            "distance_km": 8.25,
            "estimated_minutes": 25.5,
            "urgency": "High",
            "allocation_reason": "Synthetic test assignment",
        },
        {
            "donation_id": "TEST-D002",
            "shelter_id": "TEST-S002",
            "volunteer_id": "TEST-V002",
            "allocated_meals": 60,
            "distance_km": 7.0,
            "estimated_minutes": 21.0,
            "urgency": "Medium",
            "allocation_reason": "Synthetic test assignment",
        },
    ])

    return {
        "baseline_metrics": baseline_metrics,
        "optimized_metrics": optimized_metrics,
        "assignments": assignments,
        "reference_time": datetime.now(timezone.utc),
    }


@pytest.fixture
def test_plan_id():
    """Generate a unique test ID and clean up its records."""

    plan_id = generate_id("TEST-PLAN")

    yield plan_id

    dynamodb = get_dynamodb()

    for assignment in get_saved_assignments(plan_id):
        dynamodb.Table(ASSIGNMENTS_TABLE).delete_item(
            Key={
                "assignment_id": assignment["assignment_id"]
            }
        )

    for event in get_operational_events(plan_id):
        dynamodb.Table(EVENTS_TABLE).delete_item(
            Key={"event_id": event["event_id"]}
        )

    dynamodb.Table(PLANS_TABLE).delete_item(
        Key={"plan_id": plan_id}
    )


def save_sample(sample_plan, test_plan_id):
    """Save a sample optimization plan."""

    return save_optimization_plan(
        baseline_metrics=sample_plan["baseline_metrics"],
        optimized_metrics=sample_plan["optimized_metrics"],
        assignments=sample_plan["assignments"],
        reference_time=sample_plan["reference_time"],
        plan_id=test_plan_id,
    )


def test_aws_connection():
    connection = check_aws_connection()

    assert connection["connected"] is True
    assert connection["ready"] is True
    assert connection["endpoint"] == "http://127.0.0.1:8000"


def test_required_tables_exist():
    connection = check_aws_connection()

    assert PLANS_TABLE in connection["tables"]
    assert ASSIGNMENTS_TABLE in connection["tables"]
    assert EVENTS_TABLE in connection["tables"]


def test_decimal_conversion():
    converted = to_dynamodb_value(15.25)

    assert isinstance(converted, Decimal)
    assert converted == Decimal("15.25")
    assert from_dynamodb_value(converted) == 15.25


def test_nested_value_conversion():
    data = {
        "distance": 15.25,
        "meals": 140,
        "verified": True,
        "values": [1.5, 2.5],
    }

    converted = to_dynamodb_value(data)
    restored = from_dynamodb_value(converted)

    assert restored == data


def test_nonfinite_values():
    assert to_dynamodb_value(float("nan")) is None
    assert to_dynamodb_value(float("inf")) is None
    assert to_dynamodb_value(float("-inf")) is None


def test_save_optimization_plan(sample_plan, test_plan_id):
    result = save_sample(sample_plan, test_plan_id)

    assert result["success"] is True
    assert result["plan_id"] == test_plan_id
    assert result["assignments_saved"] == 2
    assert result["optimized_meals"] == 140


def test_retrieve_saved_plan(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    plan = get_plan(test_plan_id)

    assert plan is not None
    assert plan["plan_id"] == test_plan_id
    assert plan["baseline_meals"] == 80
    assert plan["optimized_meals"] == 140
    assert plan["status"] == "PROPOSED"
    assert plan["solver_status"] == "OPTIMAL"


def test_improvement_calculation(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    plan = get_plan(test_plan_id)

    assert plan["additional_meals"] == 60
    assert plan["improvement_percent"] == pytest.approx(75.0)


def test_saved_assignments(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    assignments = get_saved_assignments(test_plan_id)

    assert len(assignments) == 2

    assert sum(
        item["allocated_meals"]
        for item in assignments
    ) == 140

    assert all(
        item["status"] == "PROPOSED"
        for item in assignments
    )


def test_unique_assignment_ids(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    assignments = get_saved_assignments(test_plan_id)

    ids = [
        item["assignment_id"]
        for item in assignments
    ]

    assert len(ids) == len(set(ids))


def test_event_created_automatically(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    events = get_operational_events(test_plan_id)

    assert len(events) == 1
    assert events[0]["event_type"] == "PLAN_CREATED"
    assert events[0]["details"]["optimized_meals"] == 140


def test_duplicate_plan_rejected(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    with pytest.raises(ClientError):
        save_sample(sample_plan, test_plan_id)

    assert len(get_saved_assignments(test_plan_id)) == 2
    assert len(get_operational_events(test_plan_id)) == 1


def test_transaction_rollback(sample_plan, test_plan_id):
    """Force an assignment conflict and verify no partial plan."""

    dynamodb = get_dynamodb()

    conflict_id = f"{test_plan_id}-A001"

    dynamodb.Table(ASSIGNMENTS_TABLE).put_item(
        Item={
            "assignment_id": conflict_id,
            "plan_id": test_plan_id,
            "status": "TEST_CONFLICT",
        }
    )

    with pytest.raises(ClientError):
        save_sample(sample_plan, test_plan_id)

    assert get_plan(test_plan_id) is None

    assignments = get_saved_assignments(test_plan_id)

    assert len(assignments) == 1
    assert assignments[0]["assignment_id"] == conflict_id

    assert len(get_operational_events(test_plan_id)) == 0


def test_operational_event_logging(test_plan_id):
    event_id = log_event(
        event_type="TEST_EVENT",
        description="AWS integration test",
        plan_id=test_plan_id,
        details={"test": True},
    )

    events = get_operational_events(test_plan_id)

    assert len(events) == 1
    assert events[0]["event_id"] == event_id
    assert events[0]["event_type"] == "TEST_EVENT"


def test_plan_history(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    plans = get_saved_plans()

    assert any(
        plan["plan_id"] == test_plan_id
        for plan in plans
    )


def test_database_summary(sample_plan, test_plan_id):
    before = get_aws_database_summary()

    save_sample(sample_plan, test_plan_id)

    after = get_aws_database_summary()

    assert after["plans"] == before["plans"] + 1
    assert after["assignments"] == before["assignments"] + 2
    assert after["events"] == before["events"] + 1


def test_missing_plan():
    missing_id = generate_id("NONEXISTENT")

    assert get_plan(missing_id) is None


def test_numeric_precision(sample_plan, test_plan_id):
    save_sample(sample_plan, test_plan_id)

    plan = get_plan(test_plan_id)

    assert plan["optimized_metrics"][
        "total_distance_km"
    ] == pytest.approx(15.25)

    assert plan["optimized_metrics"][
        "execution_time_seconds"
    ] == pytest.approx(0.35)

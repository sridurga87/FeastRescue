
"""
FeastRescue AWS Database Integration
-----------------------------------
Uses Amazon DynamoDB Local and AWS SDK (Boto3)
to persist optimization plans, proposed assignments,
and operational events.

No AWS cloud account or real credentials are required.
"""

import math
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config


# =========================================================
# AWS LOCAL CONFIGURATION
# =========================================================

DYNAMODB_ENDPOINT = "http://127.0.0.1:8000"
AWS_REGION = "us-east-1"

PLANS_TABLE = "FeastRescuePlans"
ASSIGNMENTS_TABLE = "FeastRescueAssignments"
EVENTS_TABLE = "FeastRescueEvents"

REQUIRED_TABLES = [
    PLANS_TABLE,
    ASSIGNMENTS_TABLE,
    EVENTS_TABLE,
]


# =========================================================
# GENERAL UTILITIES
# =========================================================

def utc_now():
    """Return the current UTC timestamp."""

    return datetime.now(timezone.utc).isoformat()


def generate_id(prefix):
    """Generate a unique record identifier."""

    return f"{prefix}-{uuid.uuid4().hex}"


def get_aws_config():
    """Return common AWS connection settings."""

    return {
        "endpoint_url": DYNAMODB_ENDPOINT,
        "region_name": AWS_REGION,
        "aws_access_key_id": "localtest",
        "aws_secret_access_key": "localtest",
        "config": Config(
            connect_timeout=3,
            read_timeout=5,
            retries={"max_attempts": 1},
        ),
    }


# =========================================================
# AWS CONNECTIONS
# =========================================================

def get_dynamodb():
    """
    High-level DynamoDB resource.

    Used for normal table operations.
    Boto3 automatically serializes Python values.
    """

    return boto3.resource(
        "dynamodb",
        **get_aws_config(),
    )


def get_dynamodb_client():
    """
    Independent low-level DynamoDB client.

    Used for manually serialized transaction requests.

    This prevents double serialization caused by
    using the client associated with a resource.
    """

    return boto3.client(
        "dynamodb",
        **get_aws_config(),
    )


# =========================================================
# DATA CONVERSION
# =========================================================

def to_dynamodb_value(value):
    """Convert Python and NumPy values to DynamoDB-safe values."""

    if hasattr(value, "item"):
        value = value.item()

    if value is None:
        return None

    if isinstance(value, bool):
        return value

    if isinstance(value, float):

        if not math.isfinite(value):
            return None

        return Decimal(str(value))

    if isinstance(value, Decimal):

        if not value.is_finite():
            return None

        return value

    if isinstance(value, dict):

        return {
            str(key): to_dynamodb_value(val)
            for key, val in value.items()
        }

    if isinstance(value, (list, tuple)):

        return [
            to_dynamodb_value(item)
            for item in value
        ]

    if isinstance(value, datetime):
        return value.isoformat()

    return value


def from_dynamodb_value(value):
    """Convert DynamoDB Decimal values to Python numbers."""

    if isinstance(value, Decimal):

        if value == value.to_integral_value():
            return int(value)

        return float(value)

    if isinstance(value, dict):

        return {
            key: from_dynamodb_value(val)
            for key, val in value.items()
        }

    if isinstance(value, list):

        return [
            from_dynamodb_value(item)
            for item in value
        ]

    return value


def serialize_item(item):
    """
    Serialize an item for the independent low-level client.

    Each attribute is serialized exactly once.
    """

    serializer = TypeSerializer()

    converted = to_dynamodb_value(item)

    return {
        key: serializer.serialize(value)
        for key, value in converted.items()
    }


# =========================================================
# CONNECTION HEALTH CHECK
# =========================================================

def check_aws_connection():
    """Check local AWS connectivity and required tables."""

    try:

        client = get_dynamodb_client()

        available_tables = []

        paginator = client.get_paginator(
            "list_tables"
        )

        for page in paginator.paginate():

            available_tables.extend(
                page.get("TableNames", [])
            )

        missing_tables = [
            table
            for table in REQUIRED_TABLES
            if table not in available_tables
        ]

        return {
            "connected": True,
            "ready": len(missing_tables) == 0,
            "endpoint": DYNAMODB_ENDPOINT,
            "tables": available_tables,
            "missing_tables": missing_tables,
            "message": (
                "Amazon DynamoDB Local is connected."
                if not missing_tables
                else "Connection successful, but tables are missing."
            ),
        }

    except Exception as error:

        return {
            "connected": False,
            "ready": False,
            "endpoint": DYNAMODB_ENDPOINT,
            "tables": [],
            "missing_tables": REQUIRED_TABLES.copy(),
            "message": str(error),
        }


# =========================================================
# OPERATIONAL EVENT LOGGING
# =========================================================

def build_event(
    event_type,
    description,
    plan_id=None,
    details=None,
):
    """Build an operational event record."""

    return {
        "event_id": generate_id("EVT"),
        "event_type": event_type,
        "description": description,
        "plan_id": plan_id or "",
        "details": details or {},
        "created_at": utc_now(),
        "source": "FeastRescue",
    }


def log_event(
    event_type,
    description,
    plan_id=None,
    details=None,
):
    """Store an operational event in DynamoDB."""

    event = build_event(
        event_type,
        description,
        plan_id,
        details,
    )

    table = get_dynamodb().Table(
        EVENTS_TABLE
    )

    table.put_item(
        Item=to_dynamodb_value(event),
        ConditionExpression=(
            "attribute_not_exists(event_id)"
        ),
    )

    return event["event_id"]


# =========================================================
# ATOMIC OPTIMIZATION PLAN STORAGE
# =========================================================

def save_optimization_plan(
    baseline_metrics,
    optimized_metrics,
    assignments,
    reference_time=None,
    plan_id=None,
):
    """
    Atomically save an optimization plan, proposed
    assignments, and an operational event.

    Saving a plan does not reserve or dispatch food.
    """

    plan_id = plan_id or generate_id("PLAN")

    created_at = utc_now()

    if hasattr(assignments, "to_dict"):

        assignment_records = assignments.to_dict(
            orient="records"
        )

    else:

        assignment_records = list(assignments)

    # DynamoDB transactions support up to 100 actions.
    # Two actions are reserved for the plan and event.

    if len(assignment_records) > 98:

        raise ValueError(
            "A plan cannot contain more than 98 "
            "assignments in this prototype."
        )

    baseline_meals = int(
        baseline_metrics.get(
            "allocated_meals",
            0,
        )
    )

    optimized_meals = int(
        optimized_metrics.get(
            "allocated_meals",
            0,
        )
    )

    additional_meals = (
        optimized_meals - baseline_meals
    )

    improvement = (
        additional_meals / baseline_meals * 100
        if baseline_meals > 0
        else None
    )

    plan = {
        "plan_id": plan_id,
        "created_at": created_at,
        "reference_time": (
            str(reference_time)
            if reference_time is not None
            else created_at
        ),
        "status": "PROPOSED",
        "algorithm": "CP-SAT",
        "baseline_metrics": baseline_metrics,
        "optimized_metrics": optimized_metrics,
        "baseline_meals": baseline_meals,
        "optimized_meals": optimized_meals,
        "additional_meals": additional_meals,
        "improvement_percent": improvement,
        "assignment_count": len(assignment_records),
        "solver_status": optimized_metrics.get(
            "solver_status",
            "UNKNOWN",
        ),
        "environment": "DynamoDB Local",
    }

    # Start the atomic transaction with the plan.

    transaction_items = [
        {
            "Put": {
                "TableName": PLANS_TABLE,
                "Item": serialize_item(plan),
                "ConditionExpression": (
                    "attribute_not_exists(plan_id)"
                ),
            }
        }
    ]

    # Add every proposed rescue assignment.

    for index, record in enumerate(
        assignment_records,
        start=1,
    ):

        assignment = {
            "assignment_id": (
                f"{plan_id}-A{index:03d}"
            ),
            "plan_id": plan_id,
            "donation_id": str(
                record["donation_id"]
            ),
            "shelter_id": str(
                record["shelter_id"]
            ),
            "volunteer_id": str(
                record["volunteer_id"]
            ),
            "allocated_meals": int(
                record["allocated_meals"]
            ),
            "distance_km": record.get(
                "distance_km",
                0,
            ),
            "estimated_minutes": record.get(
                "estimated_minutes",
                0,
            ),
            "urgency": record.get(
                "urgency",
                "Unknown",
            ),
            "allocation_reason": record.get(
                "allocation_reason",
                "",
            ),
            "status": "PROPOSED",
            "created_at": created_at,
        }

        transaction_items.append(
            {
                "Put": {
                    "TableName": ASSIGNMENTS_TABLE,
                    "Item": serialize_item(
                        assignment
                    ),
                    "ConditionExpression": (
                        "attribute_not_exists(assignment_id)"
                    ),
                }
            }
        )

    # Add the corresponding audit event.

    event = build_event(
        event_type="PLAN_CREATED",
        description=(
            "Optimization plan saved to DynamoDB."
        ),
        plan_id=plan_id,
        details={
            "baseline_meals": baseline_meals,
            "optimized_meals": optimized_meals,
            "assignment_count": len(
                assignment_records
            ),
        },
    )

    transaction_items.append(
        {
            "Put": {
                "TableName": EVENTS_TABLE,
                "Item": serialize_item(event),
                "ConditionExpression": (
                    "attribute_not_exists(event_id)"
                ),
            }
        }
    )

    # IMPORTANT FIX:
    # Use an independent low-level client.
    # Do not use get_dynamodb().meta.client here.

    client = get_dynamodb_client()

    client.transact_write_items(
        TransactItems=transaction_items
    )

    return {
        "success": True,
        "plan_id": plan_id,
        "assignments_saved": len(
            assignment_records
        ),
        "optimized_meals": optimized_meals,
        "message": (
            "Proposed rescue plan saved successfully."
        ),
    }


# =========================================================
# RECORD RETRIEVAL
# =========================================================

def scan_table(table_name):
    """Retrieve records with DynamoDB pagination."""

    table = get_dynamodb().Table(
        table_name
    )

    response = table.scan(
        ConsistentRead=True
    )

    items = response.get(
        "Items",
        [],
    )

    while "LastEvaluatedKey" in response:

        response = table.scan(
            ExclusiveStartKey=(
                response["LastEvaluatedKey"]
            ),
            ConsistentRead=True,
        )

        items.extend(
            response.get("Items", [])
        )

    return [
        from_dynamodb_value(item)
        for item in items
    ]


def get_saved_plans():
    """Retrieve optimization history."""

    plans = scan_table(
        PLANS_TABLE
    )

    return sorted(
        plans,
        key=lambda item: item.get(
            "created_at",
            "",
        ),
        reverse=True,
    )


def get_plan(plan_id):
    """Retrieve one saved optimization plan."""

    table = get_dynamodb().Table(
        PLANS_TABLE
    )

    response = table.get_item(
        Key={"plan_id": plan_id},
        ConsistentRead=True,
    )

    return from_dynamodb_value(
        response.get("Item")
    )


def get_saved_assignments(plan_id=None):
    """Retrieve proposed rescue assignments."""

    assignments = scan_table(
        ASSIGNMENTS_TABLE
    )

    if plan_id is not None:

        assignments = [
            item
            for item in assignments
            if item.get("plan_id") == plan_id
        ]

    return assignments


def get_operational_events(plan_id=None):
    """Retrieve operational event history."""

    events = scan_table(
        EVENTS_TABLE
    )

    if plan_id is not None:

        events = [
            item
            for item in events
            if item.get("plan_id") == plan_id
        ]

    return sorted(
        events,
        key=lambda item: item.get(
            "created_at",
            "",
        ),
        reverse=True,
    )


# =========================================================
# DATABASE SUMMARY
# =========================================================

def get_aws_database_summary():
    """Return actual record counts from DynamoDB."""

    return {
        "plans": len(
            get_saved_plans()
        ),
        "assignments": len(
            get_saved_assignments()
        ),
        "events": len(
            get_operational_events()
        ),
        "environment": "Amazon DynamoDB Local",
        "endpoint": DYNAMODB_ENDPOINT,
    }


# =========================================================
# STANDALONE CONNECTION TEST
# =========================================================

if __name__ == "__main__":

    print("=" * 60)
    print("FEASTRESCUE - AWS DATABASE CONNECTION")
    print("=" * 60)

    connection = check_aws_connection()

    print(
        "Connected:",
        connection["connected"],
    )

    print(
        "Ready:",
        connection["ready"],
    )

    print(
        "Endpoint:",
        connection["endpoint"],
    )

    print(
        "Message:",
        connection["message"],
    )

    print("\nAvailable tables:")

    for table_name in connection["tables"]:

        print(" -", table_name)

    if connection["ready"]:

        print("\nDatabase summary:")

        summary = get_aws_database_summary()

        for key, value in summary.items():

            print(f"{key}: {value}")

    print("=" * 60)

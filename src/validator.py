from datetime import datetime, timezone
import math
import pandas as pd


def parse_datetime(value):
    timestamp = pd.Timestamp(value)

    if pd.isna(timestamp):
        raise ValueError("Missing timestamp.")

    if timestamp.tzinfo is None:
        raise ValueError("Timestamp must include a timezone.")

    return timestamp.to_pydatetime()


def is_verified(value):
    return str(value).strip().lower() in {
        "true", "1", "yes"
    }


def validate_donation(donation, current_time=None):
    now = current_time or datetime.now(timezone.utc)
    reasons = []

    try:
        quantity = float(donation.get("quantity", 0))

        if (
            not math.isfinite(quantity)
            or quantity <= 0
            or not quantity.is_integer()
        ):
            reasons.append("Invalid meal quantity.")
    except (TypeError, ValueError, OverflowError):
        reasons.append("Invalid meal quantity.")

    if not is_verified(
        donation.get("handling_verified", False)
    ):
        reasons.append(
            "Food handling has not been verified."
        )

    if not is_verified(
        donation.get("packaging_verified", False)
    ):
        reasons.append(
            "Food packaging has not been verified."
        )

    try:
        prepared_at = parse_datetime(
            donation.get("prepared_at")
        )

        deadline = parse_datetime(
            donation.get("pickup_deadline")
        )

        if prepared_at > now:
            reasons.append(
                "Preparation time is in the future."
            )

        if deadline <= prepared_at:
            reasons.append(
                "Deadline must be after preparation time."
            )

        if deadline <= now:
            reasons.append(
                "Declared pickup deadline has expired."
            )

    except (TypeError, ValueError, OverflowError):
        reasons.append(
            "Missing or invalid preparation/deadline information."
        )

    if donation.get("status") != "Available":
        reasons.append(
            "Donation is not currently available."
        )

    try:
        latitude = float(donation["latitude"])
        longitude = float(donation["longitude"])

        if not (
            -90 <= latitude <= 90
            and -180 <= longitude <= 180
        ):
            reasons.append("Invalid location coordinates.")

    except (KeyError, TypeError, ValueError):
        reasons.append("Missing or invalid location.")

    if not str(donation.get("food_type", "")).strip():
        reasons.append("Food type is missing.")

    return {
        "donation_id": donation.get("donation_id", "Unknown"),
        "eligible": len(reasons) == 0,
        "validation_status": (
            "Eligible" if not reasons else "Rejected"
        ),
        "reasons": reasons,
    }


def validate_all_donations(donations, current_time=None):
    now = current_time or datetime.now(timezone.utc)
    results = []

    for _, donation in donations.iterrows():
        result = validate_donation(
            donation.to_dict(),
            current_time=now
        )

        results.append({
            "donation_id": result["donation_id"],
            "eligible": result["eligible"],
            "validation_status": result["validation_status"],
            "rejection_reasons": (
                " | ".join(result["reasons"])
                if result["reasons"]
                else "All eligibility checks passed"
            )
        })

    return pd.DataFrame(
        results,
        columns=[
            "donation_id",
            "eligible",
            "validation_status",
            "rejection_reasons"
        ]
    )


def get_eligible_donations(donations, current_time=None):
    validation = validate_all_donations(
        donations, current_time
    )

    eligible_ids = validation.loc[
        validation["eligible"] == True,
        "donation_id"
    ]

    return donations[
        donations["donation_id"].isin(eligible_ids)
    ].copy()


if __name__ == "__main__":
    from database import get_donations

    donations = get_donations()
    results = validate_all_donations(donations)

    eligible_count = int(results["eligible"].sum())
    rejected_count = len(results) - eligible_count

    print("=" * 65)
    print("FEASTRESCUE DONATION ELIGIBILITY REPORT")
    print("=" * 65)

    print(f"Total donations   : {len(results)}")
    print(f"Eligible donations: {eligible_count}")
    print(f"Rejected donations: {rejected_count}")

    print("-" * 65)

    for _, row in results.iterrows():
        print(
            f"{row['donation_id']} | "
            f"{row['validation_status']} | "
            f"{row['rejection_reasons']}"
        )

    print("=" * 65)

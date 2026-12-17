from datetime import datetime, timedelta, timezone

from src.validator import validate_donation


NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


def create_valid_donation():
    return {
        "donation_id": "TEST001",
        "food_type": "Vegetarian meals",
        "quantity": 100,
        "latitude": 16.5062,
        "longitude": 80.6480,
        "prepared_at": (
            NOW - timedelta(minutes=30)
        ).isoformat(),
        "pickup_deadline": (
            NOW + timedelta(hours=2)
        ).isoformat(),
        "handling_verified": True,
        "packaging_verified": True,
        "status": "Available"
    }


def test_valid_donation():
    donation = create_valid_donation()
    result = validate_donation(donation, NOW)

    assert result["eligible"] is True


def test_expired_donation():
    donation = create_valid_donation()
    donation["pickup_deadline"] = (
        NOW - timedelta(minutes=10)
    ).isoformat()

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False
    assert any(
        "expired" in reason.lower()
        for reason in result["reasons"]
    )


def test_unverified_handling():
    donation = create_valid_donation()
    donation["handling_verified"] = False

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_unverified_packaging():
    donation = create_valid_donation()
    donation["packaging_verified"] = False

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_zero_quantity():
    donation = create_valid_donation()
    donation["quantity"] = 0

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_negative_quantity():
    donation = create_valid_donation()
    donation["quantity"] = -50

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_unavailable_donation():
    donation = create_valid_donation()
    donation["status"] = "Delivered"

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_invalid_coordinates():
    donation = create_valid_donation()
    donation["latitude"] = 999

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_future_preparation_time():
    donation = create_valid_donation()
    donation["prepared_at"] = (
        NOW + timedelta(minutes=30)
    ).isoformat()

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_multiple_rejection_reasons():
    donation = create_valid_donation()
    donation["quantity"] = 0
    donation["handling_verified"] = False
    donation["packaging_verified"] = False

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False
    assert len(result["reasons"]) >= 3


def test_missing_deadline():
    donation = create_valid_donation()
    donation["pickup_deadline"] = None

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False


def test_string_false_verification():
    donation = create_valid_donation()
    donation["handling_verified"] = "False"

    result = validate_donation(donation, NOW)

    assert result["eligible"] is False

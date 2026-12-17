import math
from datetime import datetime, timezone
from src.validator import parse_datetime, is_verified


EARTH_RADIUS_KM = 6371.0

ROAD_DISTANCE_FACTOR = 1.3

PICKUP_MINUTES = 10
DROPOFF_MINUTES = 5

VEHICLE_SPEEDS = {
    "Bike": 25,
    "Auto": 20,
    "Car": 30,
}

URGENCY_WEIGHTS = {
    "High": 3,
    "Medium": 2,
    "Low": 1,
}


def haversine_distance(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(
        math.radians,
        [lat1, lon1, lat2, lon2]
    )

    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(delta_lon / 2) ** 2
    )

    a = min(1.0, max(0.0, a))

    c = 2 * math.asin(math.sqrt(a))

    return EARTH_RADIUS_KM * c


def estimate_road_distance(lat1, lon1, lat2, lon2):
    return (
        haversine_distance(lat1, lon1, lat2, lon2)
        * ROAD_DISTANCE_FACTOR
    )


def estimate_travel_minutes(distance_km, vehicle_type):
    speed = VEHICLE_SPEEDS.get(vehicle_type, 20)

    return (distance_km / speed) * 60


def calculate_journey(volunteer, donation, shelter):
    vehicle = volunteer["vehicle_type"]

    pickup_distance = estimate_road_distance(
        volunteer["latitude"],
        volunteer["longitude"],
        donation["latitude"],
        donation["longitude"]
    )

    delivery_distance = estimate_road_distance(
        donation["latitude"],
        donation["longitude"],
        shelter["latitude"],
        shelter["longitude"]
    )

    pickup_travel = estimate_travel_minutes(
        pickup_distance, vehicle
    )

    delivery_travel = estimate_travel_minutes(
        delivery_distance, vehicle
    )

    pickup_completion = (
        pickup_travel + PICKUP_MINUTES
    )

    total_minutes = (
        pickup_completion
        + delivery_travel
        + DROPOFF_MINUTES
    )

    return {
        "pickup_distance_km": pickup_distance,
        "delivery_distance_km": delivery_distance,
        "total_distance_km": (
            pickup_distance + delivery_distance
        ),
        "pickup_minutes": pickup_completion,
        "total_minutes": total_minutes,
    }


def remaining_minutes(deadline, current_time=None):
    now = current_time or datetime.now(timezone.utc)

    deadline = parse_datetime(deadline)

    return (deadline - now).total_seconds() / 60


def is_food_compatible(donation, shelter):
    food_type = str(
        donation["food_type"]
    ).strip().lower()

    if food_type == "non-vegetarian meals":
        return is_verified(
            shelter["accepts_non_veg"]
        )

    return True


def get_remaining_demand(shelter):
    demand = int(shelter["meal_demand"])
    capacity = int(shelter["receiving_capacity"])
    received = int(shelter.get("received_meals", 0))

    return max(
        0,
        min(demand, capacity) - received
    )


def is_shelter_available(shelter):
    return (
        is_verified(shelter["available"])
        and get_remaining_demand(shelter) > 0
    )


def is_volunteer_available(volunteer):
    return (
        is_verified(volunteer["available"])
        and volunteer["status"] == "Idle"
        and int(volunteer["meal_capacity"]) > 0
    )


def is_journey_feasible(
    volunteer,
    donation,
    shelter,
    current_time=None
):
    journey = calculate_journey(
        volunteer, donation, shelter
    )

    minutes_left = remaining_minutes(
        donation["pickup_deadline"],
        current_time
    )

    # Enforce the declared pickup deadline.
    # This is not a certified food safety deadline.
    feasible = (
        minutes_left > 0
        and journey["pickup_minutes"] <= minutes_left
    )

    return feasible, journey


if __name__ == "__main__":
    distance = haversine_distance(
        16.4995, 80.6480,
        16.5300, 80.6650
    )

    road_distance = estimate_road_distance(
        16.4995, 80.6480,
        16.5300, 80.6650
    )

    print("FEASTRESCUE DISTANCE ENGINE")
    print("-" * 45)

    print(
        f"Straight-line distance: {distance:.2f} km"
    )

    print(
        f"Estimated road distance: {road_distance:.2f} km"
    )

    print(
        f"Estimated car travel time: "
        f"{estimate_travel_minutes(road_distance, 'Car'):.2f} minutes"
    )

    print("Distance engine is ready!")

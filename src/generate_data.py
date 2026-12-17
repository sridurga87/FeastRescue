from pathlib import Path
from datetime import datetime, timedelta, timezone
import random
import pandas as pd


# Reproducible synthetic demonstration data
random.seed(42)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime.now(IST).replace(microsecond=0)


# Approximate demonstration coordinates
LOCATIONS = {
    "Benz Circle": (16.4995, 80.6480),
    "Patamata": (16.5000, 80.6600),
    "Governorpet": (16.5100, 80.6300),
    "Auto Nagar": (16.5050, 80.6700),
    "Gunadala": (16.5300, 80.6650),
    "Moghalrajpuram": (16.5150, 80.6500),
    "Bhavanipuram": (16.5300, 80.5900),
    "One Town": (16.5200, 80.6100),
    "Kanuru": (16.4900, 80.6900),
    "Poranki": (16.4800, 80.7100),
}


FOOD_TYPES = [
    "Vegetarian meals",
    "Rice and curry",
    "Packed meals",
    "Breakfast meals",
    "Non-vegetarian meals",
]


EVENT_TYPES = [
    "Winter Wedding",
    "Community Festival",
    "Corporate Celebration",
    "Family Function",
    "Christmas Gathering",
]


def generate_donations(count=25):
    donations = []

    for i in range(1, count + 1):
        location = random.choice(list(LOCATIONS))
        latitude, longitude = LOCATIONS[location]

        prepared_at = NOW - timedelta(
            minutes=random.randint(20, 180)
        )

        # Simulated donor-declared deadline.
        # Not a scientifically determined safety limit.
        deadline = NOW + timedelta(
            minutes=random.randint(45, 240)
        )

        if i % 8 == 0:
            deadline = NOW - timedelta(minutes=15)

        donations.append({
            "donation_id": f"D{i:03d}",
            "donor_name": f"Demo Event Donor {i}",
            "event_type": random.choice(EVENT_TYPES),
            "food_type": random.choice(FOOD_TYPES),
            "quantity": random.randint(30, 200),
            "location": location,
            "latitude": latitude,
            "longitude": longitude,
            "prepared_at": prepared_at.isoformat(),
            "pickup_deadline": deadline.isoformat(),
            "handling_verified": i % 7 != 0,
            "packaging_verified": i % 9 != 0,
            "status": "Available",
        })

    return pd.DataFrame(donations)


def generate_shelters(count=15):
    shelters = []

    for i in range(1, count + 1):
        location = random.choice(list(LOCATIONS))
        latitude, longitude = LOCATIONS[location]

        demand = random.randint(30, 150)

        shelters.append({
            "shelter_id": f"S{i:03d}",
            "shelter_name": f"Demo Community Shelter {i}",
            "location": location,
            "latitude": latitude,
            "longitude": longitude,
            "meal_demand": demand,
            "receiving_capacity": demand + random.randint(0, 30),
            "urgency": random.choice([
                "High", "Medium", "Low"
            ]),
            "accepts_non_veg": i % 3 != 0,
            "available": i % 10 != 0,
            "received_meals": 0,
        })

    return pd.DataFrame(shelters)


def generate_volunteers(count=12):
    volunteers = []

    for i in range(1, count + 1):
        location = random.choice(list(LOCATIONS))
        latitude, longitude = LOCATIONS[location]

        vehicle = random.choice([
            "Bike", "Auto", "Car"
        ])

        capacity = {
            "Bike": 40,
            "Auto": 100,
            "Car": 150,
        }[vehicle]

        volunteers.append({
            "volunteer_id": f"V{i:03d}",
            "volunteer_name": f"Demo Volunteer {i}",
            "location": location,
            "latitude": latitude,
            "longitude": longitude,
            "vehicle_type": vehicle,
            "meal_capacity": capacity,
            "available": i % 5 != 0,
            "status": "Idle" if i % 5 != 0 else "Unavailable",
        })

    return pd.DataFrame(volunteers)


def main():
    donations = generate_donations()
    shelters = generate_shelters()
    volunteers = generate_volunteers()

    donations.to_csv(
        DATA_DIR / "donations.csv", index=False
    )

    shelters.to_csv(
        DATA_DIR / "shelters.csv", index=False
    )

    volunteers.to_csv(
        DATA_DIR / "volunteers.csv", index=False
    )

    print("=" * 55)
    print("FEASTRESCUE - DATA GENERATION COMPLETE")
    print("=" * 55)

    print(f"Donations generated : {len(donations)}")
    print(f"Shelters generated  : {len(shelters)}")
    print(f"Volunteers generated: {len(volunteers)}")

    print("-" * 55)

    print(
        f"Total surplus meals : "
        f"{donations['quantity'].sum()}"
    )

    print(
        f"Total meal demand   : "
        f"{shelters['meal_demand'].sum()}"
    )

    print(
        f"Available volunteers: "
        f"{volunteers['available'].sum()}"
    )

    print(
        f"Unverified handling : "
        f"{(~donations['handling_verified']).sum()}"
    )

    print(
        f"Unverified packaging: "
        f"{(~donations['packaging_verified']).sum()}"
    )

    expired = (
        pd.to_datetime(donations["pickup_deadline"])
        < NOW
    ).sum()

    print(f"Expired donations   : {expired}")

    print("-" * 55)
    print(f"Files saved in: {DATA_DIR}")
    print("=" * 55)


if __name__ == "__main__":
    main()

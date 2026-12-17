import sqlite3
from pathlib import Path
import pandas as pd
import uuid
from datetime import datetime, timezone


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "feastrescue.db"

TABLES = {"donations", "shelters", "volunteers", "assignments"}


def get_connection():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize_database():
    conn = get_connection()

    try:
        with conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS donations (
                    donation_id TEXT PRIMARY KEY,
                    donor_name TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    food_type TEXT NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    location TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    prepared_at TEXT NOT NULL,
                    pickup_deadline TEXT NOT NULL,
                    handling_verified INTEGER NOT NULL,
                    packaging_verified INTEGER NOT NULL,
                    status TEXT DEFAULT 'Available'
                );

                CREATE TABLE IF NOT EXISTS shelters (
                    shelter_id TEXT PRIMARY KEY,
                    shelter_name TEXT NOT NULL,
                    location TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    meal_demand INTEGER NOT NULL,
                    receiving_capacity INTEGER NOT NULL,
                    urgency TEXT NOT NULL,
                    accepts_non_veg INTEGER NOT NULL,
                    available INTEGER NOT NULL,
                    received_meals INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS volunteers (
                    volunteer_id TEXT PRIMARY KEY,
                    volunteer_name TEXT NOT NULL,
                    location TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    vehicle_type TEXT NOT NULL,
                    meal_capacity INTEGER NOT NULL,
                    available INTEGER NOT NULL,
                    status TEXT DEFAULT 'Idle'
                );

                CREATE TABLE IF NOT EXISTS assignments (
                    assignment_id TEXT PRIMARY KEY,
                    donation_id TEXT NOT NULL,
                    shelter_id TEXT NOT NULL,
                    volunteer_id TEXT,
                    allocated_meals INTEGER NOT NULL
                        CHECK(allocated_meals > 0),
                    distance_km REAL NOT NULL,
                    estimated_minutes REAL NOT NULL,
                    status TEXT DEFAULT 'Pending',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(donation_id)
                        REFERENCES donations(donation_id),
                    FOREIGN KEY(shelter_id)
                        REFERENCES shelters(shelter_id),
                    FOREIGN KEY(volunteer_id)
                        REFERENCES volunteers(volunteer_id)
                );
            """)
    finally:
        conn.close()

    print("Database tables initialized successfully.")


def seed_database():
    initialize_database()
    conn = get_connection()

    try:
        with conn:
            for table in ["donations", "shelters", "volunteers"]:
                file_path = DATA_DIR / f"{table}.csv"

                if not file_path.exists():
                    raise FileNotFoundError(
                        f"Missing dataset: {file_path}"
                    )

                df = pd.read_csv(file_path)

                columns = list(df.columns)
                column_names = ", ".join(columns)
                placeholders = ", ".join(
                    ["?"] * len(columns)
                )

                records = list(
                    df.itertuples(index=False, name=None)
                )

                conn.executemany(
                    f"INSERT OR IGNORE INTO {table} "
                    f"({column_names}) VALUES ({placeholders})",
                    records
                )

                count = conn.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]

                print(f"{table}: {count} records")
    finally:
        conn.close()


def get_table(table_name):
    if table_name not in TABLES:
        raise ValueError("Invalid table name.")

    conn = get_connection()

    try:
        return pd.read_sql_query(
            f"SELECT * FROM {table_name}", conn
        )
    finally:
        conn.close()


def get_donations():
    return get_table("donations")


def get_shelters():
    return get_table("shelters")


def get_volunteers():
    return get_table("volunteers")


def get_assignments():
    return get_table("assignments")


def insert_record(table_name, record):
    if table_name not in TABLES:
        raise ValueError("Invalid table name.")

    conn = get_connection()

    try:
        valid_columns = {
            row["name"]
            for row in conn.execute(
                f"PRAGMA table_info({table_name})"
            )
        }

        if not record or not set(record).issubset(valid_columns):
            raise ValueError("Invalid record columns.")

        columns = ", ".join(record.keys())
        placeholders = ", ".join(["?"] * len(record))

        with conn:
            conn.execute(
                f"INSERT INTO {table_name} "
                f"({columns}) VALUES ({placeholders})",
                tuple(record.values())
            )
    finally:
        conn.close()


def add_donation(record):
    record = dict(record)
    record.setdefault(
        "donation_id", f"D-{uuid.uuid4().hex[:10]}"
    )
    record.setdefault("status", "Available")

    insert_record("donations", record)
    return record["donation_id"]


def add_shelter(record):
    record = dict(record)
    record.setdefault(
        "shelter_id", f"S-{uuid.uuid4().hex[:10]}"
    )
    record.setdefault("received_meals", 0)

    insert_record("shelters", record)
    return record["shelter_id"]


def add_volunteer(record):
    record = dict(record)
    record.setdefault(
        "volunteer_id", f"V-{uuid.uuid4().hex[:10]}"
    )
    record.setdefault("status", "Idle")

    insert_record("volunteers", record)
    return record["volunteer_id"]


def database_summary():
    donations = get_donations()
    shelters = get_shelters()
    volunteers = get_volunteers()
    assignments = get_assignments()

    return {
        "total_donations": len(donations),
        "total_shelters": len(shelters),
        "total_volunteers": len(volunteers),
        "total_surplus_meals": int(
            donations["quantity"].sum()
        ),
        "total_meal_demand": int(
            shelters["meal_demand"].sum()
        ),
        "available_volunteers": int(
            volunteers["available"].sum()
        ),
        "total_assignments": len(assignments),
    }


if __name__ == "__main__":
    print("=" * 55)
    print("FEASTRESCUE DATABASE INITIALIZATION")
    print("=" * 55)

    seed_database()

    print("\nDATABASE SUMMARY")
    print("-" * 55)

    for key, value in database_summary().items():
        print(f"{key}: {value}")

    print("-" * 55)
    print(f"Database location: {DB_PATH}")
    print("Database is ready!")

from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import closing
import sqlite3
import re
import uuid

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.database import (
    seed_database,
    get_connection,
    DB_PATH,
    get_donations,
    get_shelters,
    get_volunteers,
    get_assignments,
    add_donation,
    add_shelter,
    add_volunteer,
)

from src.validator import validate_all_donations
from src.baseline import baseline_allocate
from src.allocator import optimized_allocate
from src.utils import get_remaining_demand, is_shelter_available, is_volunteer_available
from src.delivery_manager import (
    get_planning_snapshot, reserve_plan, update_delivery, get_delivery_events,
)
from src.delivery_sync import sync_delivery_events
from src.aws_database import (
    check_aws_connection,
    generate_id,
    save_optimization_plan,
    get_plan,
    get_saved_plans,
    get_saved_assignments,
    get_operational_events,
)


# ==================================================
# PAGE CONFIGURATION
# ==================================================

st.set_page_config(
    page_title="FeastRescue | WinterNova",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

BASE_DIR = Path(__file__).resolve().parent

IST = timezone(timedelta(hours=5, minutes=30))

GREEN = "#237A57"
DARK_GREEN = "#123C32"
GOLD = "#D4A853"
GRAY = "#94A3B8"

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
    "Other",
]


# ==================================================
# CUSTOM DESIGN
# ==================================================

st.markdown("""
<style>

.block-container {
    padding-top: 4rem;
    padding-bottom: 3rem;
    max-width: 1450px;
}

[data-testid="stSidebar"] {
    background-color: #E8F0EB;
}

[data-testid="stMetric"] {
    background-color: #FFFFFF;
    border: 1px solid #DDE8E0;
    border-radius: 16px;
    padding: 20px;
    box-shadow: 0 4px 12px rgba(18,60,50,0.04);
}

[data-testid="stMetricValue"] {
    color: #123C32;
    font-weight: 700;
}

.stButton > button {
    background-color: #237A57;
    color: white;
    border-radius: 10px;
    border: none;
    font-weight: 600;
    min-height: 44px;
}

.stButton > button:hover {
    background-color: #185D41;
    color: white;
}

.hero {
    background: linear-gradient(
        120deg, #123C32, #237A57
    );
    padding: 32px;
    border-radius: 20px;
    color: white;
    margin-bottom: 24px;
}

.hero h1 {
    color: white;
    margin: 0;
    font-size: 38px;
}

.hero p {
    color: #D5EDE0;
    font-size: 16px;
    margin-top: 10px;
}

.eyebrow {
    color: #D4A853;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 2px;
}

.section-label {
    color: #237A57;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 1.5px;
    text-transform: uppercase;
}

.footer {
    text-align: center;
    color: #718078;
    font-size: 12px;
    padding-top: 25px;
    border-top: 1px solid #DDE8E0;
    margin-top: 40px;
}

</style>
""", unsafe_allow_html=True)


# ==================================================
# DATABASE AND SESSION STATE
# ==================================================

if "database_ready" not in st.session_state:
    seed_database()
    st.session_state.database_ready = True

if "allocation_results" not in st.session_state:
    st.session_state.allocation_results = None

donations = get_donations()
shelters = get_shelters()
volunteers = get_volunteers()

now = datetime.now(timezone.utc)

validation = validate_all_donations(
    donations, current_time=now
)

eligible_ids = validation.loc[
    validation["eligible"],
    "donation_id"
]

eligible_donations = donations[
    donations["donation_id"].isin(eligible_ids)
]


# ==================================================
# HELPER FUNCTIONS
# ==================================================

def page_header(title, description):
    st.markdown(
        '<div class="section-label">'
        'FeastRescue Workspace</div>',
        unsafe_allow_html=True
    )

    st.title(title)
    st.caption(description)


def style_chart(fig, height=350):
    fig.update_layout(
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=DARK_GREEN),
        margin=dict(l=20, r=20, t=35, b=20),
        legend_title_text="",
    )

    return fig


def invalidate_plan():
    st.session_state.allocation_results = None


def load_saved_benchmark():
    folder = BASE_DIR / "results" / "day1_benchmark"

    baseline_path = folder / "baseline_metrics.csv"
    optimized_path = folder / "optimized_metrics.csv"

    if (
        baseline_path.exists()
        and optimized_path.exists()
    ):
        baseline = pd.read_csv(
            baseline_path
        ).iloc[0].to_dict()

        optimized = pd.read_csv(
            optimized_path
        ).iloc[0].to_dict()

        return baseline, optimized

    return None, None


@st.cache_data(ttl=10, show_spinner=False)
def aws_health():
    """Short-lived check so a disconnected local server does not block every interaction."""
    return check_aws_connection()


def load_demo_snapshot():
    """Read the original synthetic CSVs at the archived benchmark time.

    No SQLite rows, CSVs or benchmark files are modified.
    """
    baseline, optimized = load_saved_benchmark()
    if baseline is None or optimized is None:
        raise ValueError("The preserved Day 1 benchmark is missing.")
    reference_time = pd.Timestamp(baseline["reference_time"])
    if pd.isna(reference_time) or reference_time.tzinfo is None:
        raise ValueError("The benchmark reference time is invalid.")
    if reference_time != pd.Timestamp(optimized["reference_time"]):
        raise ValueError("Benchmark timestamps do not match.")
    frames = [
        pd.read_csv(BASE_DIR / "data" / f"{table}.csv")
        for table in ("donations", "shelters", "volunteers")
    ]
    return (*frames, reference_time.to_pydatetime())


def create_delivery_sandbox():
    """Copy ONLY table schemas and synthetic CSV data into a new database."""
    d, s, v, archived_time = load_demo_snapshot()
    anchor = datetime.now(timezone.utc)
    shift = pd.Timestamp(anchor) - pd.Timestamp(archived_time)
    for column in ("prepared_at", "pickup_deadline"):
        timestamps = pd.to_datetime(d[column], utc=True, errors="raise")
        d[column] = (timestamps + shift).map(lambda stamp: stamp.isoformat())
    sandbox_id = uuid.uuid4().hex
    path = BASE_DIR / "data" / f"delivery_sandbox_{sandbox_id}.db"
    if path.exists() or path.resolve() == Path(DB_PATH).resolve():
        raise ValueError("Sandbox path collision.")
    try:
        with closing(get_connection()) as source, closing(sqlite3.connect(path)) as target:
            target.execute("PRAGMA foreign_keys = ON")
            for name in ("donations", "shelters", "volunteers", "assignments"):
                row = source.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)
                ).fetchone()
                if not row or not row[0]:
                    raise ValueError(f"Missing core schema: {name}")
                target.execute(row[0])
            for name, data in (("donations", d), ("shelters", s), ("volunteers", v)):
                data.to_sql(name, target, if_exists="append", index=False)
            target.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return {"id": sandbox_id, "path": str(path), "created_at": anchor.isoformat()}


def sandbox_db():
    """Only use the current session's explicitly isolated synthetic database."""
    info = st.session_state.get("delivery_sandbox")
    if not info:
        raise ValueError("Create a delivery sandbox first.")
    expected = (BASE_DIR / "data" / f"delivery_sandbox_{info['id']}.db").resolve()
    path = Path(info["path"]).resolve()
    if path != expected or path == Path(DB_PATH).resolve() or not path.is_file():
        raise ValueError("Invalid or missing sandbox database.")
    return path


def sandbox_controls():
    st.warning("SIMULATION ONLY — no real pickups or deliveries. Inventory and status changes stay in a separate synthetic database.")
    info = st.session_state.get("delivery_sandbox")
    if info:
        st.caption(f"Sandbox created: {info['created_at']} | ID: {info['id'][:8]}")
    # Reopen a previously created sandbox after restarting Streamlit.
    candidates = {}
    for path in (BASE_DIR / "data").glob("delivery_sandbox_*.db"):
        match = re.fullmatch(r"delivery_sandbox_([0-9a-f]{32})\.db", path.name)
        if match and path.is_file() and not path.is_symlink() and path.resolve() != Path(DB_PATH).resolve():
            candidates[match.group(1)] = path
    if candidates:
        ordered = sorted(candidates, key=lambda key: candidates[key].stat().st_mtime, reverse=True)
        selected = st.selectbox("Existing delivery sandbox", ordered,
                                format_func=lambda key: f"{key[:8]} · {datetime.fromtimestamp(candidates[key].stat().st_mtime).strftime('%Y-%m-%d %H:%M')}")
        if st.button("Open selected sandbox"):
            st.session_state.delivery_sandbox = {
                "id": selected, "path": str(candidates[selected]),
                "created_at": "Previously created (reopened)",
            }
            invalidate_plan()
            st.rerun()
    if st.button("Create new synthetic delivery sandbox", use_container_width=True):
        try:
            st.session_state.delivery_sandbox = create_delivery_sandbox()
            invalidate_plan()
            st.rerun()
        except Exception as error:
            st.error(f"Sandbox creation failed: {error}")
    if not st.session_state.get("delivery_sandbox"):
        st.info("Create a sandbox above to start the simulated workflow.")
        return False
    return True


def persist_proposal(result):
    """A stable ID per solver run prevents repeated writes on UI reruns."""
    plan_id = result["plan_id"]
    existing = get_plan(plan_id)
    if existing is not None:
        return existing["plan_id"]
    try:
        saved = save_optimization_plan(
            baseline_metrics=result["baseline_metrics"],
            optimized_metrics=result["optimized_metrics"],
            assignments=result["optimized_plan"],
            reference_time=result["reference_time"],
            plan_id=plan_id,
        )
        if not saved.get("success"):
            raise RuntimeError("Plan storage was not confirmed.")
        return saved["plan_id"]
    except Exception:
        # If the server committed but the response was lost, recover by ID.
        if get_plan(plan_id) is not None:
            return plan_id
        raise


def render_aws_history():
    page_header(
        "AWS Rescue History",
        "Persistent proposed plans, assignments and operational events."
    )
    st.caption("Amazon DynamoDB Local · 127.0.0.1:8000")
    st.info("Saved plans are historical proposals, not reservations or deliveries.")
    if not aws_connection["ready"]:
        st.warning("Start DynamoDB Local in Terminal 2, then refresh the connection.")
        return

    try:
        plans = get_saved_plans()
        assignments = get_saved_assignments()
        events = get_operational_events()
    except Exception as error:
        st.error(f"Unable to read DynamoDB: {error}")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("Saved plans", len(plans))
    c2.metric("Proposed assignments", len(assignments))
    c3.metric("Audit events", len(events))
    plans_tab, events_tab = st.tabs(["Saved plans", "Operational events"])

    with plans_tab:
        if not plans:
            st.info("Run optimization and save a proposed plan to populate this history.")
        else:
            summary = pd.DataFrame([
                {
                    "Plan ID": p["plan_id"],
                    "Saved at (UTC)": p.get("created_at", ""),
                    "Planning mode": p.get("optimized_metrics", {}).get("planning_mode", "Not recorded"),
                    "Meals proposed": p.get("optimized_meals", 0),
                    "Solver status": p.get("solver_status", "Unknown"),
                    "Status": p.get("status", "PROPOSED"),
                }
                for p in plans
            ])
            st.dataframe(summary, use_container_width=True, hide_index=True)
            by_id = {p["plan_id"]: p for p in plans}
            selected = st.selectbox("Inspect a saved plan", list(by_id))
            record = by_id[selected]
            st.caption(f"Planning snapshot: {record.get('reference_time', 'Unknown')}")
            st.caption(f"Mode: {record.get('optimized_metrics', {}).get('planning_mode', 'Not recorded')}")
            baseline = record.get("baseline_metrics", {})
            optimized = record.get("optimized_metrics", {})
            required = {"allocated_meals", "total_distance_km"}
            if required <= baseline.keys() and required <= optimized.keys():
                show_comparison(baseline, optimized)
            selected_rows = pd.DataFrame([
                a for a in assignments if a.get("plan_id") == selected
            ])
            st.subheader("Saved proposed assignments")
            if selected_rows.empty:
                st.info("No assignments were stored for this plan.")
            else:
                st.dataframe(selected_rows, use_container_width=True, hide_index=True)
                st.download_button(
                    "Download saved assignments",
                    selected_rows.to_csv(index=False),
                    file_name="saved_rescue_assignments.csv",
                    mime="text/csv",
                )

    with events_tab:
        if not events:
            st.info("No operational events have been recorded.")
        else:
            event_filter = st.selectbox("Event category", ["All events", "Plan events", "Delivery events"])
            filtered_events = [
                e for e in events
                if event_filter == "All events"
                or (event_filter == "Delivery events" and e.get("event_type", "").startswith("DELIVERY_"))
                or (event_filter == "Plan events" and not e.get("event_type", "").startswith("DELIVERY_"))
            ]
            event_rows = pd.DataFrame([
                {**e, "workspace": e.get("details", {}).get("workspace", ""),
                 "details": str(e.get("details", {}))}
                for e in filtered_events
            ])
            st.dataframe(event_rows, use_container_width=True, hide_index=True)
            st.download_button(
                "Download event log", event_rows.to_csv(index=False),
                file_name="feastrescue_events.csv", mime="text/csv"
            )


def show_comparison(baseline, optimized):

    baseline_meals = baseline["allocated_meals"]
    optimized_meals = optimized["allocated_meals"]

    improvement = (
        (optimized_meals - baseline_meals)
        / baseline_meals * 100
        if baseline_meals else None
    )

    distance_saved = (
        baseline["total_distance_km"]
        - optimized["total_distance_km"]
    )

    c1, c2, c3, c4 = st.columns(4)

    c1.metric(
        "Baseline allocation",
        f"{int(baseline_meals):,}"
    )

    c2.metric(
        "Optimized allocation",
        f"{int(optimized_meals):,}",
        delta=f"{int(optimized_meals-baseline_meals):+d} meals"
    )

    c3.metric(
        "Allocation improvement",
        f"{improvement:.2f}%"
        if improvement is not None else "N/A"
    )

    c4.metric(
        "Estimated distance saved",
        f"{distance_saved:.2f} km"
    )

    col1, col2 = st.columns(2)

    with col1:
        fig = go.Figure()

        fig.add_trace(go.Bar(
            x=["Baseline", "Optimized"],
            y=[baseline_meals, optimized_meals],
            marker_color=[GRAY, GREEN],
            text=[baseline_meals, optimized_meals],
            textposition="outside",
        ))

        fig.update_layout(
            title="Meal Allocation Comparison",
            yaxis_title="Meals",
            showlegend=False,
        )

        st.plotly_chart(
            style_chart(fig),
            use_container_width=True
        )

    with col2:
        distances = [
            baseline["total_distance_km"],
            optimized["total_distance_km"]
        ]

        fig = go.Figure()

        fig.add_trace(go.Bar(
            x=["Baseline", "Optimized"],
            y=distances,
            marker_color=[GRAY, GREEN],
            text=[
                f"{value:.2f} km"
                for value in distances
            ],
            textposition="outside",
        ))

        fig.update_layout(
            title="Estimated Transportation Distance",
            yaxis_title="Kilometers",
            showlegend=False,
        )

        st.plotly_chart(
            style_chart(fig),
            use_container_width=True
        )

    st.caption(
        "Both algorithms use the same input snapshot. "
        "Results represent proposed allocations, "
        "not confirmed deliveries."
    )


# ==================================================
# SIDEBAR
# ==================================================

with st.sidebar:

    st.markdown("# 🌿 FeastRescue")

    st.caption(
        "From festive surplus to meaningful impact"
    )

    st.divider()

    page = st.radio(
        "WORKSPACE",
        [
            "Overview",
            "Donations",
            "Shelters",
            "Volunteers",
            "Optimization",
            "Deliveries",
            "Impact Analytics",
            "AWS Rescue History",
            "About Project",
        ],
        label_visibility="collapsed"
    )

    st.divider()

    st.markdown("**Team WinterNova**")

    st.caption("Winter Hacks 2026")

    st.success("SQLite connected")

    if st.button("Refresh AWS connection", use_container_width=True):
        aws_health.clear()
    aws_connection = aws_health()

    if aws_connection["ready"]:
        st.success("DynamoDB Local connected")
    elif aws_connection["connected"]:
        st.warning("DynamoDB tables missing")
    else:
        st.warning("DynamoDB Local offline")
    st.caption("Local AWS endpoint · no cloud deployment")

    st.caption(
        datetime.now(IST).strftime(
            "%d %B %Y | %I:%M %p IST"
        )
    )

    st.caption("Demonstration environment")


# ==================================================
# OVERVIEW PAGE
# ==================================================

if page == "Overview":

    st.markdown("""
    <div class="hero">
        <div class="eyebrow">
            WINTERNOVA • WINTER HACKS 2026
        </div>
        <h1>Rescue food. Restore hope.</h1>
        <p>
            Intelligent coordination of surplus food,
            community demand and volunteer resources.
            Every feasible meal allocation matters.
        </p>
    </div>
    """, unsafe_allow_html=True)

    st.subheader("Live operational overview")

    c1, c2, c3, c4 = st.columns(4)

    c1.metric(
        "Total registered meals",
        f"{int(donations['quantity'].sum()):,}"
    )

    c2.metric(
        "Eligible donations",
        f"{len(eligible_donations)}/{len(donations)}"
    )

    c3.metric(
        "Registered shelters",
        len(shelters)
    )

    c4.metric(
        "Available idle volunteers",
        int(
            (
                (volunteers["available"] == 1)
                & (volunteers["status"] == "Idle")
            ).sum()
        )
    )

    st.divider()

    left, right = st.columns(2)

    with left:

        st.subheader("Donation eligibility")

        eligibility_counts = (
            validation["validation_status"]
            .value_counts()
            .reset_index()
        )

        eligibility_counts.columns = [
            "Status", "Donations"
        ]

        fig = px.pie(
            eligibility_counts,
            names="Status",
            values="Donations",
            hole=0.65,
            color="Status",
            color_discrete_map={
                "Eligible": GREEN,
                "Rejected": "#D97757",
            },
        )

        st.plotly_chart(
            style_chart(fig),
            use_container_width=True
        )

    with right:

        st.subheader("Shelter demand by urgency")

        urgency_data = (
            shelters.groupby("urgency")[
                "meal_demand"
            ]
            .sum()
            .reset_index()
        )

        fig = px.bar(
            urgency_data,
            x="urgency",
            y="meal_demand",
            color="urgency",
            color_discrete_map={
                "High": "#D97757",
                "Medium": GOLD,
                "Low": GREEN,
            },
            labels={
                "urgency": "Urgency",
                "meal_demand": "Requested meals"
            }
        )

        st.plotly_chart(
            style_chart(fig),
            use_container_width=True
        )

    st.subheader("Food rescue network")

    donor_map = donations[
        ["latitude", "longitude", "location"]
    ].copy()

    donor_map["Type"] = "Food donor"

    shelter_map = shelters[
        ["latitude", "longitude", "location"]
    ].copy()

    shelter_map["Type"] = "Shelter"

    volunteer_map = volunteers[
        ["latitude", "longitude", "location"]
    ].copy()

    volunteer_map["Type"] = "Volunteer"

    map_data = pd.concat(
        [donor_map, shelter_map, volunteer_map],
        ignore_index=True
    )

    fig = px.scatter(
        map_data,
        x="longitude",
        y="latitude",
        color="Type",
        hover_name="location",
        color_discrete_map={
            "Food donor": GOLD,
            "Shelter": GREEN,
            "Volunteer": "#4776B5",
        },
    )

    fig.update_traces(
        marker=dict(size=12, opacity=0.75)
    )

    fig.update_yaxes(
        scaleanchor="x",
        scaleratio=1
    )

    st.plotly_chart(
        style_chart(fig, height=450),
        use_container_width=True
    )

    st.caption(
        "Approximate demonstration coordinates. "
        "This visualization is not a road navigation map."
    )

    st.subheader("Verified Day 1 benchmark")

    baseline, optimized = load_saved_benchmark()

    if baseline is not None:
        show_comparison(baseline, optimized)

    else:
        st.info("Saved benchmark not available.")


# ==================================================
# DONATIONS PAGE
# ==================================================

elif page == "Donations":

    page_header(
        "Food Donations",
        "Register surplus food and review eligibility."
    )

    tab1, tab2, tab3 = st.tabs([
        "Register Donation",
        "Donation Records",
        "Eligibility Report",
    ])

    with tab1:

        with st.form("donation_form"):

            c1, c2 = st.columns(2)

            with c1:

                donor_name = st.text_input(
                    "Donor or organization name"
                )

                event_type = st.selectbox(
                    "Celebration type",
                    EVENT_TYPES
                )

                food_type = st.selectbox(
                    "Food category",
                    FOOD_TYPES
                )

                quantity = st.number_input(
                    "Number of meals",
                    min_value=1,
                    max_value=10000,
                    value=100,
                    step=1
                )

            with c2:

                location = st.selectbox(
                    "Pickup location",
                    list(LOCATIONS)
                )

                minutes_ago = st.number_input(
                    "Prepared how many minutes ago?",
                    min_value=0,
                    max_value=1440,
                    value=30
                )

                pickup_window = st.number_input(
                    "Declared pickup window (minutes)",
                    min_value=1,
                    max_value=1440,
                    value=120
                )

                handling_verified = st.checkbox(
                    "Human handling verification recorded"
                )

                packaging_verified = st.checkbox(
                    "Human packaging verification recorded"
                )

            st.warning(
                "This prototype records declarations. "
                "It does not certify food safety."
            )

            submitted = st.form_submit_button(
                "Register Food Donation",
                use_container_width=True
            )

            if submitted:

                if not donor_name.strip():
                    st.error("Enter a donor name.")

                else:

                    lat, lon = LOCATIONS[location]

                    timestamp = datetime.now(IST)

                    donation_id = add_donation({
                        "donor_name": donor_name.strip(),
                        "event_type": event_type,
                        "food_type": food_type,
                        "quantity": int(quantity),
                        "location": location,
                        "latitude": lat,
                        "longitude": lon,
                        "prepared_at": (
                            timestamp - timedelta(
                                minutes=int(minutes_ago)
                            )
                        ).isoformat(),
                        "pickup_deadline": (
                            timestamp + timedelta(
                                minutes=int(pickup_window)
                            )
                        ).isoformat(),
                        "handling_verified": int(
                            handling_verified
                        ),
                        "packaging_verified": int(
                            packaging_verified
                        ),
                        "status": "Available",
                    })

                    invalidate_plan()

                    st.success(
                        f"Donation registered: {donation_id}"
                    )

    with tab2:

        st.dataframe(
            get_donations(),
            use_container_width=True,
            hide_index=True
        )

    with tab3:

        report = validate_all_donations(
            get_donations()
        )

        filter_status = st.selectbox(
            "Filter eligibility",
            ["All", "Eligible", "Rejected"]
        )

        if filter_status != "All":

            report = report[
                report["validation_status"]
                == filter_status
            ]

        st.dataframe(
            report,
            use_container_width=True,
            hide_index=True
        )

        st.download_button(
            "Download Eligibility Report",
            report.to_csv(index=False),
            file_name="eligibility_report.csv",
            mime="text/csv"
        )


# ==================================================
# SHELTERS PAGE
# ==================================================

elif page == "Shelters":

    page_header(
        "Community Shelters",
        "Register receiving organizations and meal demand."
    )

    tab1, tab2 = st.tabs([
        "Register Shelter",
        "Shelter Records"
    ])

    with tab1:

        with st.form("shelter_form"):

            c1, c2 = st.columns(2)

            with c1:

                shelter_name = st.text_input(
                    "Shelter or NGO name"
                )

                location = st.selectbox(
                    "Receiving location",
                    list(LOCATIONS)
                )

                meal_demand = st.number_input(
                    "Required meals",
                    min_value=1,
                    max_value=10000,
                    value=100
                )

            with c2:

                receiving_capacity = st.number_input(
                    "Maximum receiving capacity",
                    min_value=1,
                    max_value=10000,
                    value=100
                )

                urgency = st.selectbox(
                    "Urgency level",
                    ["High", "Medium", "Low"]
                )

                accepts_non_veg = st.checkbox(
                    "Accepts non-vegetarian meals"
                )

                available = st.checkbox(
                    "Currently accepting donations",
                    value=True
                )

            submitted = st.form_submit_button(
                "Register Shelter",
                use_container_width=True
            )

            if submitted:

                if not shelter_name.strip():

                    st.error("Enter a shelter name.")

                else:

                    lat, lon = LOCATIONS[location]

                    shelter_id = add_shelter({
                        "shelter_name": shelter_name.strip(),
                        "location": location,
                        "latitude": lat,
                        "longitude": lon,
                        "meal_demand": int(meal_demand),
                        "receiving_capacity": int(
                            receiving_capacity
                        ),
                        "urgency": urgency,
                        "accepts_non_veg": int(
                            accepts_non_veg
                        ),
                        "available": int(available),
                        "received_meals": 0,
                    })

                    invalidate_plan()

                    st.success(
                        f"Shelter registered: {shelter_id}"
                    )

    with tab2:

        st.dataframe(
            get_shelters(),
            use_container_width=True,
            hide_index=True
        )


# ==================================================
# VOLUNTEERS PAGE
# ==================================================

elif page == "Volunteers":

    page_header(
        "Volunteer Network",
        "Manage transportation resources and availability."
    )

    tab1, tab2 = st.tabs([
        "Register Volunteer",
        "Volunteer Records"
    ])

    with tab1:

        with st.form("volunteer_form"):

            c1, c2 = st.columns(2)

            with c1:

                volunteer_name = st.text_input(
                    "Volunteer name"
                )

                location = st.selectbox(
                    "Current location",
                    list(LOCATIONS)
                )

            with c2:

                vehicle = st.selectbox(
                    "Vehicle type",
                    ["Bike", "Auto", "Car"]
                )

                capacity = st.number_input(
                    "Meal transportation capacity",
                    min_value=1,
                    max_value=1000,
                    value=40
                )

                available = st.checkbox(
                    "Currently available",
                    value=True
                )

            submitted = st.form_submit_button(
                "Register Volunteer",
                use_container_width=True
            )

            if submitted:

                if not volunteer_name.strip():

                    st.error("Enter a volunteer name.")

                else:

                    lat, lon = LOCATIONS[location]

                    volunteer_id = add_volunteer({
                        "volunteer_name": (
                            volunteer_name.strip()
                        ),
                        "location": location,
                        "latitude": lat,
                        "longitude": lon,
                        "vehicle_type": vehicle,
                        "meal_capacity": int(capacity),
                        "available": int(available),
                        "status": (
                            "Idle" if available
                            else "Unavailable"
                        ),
                    })

                    invalidate_plan()

                    st.success(
                        f"Volunteer registered: "
                        f"{volunteer_id}"
                    )

    with tab2:

        st.dataframe(
            get_volunteers(),
            use_container_width=True,
            hide_index=True
        )


# ==================================================
# OPTIMIZATION PAGE
# ==================================================

elif page == "Optimization":

    page_header(
        "Intelligent Allocation Engine",
        "Generate feasible, urgency-aware rescue plans."
    )

    st.info(
        "CP-SAT considers food availability, shelter "
        "demand, volunteer capacity, food compatibility "
        "and declared pickup deadlines."
    )

    mode = st.radio(
        "Planning scenario",
        ["Live database", "Day 1 synthetic replay", "Delivery sandbox"],
        on_change=invalidate_plan,
    )
    planning_mode = mode
    scenario_ready = True
    current_donations, current_shelters, current_volunteers = (
        donations, shelters, volunteers
    )
    reference_time = now
    selected_db = None
    sandbox_id = None

    if mode == "Day 1 synthetic replay":
        st.warning(
            "SIMULATION ONLY: Replays the original synthetic CSV data "
            "at the preserved Day 1 benchmark time. No live records "
            "or deadlines are modified. These plans must not be dispatched."
        )
        try:
            (current_donations, current_shelters, current_volunteers,
             reference_time) = load_demo_snapshot()
            st.caption(f"Simulation reference time: {reference_time.isoformat()}")
        except Exception as error:
            scenario_ready = False
            st.error(f"Demo snapshot unavailable: {error}")
    elif mode == "Delivery sandbox":
        if not sandbox_controls():
            st.stop()
        try:
            selected_db = sandbox_db()
            sandbox_id = st.session_state.delivery_sandbox["id"]
            current_donations, current_shelters, current_volunteers = get_planning_snapshot(selected_db)
            reference_time = datetime.now(timezone.utc)
        except Exception as error:
            st.error(f"Unable to load sandbox: {error}")
            st.stop()
    else:
        st.caption("Current SQLite inventory, excluding reserved or delivered resources.")
        try:
            current_donations, current_shelters, current_volunteers = get_planning_snapshot()
            reference_time = datetime.now(timezone.utc)
        except Exception as error:
            st.error(f"Unable to load current inventory: {error}")
            st.stop()

    scenario_validation = validate_all_donations(
        current_donations, current_time=reference_time
    )
    scenario_eligible = current_donations[
        current_donations["donation_id"].isin(
            scenario_validation.loc[scenario_validation["eligible"], "donation_id"]
        )
    ]
    c1, c2, c3 = st.columns(3)
    c1.metric("Eligible meals", int(scenario_eligible["quantity"].sum()))
    c2.metric("Available shelter demand", sum(
        get_remaining_demand(row) for _, row in current_shelters.iterrows()
        if is_shelter_available(row)
    ))
    c3.metric("Available idle volunteers", sum(
        is_volunteer_available(row) for _, row in current_volunteers.iterrows()
    ))
    if scenario_eligible.empty and mode == "Live database":
        st.info("No live donations are currently eligible. Choose Delivery sandbox to demonstrate the full delivery workflow.")

    time_limit = st.slider(
        "Optimization search limit (seconds)",
        min_value=5,
        max_value=60,
        value=20,
        step=5
    )

    if st.button(
        "Run Intelligent Optimization",
        type="primary",
        use_container_width=True,
        disabled=not scenario_ready,
    ):

        with st.spinner(
            "Evaluating feasible rescue assignments..."
        ):

            # Both solvers use the same scenario and reference timestamp.
            invalidate_plan()

            baseline_plan, baseline_metrics = (
                baseline_allocate(
                    current_donations,
                    current_shelters,
                    current_volunteers,
                    current_time=reference_time
                )
            )

            optimized_plan, optimized_metrics = (
                optimized_allocate(
                    current_donations,
                    current_shelters,
                    current_volunteers,
                    current_time=reference_time,
                    time_limit=time_limit
                )
            )

            baseline_metrics["planning_mode"] = planning_mode
            optimized_metrics["planning_mode"] = planning_mode
            if sandbox_id:
                baseline_metrics["sandbox_id"] = sandbox_id
                optimized_metrics["sandbox_id"] = sandbox_id

            st.session_state.allocation_results = {
                "plan_id": generate_id("PLAN"),
                "planning_mode": planning_mode,
                "saved": False,
                "reserved": False,
                "sandbox_id": sandbox_id,
                "baseline_plan": baseline_plan,
                "baseline_metrics": baseline_metrics,
                "optimized_plan": optimized_plan,
                "optimized_metrics": optimized_metrics,
                "reference_time": (
                    reference_time.isoformat()
                ),
            }

    result = st.session_state.allocation_results

    if (result is not None and result.get("planning_mode") == planning_mode
        and result.get("sandbox_id") == sandbox_id and scenario_ready):

        baseline = result["baseline_metrics"]
        optimized = result["optimized_metrics"]

        status = optimized["solver_status"]

        if status == "OPTIMAL":

            st.success(
                "Optimal solution proven for the model."
            )

        elif status == "FEASIBLE":

            st.success(
                "Feasible optimized solution generated. "
                "Global optimality has not been proven."
            )

        else:

            st.warning(
                f"Solver status: {status}"
            )

        st.caption(
            f"Planning mode: {result['planning_mode']} | "
            f"Snapshot: {result['reference_time']}"
        )

        show_comparison(baseline, optimized)

        st.subheader("Proposed rescue assignments")

        plan = result["optimized_plan"]

        st.dataframe(
            plan,
            use_container_width=True,
            hide_index=True
        )

        if not plan.empty:

            st.subheader("Explainable allocation")

            for _, assignment in plan.iterrows():

                with st.expander(
                    f"{assignment['donation_id']} → "
                    f"{assignment['shelter_id']} | "
                    f"{assignment['allocated_meals']} meals"
                ):

                    st.write(
                        "**Assigned volunteer:**",
                        assignment["volunteer_id"]
                    )

                    st.write(
                        "**Estimated distance:**",
                        f"{assignment['distance_km']} km"
                    )

                    st.write(
                        "**Estimated journey time:**",
                        f"{assignment['estimated_minutes']} min"
                    )

                    st.write(
                        "**Allocation explanation:**",
                        assignment["allocation_reason"]
                    )

            st.download_button(
                "Download Optimized Rescue Plan",
                plan.assign(
                    planning_mode=result["planning_mode"],
                    reference_time=result["reference_time"]
                ).to_csv(index=False),
                file_name="feastrescue_plan.csv",
                mime="text/csv"
            )

        st.subheader("Save proposed plan to AWS")
        if result.get("saved"):
            st.success(f"Saved to DynamoDB Local: {result['plan_id']}")
        elif not aws_connection["ready"]:
            st.warning("DynamoDB Local is unavailable. You can still download this proposal.")
        elif plan.empty or status not in ("FEASIBLE", "OPTIMAL"):
            st.info("Only non-empty feasible proposals can be saved.")
        elif st.button("Save proposed plan to DynamoDB", type="primary", use_container_width=True):
            try:
                persist_proposal(result)
                result["saved"] = True
                st.rerun()
            except Exception as error:
                st.error(f"Unable to confirm plan storage: {error}. Refresh AWS connection and retry.")

        st.subheader("Reserve delivery assignments")
        if result.get("reserved"):
            st.success("Assignments reserved. Open Deliveries and select the matching workspace.")
        elif mode == "Day 1 synthetic replay":
            st.info("Historical proposals cannot reserve resources. Use Delivery sandbox instead.")
        elif plan.empty or status not in ("FEASIBLE", "OPTIMAL"):
            st.info("A non-empty feasible proposal is required.")
        else:
            st.caption("Reservation rechecks current records and pickup feasibility in a single SQLite transaction.")
            if st.button("Reserve assignments" + (" (simulation)" if sandbox_id else ""),
                         use_container_width=True):
                try:
                    # The tested core accepts current database proposals only.
                    # In the sandbox this explicitly points to the separate current synthetic database,
                    # never to live SQLite. Historical replay is blocked above.
                    ids = reserve_plan(
                        result["plan_id"], plan, "Live database", db_path=selected_db
                    )
                    result["reserved"] = True
                    result["reservation_count"] = len(ids)
                    st.rerun()
                except Exception as error:
                    st.error(f"Reservation rejected: {error}. Run a fresh optimization if resources changed.")
        st.caption("DynamoDB archives the original proposal; SQLite controls reservations and delivery status. They are not one cross-database transaction.")


# ==================================================
# DELIVERIES PAGE
# ==================================================

elif page == "Deliveries":

    page_header(
        "Delivery Management",
        "Track committed food rescue assignments."
    )

    delivery_mode = st.radio(
        "Delivery workspace", ["Live database", "Delivery sandbox"],
        index=1 if st.session_state.get("delivery_sandbox") else 0,
    )
    delivery_db = None
    if delivery_mode == "Delivery sandbox":
        if not sandbox_controls():
            st.stop()
        try:
            delivery_db = sandbox_db()
            with closing(sqlite3.connect(delivery_db)) as conn:
                assignments = pd.read_sql_query("SELECT * FROM assignments", conn)
        except Exception as error:
            st.error(f"Unable to read sandbox: {error}")
            st.stop()
    else:
        assignments = get_assignments()

    if st.session_state.get("delivery_notice"):
        st.success(st.session_state.pop("delivery_notice"))
    if assignments.empty:
        st.info("No reserved assignments. Go to Optimization, generate a plan in this workspace, and reserve it.")
    else:
        cols = st.columns(4)
        for col, label in zip(cols, ["Reserved", "Picked Up", "Delivered", "Cancelled"]):
            col.metric(label, int((assignments["status"] == label).sum()))
        delivered = assignments.loc[assignments["status"] == "Delivered", "allocated_meals"].sum()
        st.metric("Simulated meals delivered" if delivery_db else "Recorded meals delivered", int(delivered))
        statuses = ["All", "Reserved", "Picked Up", "Delivered", "Cancelled"]
        filter_status = st.selectbox("Filter delivery records", statuses)
        visible = assignments if filter_status == "All" else assignments[assignments["status"] == filter_status]
        st.dataframe(visible, use_container_width=True, hide_index=True)
        active = assignments[assignments["status"].isin(["Reserved", "Picked Up"])]
        if not active.empty:
            st.subheader("Update an assignment")
            selected = st.selectbox("Assignment", active["assignment_id"].tolist())
            assignment = active.loc[active["assignment_id"] == selected].iloc[0]
            st.write(f"{assignment['donation_id']} → {assignment['shelter_id']} | "
                     f"Volunteer {assignment['volunteer_id']} | {assignment['allocated_meals']} meals")
            available_actions = ["Picked Up", "Cancelled"] if assignment["status"] == "Reserved" else ["Delivered"]
            action = st.selectbox("Next status", available_actions)
            verified = st.checkbox("Confirm this simulated status change" if delivery_db else
                                   "Confirm the actual operation and required human checks",
                                   key=f"confirm_{selected}_{action}")
            if st.button("Update delivery status", type="primary", disabled=not verified):
                try:
                    update_delivery(selected, action, db_path=delivery_db)
                    invalidate_plan()
                    st.session_state.delivery_notice = f"{selected}: {action}. " + (
                        "Resources released. Return to Optimization in the same workspace for a fresh allocation."
                        if action == "Cancelled" else "Status recorded.")
                    st.rerun()
                except Exception as error:
                    st.error(f"Status update rejected: {error}")
        st.download_button("Download delivery records", assignments.assign(
            workspace=delivery_mode
        ).to_csv(index=False), "feastrescue_deliveries.csv", "text/csv")

    st.subheader("Delivery audit log")
    try:
        events = get_delivery_events(delivery_db)
        if events.empty:
            st.info("No delivery events yet.")
        else:
            st.dataframe(events, hide_index=True, use_container_width=True)
            st.download_button("Download delivery audit", events.assign(
                workspace=delivery_mode
            ).to_csv(index=False), "feastrescue_delivery_audit.csv", "text/csv")
    except Exception as error:
        st.error(f"Unable to read delivery audit: {error}")
    st.caption("Delivery state and audit log are committed together in SQLite. Export copies to DynamoDB Local for persistent AWS audit history.")
    st.subheader("AWS delivery audit synchronization")
    st.caption("Retry-safe export for this workspace. It does not change inventory, assignment status, or the archived proposal.")
    if not aws_connection["ready"]:
        st.warning("DynamoDB Local is unavailable. Local events remain saved; reconnect and retry.")
    elif st.button("Sync delivery audit to DynamoDB", type="primary"):
        try:
            committed_events = get_delivery_events(delivery_db)
            result = sync_delivery_events(
                committed_events, delivery_mode,
                st.session_state.delivery_sandbox["id"] if delivery_db else None,
            )
            a, b, c = st.columns(3)
            a.metric("Newly exported", result["inserted"])
            b.metric("Already synchronized", result["already_synced"])
            c.metric("Unconfirmed", len(result["failed"]))
            if result["failed"]:
                st.warning("Some records were not confirmed. Local events remain intact. Retry after resolving the error.")
                st.dataframe(pd.DataFrame(result["failed"]), hide_index=True, use_container_width=True)
            elif result["total"]:
                st.success("All delivery events in this snapshot are confirmed in DynamoDB Local.")
            else:
                st.info("There are no committed events to export.")
        except Exception as error:
            st.error(f"Export not confirmed: {error}. Local records remain saved. Retry after reconnecting.")


# ==================================================
# IMPACT ANALYTICS PAGE
# ==================================================

elif page == "Impact Analytics":

    page_header(
        "Impact Analytics",
        "Evaluate optimization performance."
    )

    st.subheader("Preserved Day 1 benchmark")

    baseline, optimized = load_saved_benchmark()

    if baseline is not None:

        show_comparison(baseline, optimized)

        metrics = pd.DataFrame({
            "Metric": [
                "Allocated meals",
                "Unmet demand",
                "Supply utilization (%)",
                "Demand fulfillment (%)",
                "Shelters served",
                "Estimated distance (km)",
                "Execution time (seconds)",
            ],
            "Baseline": [
                baseline["allocated_meals"],
                baseline["unmet_demand"],
                baseline["supply_utilization_percent"],
                baseline["demand_fulfillment_percent"],
                baseline["shelters_served"],
                baseline["total_distance_km"],
                baseline["execution_time_seconds"],
            ],
            "Optimized": [
                optimized["allocated_meals"],
                optimized["unmet_demand"],
                optimized["supply_utilization_percent"],
                optimized["demand_fulfillment_percent"],
                optimized["shelters_served"],
                optimized["total_distance_km"],
                optimized["execution_time_seconds"],
            ],
        })

        st.dataframe(
            metrics,
            use_container_width=True,
            hide_index=True
        )

        st.write(
            "**Solver status:**",
            optimized.get("solver_status", "Unknown")
        )

        st.caption(
            f"Benchmark reference time: "
            f"{optimized.get('reference_time', 'Unknown')}"
        )

        st.download_button(
            "Download Performance Report",
            metrics.to_csv(index=False),
            file_name="feastrescue_performance.csv",
            mime="text/csv"
        )

    else:

        st.info("Benchmark results are unavailable.")


# ==================================================
# ABOUT PAGE
# ==================================================

elif page == "AWS Rescue History":
    render_aws_history()


elif page == "About Project":

    page_header(
        "About FeastRescue",
        "Technology for meaningful community impact."
    )

    st.markdown("""
    ### Our mission

    FeastRescue is a time-aware food rescue coordination
    platform designed for winter weddings, festivals
    and community celebrations.

    ### The problem

    Surplus food and unmet community meal demand can
    coexist because coordination, transportation and
    time-sensitive handling requirements are difficult
    to manage manually.

    ### Our solution

    FeastRescue uses constraint-based optimization
    to propose food rescue assignments while respecting
    operational eligibility and resource constraints.

    ### Technology stack

    - Python
    - Streamlit
    - Google OR-Tools CP-SAT
    - SQLite (registration records)
    - Amazon DynamoDB Local and Boto3 (proposed plans and audit history)
    - Amazon Corretto (local database runtime)
    - Pandas
    - Plotly
    - Pytest
    - Git and GitHub

    ### Development achievements

    - Reproducible synthetic datasets
    - Donation eligibility validation
    - Baseline allocation algorithm
    - Advanced optimization algorithm
    - 89 automated tests passed in local testing (49 core, 18 AWS, 15 delivery and 7 audit-export tests)
    - Explainable allocation decisions

    ### Limitations

    This is a hackathon prototype using simulated data.
    Distances and travel times are estimates.
    Eligibility checks do not certify food safety.
    Proposed allocations are not confirmed deliveries.

    The AWS integration uses DynamoDB Local, not a deployed AWS cloud service.
    Synthetic replay uses an archived reference time; it is not a live food
    availability assessment. The separate delivery sandbox simulates the
    lifecycle without changing live inventory. Delivery transactions and
    audit logs use SQLite; an explicit retry-safe export copies committed delivery
    events to DynamoDB Local. The databases are not one distributed transaction.

    ### AI assistance disclosure

    ChatGPT is used for development guidance, code
    assistance, debugging and technical explanations.
    The participant reviews, executes and tests
    the implementation.
    """)

    st.link_button(
        "View GitHub Repository",
        "https://github.com/sridurga87/FeastRescue"
    )


# ==================================================
# FOOTER
# ==================================================

st.markdown("""
<div class="footer">
    FeastRescue · Team WinterNova · Winter Hacks 2026
    <br>
    Built for community impact and responsible innovation.
</div>
""", unsafe_allow_html=True)

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.database import (
    seed_database,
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
    padding-top: 2rem;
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
            "About Project",
        ],
        label_visibility="collapsed"
    )

    st.divider()

    st.markdown("**Team WinterNova**")

    st.caption("Winter Hacks 2026")

    st.success("Local database connected")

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

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Eligible meals",
        int(eligible_donations["quantity"].sum())
    )

    c2.metric(
        "Registered shelter demand",
        int(shelters["meal_demand"].sum())
    )

    c3.metric(
        "Available idle volunteers",
        int(
            (
                (volunteers["available"] == 1)
                & (volunteers["status"] == "Idle")
            ).sum()
        )
    )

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
        use_container_width=True
    ):

        with st.spinner(
            "Evaluating feasible rescue assignments..."
        ):

            reference_time = datetime.now(
                timezone.utc
            )

            current_donations = get_donations()
            current_shelters = get_shelters()
            current_volunteers = get_volunteers()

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

            st.session_state.allocation_results = {
                "baseline_plan": baseline_plan,
                "baseline_metrics": baseline_metrics,
                "optimized_plan": optimized_plan,
                "optimized_metrics": optimized_metrics,
                "reference_time": (
                    reference_time.isoformat()
                ),
            }

    result = st.session_state.allocation_results

    if result is not None:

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
            f"Planning snapshot: "
            f"{result['reference_time']}"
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
                plan.to_csv(index=False),
                file_name="feastrescue_plan.csv",
                mime="text/csv"
            )

        st.caption(
            "This is a proposed plan. No assignments "
            "have been reserved or dispatched. "
            "Revalidation is required before dispatch."
        )


# ==================================================
# DELIVERIES PAGE
# ==================================================

elif page == "Deliveries":

    page_header(
        "Delivery Management",
        "Track committed food rescue assignments."
    )

    assignments = get_assignments()

    if assignments.empty:

        st.info(
            "No committed delivery assignments yet."
        )

    else:

        st.dataframe(
            assignments,
            use_container_width=True,
            hide_index=True
        )

    st.caption(
        "Assignment reservation, delivery status "
        "updates and cancellation-based reallocation "
        "will be enabled in the next development phase."
    )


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
    - SQLite
    - Pandas
    - Plotly
    - Pytest
    - Git and GitHub

    ### Development achievements

    - Reproducible synthetic datasets
    - Donation eligibility validation
    - Baseline allocation algorithm
    - Advanced optimization algorithm
    - 49 passing backend tests
    - Explainable allocation decisions

    ### Limitations

    This is a hackathon prototype using simulated data.
    Distances and travel times are estimates.
    Eligibility checks do not certify food safety.
    Proposed allocations are not confirmed deliveries.

    AWS integration and transactional delivery
    management are currently under development.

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

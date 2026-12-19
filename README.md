# FeastRescue

**From festive surplus to meaningful impact.**

**WinterNova · Winter Hacks 2026 · Bharat Builds Tour**  
Individual hackathon project | December 17–20, 2026

FeastRescue is a time-aware food rescue coordination prototype for winter weddings, Christmas celebrations and community events. It helps organizers turn reported surplus meals into feasible volunteer pickup and shelter delivery plans.

## The problem

A late-evening celebration may have surplus food, while nearby shelters still need meals. A manual first-come-first-served allocation can waste limited volunteer capacity, choose unnecessarily long journeys or miss a declared pickup deadline. Coordination becomes harder when a volunteer cancels or another organizer attempts to reserve the same resources.

FeastRescue addresses this coordination problem with eligibility checks, constraint-based optimization, transactional reservation and an auditable delivery workflow.

## What it does

- Register and inspect donations, shelters and volunteers.
- Reject donations that fail recorded handling, packaging or time eligibility checks.
- Compare first-come-first-served allocation with Google OR-Tools CP-SAT optimization on the same input snapshot.
- Generate explainable proposed assignments that respect remaining stock, shelter demand and receiving capacity, food compatibility, volunteer availability and vehicle capacity, and estimated pickup feasibility.
- Archive proposed plans, assignments and operational events atomically in Amazon DynamoDB Local.
- Revalidate and reserve resources in a SQLite transaction, preventing duplicate plans, overlapping volunteer reservations and excessive allocations.
- Track Reserved → Picked Up → Delivered, or cancel before pickup and release resources.
- Run a new optimization against the remaining uncommitted resources.
- Export committed delivery audit events to DynamoDB Local without creating duplicates on retry.
- Replay the preserved Day 1 scenario or use an isolated synthetic delivery sandbox without changing the original records.

## Architecture

```mermaid
flowchart TD
    U["Organizer · Streamlit dashboard"] --> S["SQLite · registration and resource state"]
    U --> V["Eligibility checks and snapshot"]
    S --> V
    V --> B["First-come-first-served baseline"]
    V --> O["OR-Tools CP-SAT solver"]
    B --> C["Compare plans and estimated impact"]
    O --> C
    C --> A["Proposed rescue plan"]
    A -->|Boto3 transaction| P["DynamoDB Local · plan and assignment archive"]
    A -->|Revalidate and reserve| R["SQLite transactional delivery manager"]
    R --> S
    R --> E["SQLite committed delivery audit"]
    E -->|Explicit retry-safe export via Boto3| D["DynamoDB Local · event history"]
    P --> H["AWS Rescue History"]
    D --> H
    J["Amazon Corretto · Java runtime"] -. runs .-> P
    J -. runs .-> D
```

SQLite is the source of truth for reservations, resource commitments and delivery status. DynamoDB Local is the persistent proposal and audit archive. An AWS export failure does not roll back an already committed SQLite operation. Export can be retried using stable event keys and conditional writes; an existing record is accepted only if it matches the original event.

### Technology stack

| Component | Technology |
|---|---|
| Interface | Streamlit, Plotly |
| Programming language and data processing | Python 3.13, pandas |
| Optimization | Google OR-Tools CP-SAT |
| Operational database | SQLite |
| Proposal archive and audit history | Amazon DynamoDB Local, AWS SDK for Python (Boto3) |
| Local DynamoDB runtime | Amazon Corretto 21 |
| Testing | pytest |
| Version control | Git, GitHub |

**AWS integration:** this prototype runs locally. It does not claim an AWS cloud deployment, cloud URL or production infrastructure. Amazon DynamoDB Local is used for genuine DynamoDB API transactions and conditional writes. See [AWS DynamoDB Local documentation](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/DynamoDBLocal.html) and the [Amazon Corretto downloads](https://aws.amazon.com/corretto/).

## Optimization approach

For each feasible donation–shelter–volunteer combination, the solver considers whether the assignment is selected and how many meals to allocate. Constraints prevent over-allocation relative to donor stock, shelter demand and volunteer vehicle capacity. It considers food compatibility, availability, estimated journey time and declared pickup deadlines, and incorporates urgency and estimated transport distance in the optimization.

The baseline is first-come-first-served. Both methods are evaluated against the same scenario and reference time. The CP-SAT search is time-limited, so a FEASIBLE result is not a proof of global optimality.

## Results: preserved Day 1 benchmark

The synthetic scenario contains 25 donations, 15 shelters and 12 volunteers, initially including 10 available volunteers. There are 2,588 reported surplus meals and 1,344 requested meals before eligibility and availability filtering.

| Metric | Baseline | CP-SAT | Change |
|---|---:|---:|---:|
| Meals allocated in proposed plans | 539 | 958 | +419 (+77.74%) |
| Estimated travel distance | 138.27 km | 48.77 km | -89.50 km (-64.73%) |
| Demand fulfillment against available demand | 41.33% | 73.47% | +32.14 percentage points |

The benchmark is a synthetic planning experiment, not a measurement of actual deliveries or food waste reduction. Its optimized solver status was FEASIBLE. The original results are preserved under `results/day1_benchmark/`. Fresh solver runs can produce different feasible solutions within the time limit.

### Automated tests

The final Phase 6C test run on Windows reported **89 passed in 12.58 seconds**.

| Test group | Tests |
|---|---:|
| Donation eligibility | 12 |
| Allocation constraints and baseline comparison | 37 |
| AWS database integration | 18 |
| Reservation and delivery lifecycle | 15 |
| Audit export and retry behavior | 7 |
| **Total** | **89** |

The seven export unit tests use an isolated simulated table. The Streamlit integration was also exercised against DynamoDB Local: ten reservations and three simulated status transitions exported 13 events; repeating the export confirmed the existing 13 with zero new records and zero unconfirmed events.

## Run locally (Windows PowerShell)

### Prerequisites

- Git and Python 3.13 (development environment: Python 3.13.15).
- AWS CLI v2.
- Amazon Corretto 21 installed and available on PATH.
- The downloadable DynamoDB Local distribution, extracted into a folder containing `DynamoDBLocal.jar` and `DynamoDBLocal_lib`. Obtain it from the official AWS documentation above.

### 1. Clone and install in a new folder

```powershell
git clone https://github.com/sridurga87/FeastRescue.git
cd FeastRescue
python -m venv venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Use the committed CSVs and archived benchmark files; do not regenerate them before replaying the preserved experiment.

### 2. Start DynamoDB Local in a separate terminal

Adjust the path if you extracted the download elsewhere.

```powershell
cd "$HOME\AWS-Tools\DynamoDBLocal"
New-Item -ItemType Directory -Force -Path ".\data"
java "-Djava.library.path=./DynamoDBLocal_lib" -jar DynamoDBLocal.jar -sharedDb -dbPath ./data -port 8000
```

Keep this process running. This persistent database uses its own data directory.

### 3. Create local tables (first run only)

In the project terminal, use dummy credentials and explicitly target the local endpoint:

```powershell
$env:AWS_ACCESS_KEY_ID = "localtest"
$env:AWS_SECRET_ACCESS_KEY = "localtest"
$env:AWS_DEFAULT_REGION = "us-east-1"
$endpoint = "http://127.0.0.1:8000"

aws dynamodb list-tables --endpoint-url $endpoint --no-cli-pager
```

If the three required tables are not present, create only the missing ones:

```powershell
aws dynamodb create-table --table-name FeastRescuePlans --attribute-definitions AttributeName=plan_id,AttributeType=S --key-schema AttributeName=plan_id,KeyType=HASH --billing-mode PAY_PER_REQUEST --endpoint-url $endpoint --no-cli-pager

aws dynamodb create-table --table-name FeastRescueAssignments --attribute-definitions AttributeName=assignment_id,AttributeType=S --key-schema AttributeName=assignment_id,KeyType=HASH --billing-mode PAY_PER_REQUEST --endpoint-url $endpoint --no-cli-pager

aws dynamodb create-table --table-name FeastRescueEvents --attribute-definitions AttributeName=event_id,AttributeType=S --key-schema AttributeName=event_id,KeyType=HASH --billing-mode PAY_PER_REQUEST --endpoint-url $endpoint --no-cli-pager
```

No real AWS credentials are required for this local configuration. Retain the endpoint flag in every AWS CLI command.

### 4. Initialize and verify

```powershell
python -m src.database
python -m src.aws_database
python -m pytest tests -q --tb=short
```

The AWS health report should show Connected and Ready as True. Run these commands from the cloned project root with the virtual environment activated. Integration tests require the local DynamoDB server and required tables.

### 5. Start the dashboard

```powershell
python -m streamlit run app.py
```

Open the local URL displayed by Streamlit (normally http://localhost:8501).

## Demonstration guide

1. Review Overview and Impact Analytics to inspect the archived benchmark.
2. In Optimization, select Day 1 synthetic replay to compare historical plans at the original reference time. Historical plans cannot reserve resources.
3. For a delivery demonstration, select Delivery sandbox and create a new synthetic workspace. This shifts the original scenario's relative time windows to the current time without modifying the original CSVs or live database.
4. Generate a feasible plan, save the proposal to DynamoDB Local and reserve the assignments.
5. In Deliveries, select that same sandbox, take one reservation through Picked Up and Delivered, and cancel another reserved assignment.
6. Click Sync delivery audit to DynamoDB, then click it again to verify that no duplicate events are created.
7. Open AWS Rescue History → Operational events → Delivery events to inspect the exported audit history.
8. Return to Optimization in the same sandbox to generate another proposal from remaining resources, while respecting current pickup deadlines.

Reopen an existing sandbox after restarting Streamlit using the workspace selector. If its time-sensitive donation deadlines have expired, create a fresh synthetic sandbox for a new demonstration instead of altering saved timestamps.

## Limitations and responsible use

- Synthetic data only. Proposed or simulated meal allocations are not verified real-world food deliveries.
- Recorded handling and packaging checks do not certify food safety. Real deployment would require appropriate human review, validated procedures and applicable food-handling compliance.
- Distances and travel durations are estimates, not live traffic or navigation data. The solver does not guarantee delivery or global optimality.
- The prototype is local, without production authentication, multi-tenant authorization or real dispatch integrations.
- SQLite and DynamoDB Local do not share a distributed transaction. SQLite remains authoritative; committed events are exported explicitly and can be retried.
- Local database files, virtual environments and credentials should not be committed to a public repository.

## AI assistance and attribution

ChatGPT was used for ideation and development guidance, code generation and revision, troubleshooting, documentation assistance and technical explanations. The individual participant reviews, executes, tests and integrates the implementation. The project uses third-party libraries and AWS tools listed above under their respective licenses.

**Team:** WinterNova · Solo participant  
**Repository:** https://github.com/sridurga87/FeastRescue

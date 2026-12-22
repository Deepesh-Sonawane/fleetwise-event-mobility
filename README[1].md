# FLEETWISE

**Created by Deepesh Nandakishor Sonawane**  
Independent project

**An explainable event fleet-management prototype built with Python and Streamlit.**

FLEETWISE helps an event logistics operator register guests and vehicles, group guests who permit shared transport, recommend feasible vehicle allocations, and track estimated vehicle return times.

## Run locally

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
streamlit run fleetwise_app.py
```

The app creates `fleetwise.db` beside the Python file. The **Load fictional demo data** button adds sample records so the interface can be demonstrated without real guest information.

## Current capabilities

- Guest / party registration, including flight, destination, party size, sharing preference, equipment, airport-clearance estimate and one-way journey estimate.
- Vehicle registration with passenger capacity, equipment capacity and turnaround buffer.
- Sharing only when guests permit it, have the same destination and fall within the chosen readiness-time window.
- Vehicle suggestions based on capacity, equipment and existing approved booking intervals.
- Estimated return time includes the return journey and turnaround buffer.
- Least-recently-used vehicle preference for basic rotation.
- Operator approval, completion and cancellation controls.
- A second availability check at approval to reduce accidental overlapping assignments.

## Important limitations

This is a demonstration prototype, not a production dispatch system. Flight tracking, live traffic/route ETAs, driver scheduling, user authentication, audit logs, robust concurrent-user locking, backups and persistent cloud database integration are not implemented. Journey and airport-clearance durations are operator-entered estimates. Vehicle return is estimated as a round trip plus turnaround; actual location tracking is not available.

Use fictional data in public demos. Do not enter real dignitary contact details or sensitive itineraries into a publicly accessible prototype.

## Suggested free demo deployment

1. Create a GitHub repository under your own account, e.g. `fleetwise-event-mobility`.
2. Add `fleetwise_app.py`, `requirements.txt`, and `README.md` to the repository.
3. Visit https://share.streamlit.io/ and sign in with GitHub.
4. Select **Create app**, choose your repository, branch `main`, and entrypoint `fleetwise_app.py`.
5. Choose an available app URL such as `fleetwise-yourusername.streamlit.app` and deploy.

The free hosted app is suitable for a portfolio demonstration. The SQLite database on a free app host should not be treated as durable production storage; app restarts/redeployments or platform lifecycle events may affect local data. Use the fictional demo dataset for presentations. Add a managed database before real operational use.

## CV wording (accurate for the current stage)

**FLEETWISE – Event Fleet Management & Dispatch Optimisation System | Independent Project**
- Designed and developed a Python-based fleet-management prototype inspired by airport and hotel transportation coordination at a large literary festival.
- Built an explainable dispatch recommendation engine that groups share-permitted guests by destination and pickup-readiness window, then matches groups to vehicles using passenger and equipment capacity.
- Implemented vehicle scheduling safeguards using estimated round-trip duration and turnaround buffers to identify overlapping bookings, with operator approval and manual override.
- Developed an interactive Streamlit dashboard and SQLite-backed records for guest, fleet and journey management.

Do not describe the project as deployed for or used by the festival unless an actual pilot takes place.

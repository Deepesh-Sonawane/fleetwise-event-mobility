# FLEETWISE

**Created by Deepesh Nandakishor Sonawane**  
Independent project

**An explainable event fleet-management prototype built with Python, Streamlit and SQLite.**

FLEETWISE helps an event logistics operator register guests and vehicles, group guests who permit shared transport, recommend feasible vehicle allocations, and monitor estimated fleet availability.

## Run locally

```bash
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
streamlit run fleetwise_app.py
```

The app creates `fleetwise.db` beside the Python file. Use **Load demo event** in the sidebar to add fictional records for a first walkthrough. The demo button does not duplicate data if the database already contains records.

## How to use FLEETWISE

1. **Fleet:** Add each cab with its passenger seats, equipment capacity and turnaround buffer.
2. **Guests:** Register each guest or travelling party, including arrival time, destination, sharing preference and journey estimates.
3. **Dispatch:** Generate suggestions, review the destination, pickup time, capacity and estimated return, then approve suitable allocations.
4. **Journeys:** Mark approved journeys completed or cancel them. Cancelled guests return to the waiting list.
5. **Overview:** Monitor free cabs, occupied cabs, later bookings and projected availability.

## Current capabilities

- Guest / party registration, including flight, destination, party size, sharing preference, equipment, airport-clearance estimate and one-way journey estimate.
- Vehicle registration, service status and deletion controls.
- A cab with an approved journey cannot be deleted. After its journey is completed or cancelled, it can be removed; past journey records retain the vehicle name.
- Sharing only when guests permit it, have the same destination and fall within the chosen readiness-time window.
- Vehicle suggestions based on passenger capacity, equipment capacity and existing approved booking intervals.
- Batch recommendations reserve provisional time slots, preventing the same cab from being suggested for overlapping new journeys in one recommendation run.
- Estimated cab return includes the return journey and turnaround buffer.
- Fleet availability dashboard with current status, next destination / booking, projected availability and human-readable time remaining.
- Least-recently-used vehicle preference for basic rotation.
- Operator approval, completion and cancellation controls.
- Availability is checked again at approval to reduce accidental overlapping assignments.

## Important limitations

This is a demonstration prototype, not a production dispatch system. Flight tracking, live traffic / route ETAs, driver scheduling, user authentication, audit logs, robust concurrent-user locking, backups and persistent cloud database integration are not implemented. Journey and airport-clearance durations are operator-entered estimates. Vehicle return is estimated as a round trip plus turnaround; actual location tracking is not available.

Use fictional data in public demos. Do not enter real dignitary contact details or sensitive itineraries into a publicly accessible prototype.

## Suggested free demo deployment

1. Create a GitHub repository under your own account, e.g. `fleetwise-event-mobility`.
2. Add `fleetwise_app.py`, `requirements.txt`, and `README.md` to the repository.
3. Visit https://share.streamlit.io/ and sign in with GitHub.
4. Select **Create app**, choose your repository, branch `main`, and the Python entrypoint file.
5. Choose an available app URL and deploy.

If your existing Streamlit app uses a different main filename, either keep that filename when replacing its code or update the **Main file path** in Streamlit to `fleetwise_app.py`.

The hosted app is suitable for a portfolio demonstration. SQLite on a free app host should not be treated as durable production storage; app restarts / redeployments or platform lifecycle events may affect local data. Use the fictional demo dataset for presentations. Add a managed database before real operational use.

## CV wording (accurate for the current stage)

**FLEETWISE – Event Fleet Management & Dispatch Optimisation System | Independent Project**
- Designed and developed a Python-based fleet-management prototype inspired by airport and hotel transportation coordination at a large literary festival.
- Built an explainable dispatch recommendation engine that groups share-permitted guests by destination and pickup-readiness window, then matches groups to vehicles using passenger and equipment capacity.
- Implemented vehicle scheduling safeguards using estimated round-trip duration and turnaround buffers to identify overlapping bookings, with operator approval and manual override.
- Developed an interactive Streamlit dashboard and SQLite-backed records for guest, fleet and journey management.

Do not describe the project as deployed for or used by the festival unless an actual pilot takes place.

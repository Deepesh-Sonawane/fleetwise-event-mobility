"""FLEETWISE: a small, explainable event-transport coordination prototype."""
import sqlite3
from datetime import datetime, timedelta, date, time
from pathlib import Path

import pandas as pd
import streamlit as st

DB_FILE = Path(__file__).with_name("fleetwise.db")
TIME_FORMAT = "%Y-%m-%d %H:%M"


# -------------------- DATABASE --------------------
def connect():
    return sqlite3.connect(DB_FILE, check_same_thread=False)


def setup_database():
    """Create tables and add newer fields to an older prototype database."""
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS guests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, flight TEXT, arrival TEXT NOT NULL,
            destination TEXT NOT NULL, people INTEGER NOT NULL DEFAULT 1,
            preference TEXT NOT NULL DEFAULT 'Shared',
            equipment INTEGER NOT NULL DEFAULT 0,
            clearance_minutes INTEGER NOT NULL DEFAULT 30,
            journey_minutes INTEGER NOT NULL DEFAULT 45,
            status TEXT NOT NULL DEFAULT 'Waiting'
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS vehicles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE, seats INTEGER NOT NULL,
            equipment_capacity INTEGER NOT NULL DEFAULT 0,
            turnaround_minutes INTEGER NOT NULL DEFAULT 15,
            active INTEGER NOT NULL DEFAULT 1,
            last_assigned TEXT
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guest_ids TEXT NOT NULL, vehicle_id INTEGER NOT NULL,
            pickup_time TEXT NOT NULL, return_at TEXT NOT NULL,
            destination TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Approved',
            reason TEXT, vehicle_name TEXT
        )""")
        # Small migrations keep databases made by the first prototype usable.
        migrations = {
            "guests": {
                "clearance_minutes": "INTEGER NOT NULL DEFAULT 30",
                "journey_minutes": "INTEGER NOT NULL DEFAULT 45",
            },
            "vehicles": {
                "turnaround_minutes": "INTEGER NOT NULL DEFAULT 15",
                "active": "INTEGER NOT NULL DEFAULT 1",
            },
            "assignments": {
                "return_at": "TEXT NOT NULL DEFAULT '2099-01-01 00:00'",
                "vehicle_name": "TEXT",
            },
        }
        for table, columns in migrations.items():
            existing = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            for column, definition in columns.items():
                if column not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        # Old prototype bookings had no return estimate. Give them a conservative
        # default estimate (45 min each way + 15 min turnaround).
        con.execute("UPDATE assignments SET return_at = datetime(pickup_time, '+105 minutes') "
                    "WHERE return_at = '2099-01-01 00:00'")
        con.execute("""UPDATE assignments SET vehicle_name = (
            SELECT name FROM vehicles WHERE vehicles.id = assignments.vehicle_id
        ) WHERE vehicle_name IS NULL""")


def table(name):
    with connect() as con:
        return pd.read_sql_query(f"SELECT * FROM {name}", con)


def add_guest(values):
    with connect() as con:
        con.execute("""INSERT INTO guests
            (name, flight, arrival, destination, people, preference, equipment,
             clearance_minutes, journey_minutes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", values)


def add_vehicle(values):
    with connect() as con:
        con.execute("""INSERT INTO vehicles
            (name, seats, equipment_capacity, turnaround_minutes)
            VALUES (?, ?, ?, ?)""", values)


def delete_vehicle(vehicle_id):
    """Delete a cab only when it has no currently approved journey."""
    with connect() as con:
        active_booking = con.execute(
            "SELECT COUNT(*) FROM assignments WHERE vehicle_id=? AND status='Approved'",
            (int(vehicle_id),)
        ).fetchone()[0]
        if active_booking:
            return False, "This cab has an approved journey. Cancel or complete that journey before deleting it."
        con.execute("DELETE FROM vehicles WHERE id=?", (int(vehicle_id),))
    return True, "Cab deleted. Past journey records have been preserved."


# -------------------- SCHEDULING LOGIC --------------------
def parse_time(value):
    return datetime.strptime(value, TIME_FORMAT)


def intervals_overlap(start_a, end_a, start_b, end_b):
    """True when two vehicle bookings overlap."""
    return start_a < end_b and start_b < end_a


def vehicle_is_free(vehicle_id, start, end):
    """Check approved journeys; a cab is busy until its estimated return."""
    bookings = table("assignments")
    if bookings.empty:
        return True
    bookings = bookings[(bookings.vehicle_id == vehicle_id) & (bookings.status == "Approved")]
    for _, booking in bookings.iterrows():
        if intervals_overlap(start, end, parse_time(booking.pickup_time), parse_time(booking.return_at)):
            return False
    return True


def fleet_availability(vehicles, assignments, now=None):
    """Build a live estimate of each vehicle's current and next availability."""
    now = now or datetime.now()
    rows = []
    for _, vehicle in vehicles.iterrows():
        if int(vehicle.active) != 1:
            rows.append({
                "Cab": vehicle["name"], "Status": "Out of service",
                "Current / next destination": "—", "Projected availability": "Unavailable",
                "Time until available": "—", "Seats": int(vehicle.seats),
                "Equipment capacity": int(vehicle.equipment_capacity),
            })
            continue

        bookings = assignments[
            (assignments.vehicle_id == vehicle.id) &
            (assignments.status == "Approved")
        ].copy() if not assignments.empty else pd.DataFrame()

        if bookings.empty:
            rows.append({
                "Cab": vehicle["name"], "Status": "Available now",
                "Current / next destination": "—", "Projected availability": "Now",
                "Time until available": "0 min", "Seats": int(vehicle.seats),
                "Equipment capacity": int(vehicle.equipment_capacity),
            })
            continue

        bookings["start_dt"] = pd.to_datetime(bookings["pickup_time"], errors="coerce")
        bookings["end_dt"] = pd.to_datetime(bookings["return_at"], errors="coerce")
        bookings = bookings.dropna(subset=["start_dt", "end_dt"]).sort_values("start_dt")

        current = bookings[
            (bookings.start_dt <= now) & (bookings.end_dt > now)
        ]
        upcoming = bookings[bookings.start_dt > now]

        if not current.empty:
            booking = current.sort_values("end_dt").iloc[-1]
            available_at = booking.end_dt.to_pydatetime()
            status = "On journey / reserved"
            destination = str(booking["destination"])
        elif not upcoming.empty:
            booking = upcoming.iloc[0]
            available_at = now
            status = "Available now · upcoming booking"
            destination = f"Next: {booking['destination']} ({booking['pickup_time']})"
        else:
            booking = bookings.sort_values("end_dt").iloc[-1]
            available_at = now
            status = "Available now"
            destination = "—"

        # If the cab is currently occupied, its current booking's estimated
        # return_at already includes the return journey and turnaround buffer.
        if available_at > now:
            remaining = max(0, int((available_at - now).total_seconds() // 60))
            projected = available_at.strftime(TIME_FORMAT)
            time_left = f"{remaining} min"
        else:
            projected = "Now"
            time_left = "0 min"

        rows.append({
            "Cab": vehicle["name"], "Status": status,
            "Current / next destination": destination,
            "Projected availability": projected, "Time until available": time_left,
            "Seats": int(vehicle.seats),
            "Equipment capacity": int(vehicle.equipment_capacity),
        })
    return pd.DataFrame(rows)


def make_groups(guests, window_minutes, fleet):
    """Group compatible guests without exceeding any available vehicle's capacity."""
    guests = guests.copy()
    guests["ready_at"] = pd.to_datetime(guests["arrival"]) + pd.to_timedelta(
        guests["clearance_minutes"], unit="m")
    guests = guests.sort_values("ready_at")
    groups, used = [], set()

    for _, first in guests.iterrows():
        if int(first.id) in used:
            continue
        group = [first]
        used.add(int(first.id))
        if first.preference == "Shared":
            for _, candidate in guests.iterrows():
                if int(candidate.id) in used or candidate.preference != "Shared":
                    continue
                if candidate.destination.strip().casefold() != first.destination.strip().casefold():
                    continue
                gap = abs((candidate.ready_at - first.ready_at).total_seconds()) / 60
                if gap <= window_minutes:
                    proposed = group + [candidate]
                    people = sum(int(person.people) for person in proposed)
                    equipment = sum(int(person.equipment) for person in proposed)
                    # Only combine them if at least one active vehicle can carry the group.
                    fits_a_vehicle = any(
                        int(car.seats) >= people and int(car.equipment_capacity) >= equipment
                        for _, car in fleet.iterrows()
                    )
                    if fits_a_vehicle:
                        group.append(candidate)
                        used.add(int(candidate.id))
        groups.append(group)
    return groups


def suggest_allocations(window_minutes=20, now=None):
    """Suggest feasible cab bookings, considering seats, equipment and return time."""
    guests, vehicles = table("guests"), table("vehicles")
    waiting = guests[guests.status == "Waiting"].copy()
    fleet = vehicles[vehicles.active == 1].copy()
    if waiting.empty:
        return [], "There are no waiting guests."
    if fleet.empty:
        return [], "There are no active vehicles in the fleet."

    # Rotate fairly: vehicles least recently assigned are considered first.
    fleet["last_used"] = pd.to_datetime(fleet["last_assigned"], errors="coerce")
    fleet = fleet.sort_values("last_used", na_position="first")
    proposals = []
    # Track provisional slots created in this recommendation batch so one cab
    # cannot be offered to two overlapping guest groups before either is approved.
    proposed_slots = {int(vehicle_id): [] for vehicle_id in fleet.id.tolist()}

    for group in make_groups(waiting, window_minutes, fleet):
        passenger_count = sum(int(g.people) for g in group)
        equipment_count = sum(int(g.equipment) for g in group)
        pickup = min(g.ready_at.to_pydatetime() for g in group)
        # Same-destination groups use the longest stated one-way journey estimate.
        journey_minutes = max(int(g.journey_minutes) for g in group)
        destination = group[0].destination
        guest_ids = [int(g.id) for g in group]
        guest_names = ", ".join(str(g["name"]) for g in group)
        selected = None
        selected_return = None

        for _, vehicle in fleet.iterrows():
            if int(vehicle.seats) < passenger_count or int(vehicle.equipment_capacity) < equipment_count:
                continue
            return_at = pickup + timedelta(minutes=(2 * journey_minutes + int(vehicle.turnaround_minutes)))
            vehicle_id = int(vehicle.id)
            overlaps_new_suggestion = any(
                intervals_overlap(pickup, return_at, slot_start, slot_end)
                for slot_start, slot_end in proposed_slots.get(vehicle_id, [])
            )
            if vehicle_is_free(vehicle_id, pickup, return_at) and not overlaps_new_suggestion:
                selected, selected_return = vehicle, return_at
                proposed_slots.setdefault(vehicle_id, []).append((pickup, return_at))
                break

        reason = (f"{passenger_count} passenger(s); {equipment_count} equipment unit(s). "
                  f"Pickup includes guest clearance time. Estimated cab return includes "
                  f"{journey_minutes} min each way plus turnaround.")
        if selected is None:
            proposals.append({
                "guest_ids": guest_ids, "Guests": guest_names,
                "Pickup": pickup.strftime(TIME_FORMAT), "Destination": destination,
                "Passengers": passenger_count, "Vehicle": "No feasible vehicle",
                "Estimated return": "—",
                "Reason": "No active vehicle has enough capacity and a free time slot. "
                          "Try a different time, add a suitable vehicle, or review the journey estimate.",
            })
        else:
            proposals.append({
                "guest_ids": guest_ids, "vehicle_id": int(selected.id),
                "Guests": guest_names, "Pickup": pickup.strftime(TIME_FORMAT),
                "Destination": destination, "Passengers": passenger_count,
                "Vehicle": str(selected["name"]), "Estimated return": selected_return.strftime(TIME_FORMAT),
                "Reason": reason,
            })
    return proposals, None


def approve(proposal):
    """Recheck the time slot before saving, to avoid stale/double approvals."""
    start, end = parse_time(proposal["Pickup"]), parse_time(proposal["Estimated return"])
    vehicle_id = proposal["vehicle_id"]
    with connect() as con:
        active = con.execute("SELECT active FROM vehicles WHERE id=?", (vehicle_id,)).fetchone()
    if not active or active[0] != 1:
        return False, "This vehicle is no longer in service. Generate fresh suggestions."
    if not vehicle_is_free(vehicle_id, start, end):
        return False, "This vehicle has since been booked for an overlapping journey. Generate fresh suggestions."
    ids = proposal["guest_ids"]
    with connect() as con:
        for guest_id in ids:
            row = con.execute("SELECT status FROM guests WHERE id=?", (guest_id,)).fetchone()
            if not row or row[0] != "Waiting":
                return False, "At least one guest is no longer waiting. Generate fresh suggestions."
        con.execute("""INSERT INTO assignments
            (guest_ids, vehicle_id, pickup_time, return_at, destination, reason, vehicle_name)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (",".join(map(str, ids)), vehicle_id, proposal["Pickup"],
             proposal["Estimated return"], proposal["Destination"], proposal["Reason"], proposal["Vehicle"]))
        con.executemany("UPDATE guests SET status='Assigned' WHERE id=?", [(i,) for i in ids])
        con.execute("UPDATE vehicles SET last_assigned=? WHERE id=?",
                    (datetime.now().strftime(TIME_FORMAT), vehicle_id))
    return True, "Allocation approved. The vehicle is reserved until its estimated return time."


def complete(assignment_id, guest_ids):
    with connect() as con:
        con.execute("UPDATE assignments SET status='Completed' WHERE id=? AND status='Approved'",
                    (assignment_id,))
        con.executemany("UPDATE guests SET status='Transported' WHERE id=?",
                        [(int(i),) for i in guest_ids.split(",") if i])


def cancel(assignment_id, guest_ids):
    with connect() as con:
        con.execute("UPDATE assignments SET status='Cancelled' WHERE id=? AND status='Approved'",
                    (assignment_id,))
        con.executemany("UPDATE guests SET status='Waiting' WHERE id=?",
                        [(int(i),) for i in guest_ids.split(",") if i])


def seed_demo():
    """Add clearly labelled fictional records for a safe demonstration."""
    if not table("guests").empty or not table("vehicles").empty:
        return False
    now = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=35)
    sample_guests = [
        ("Demo Guest A", "AI 501", (now).strftime(TIME_FORMAT), "Festival Hotel", 1, "Shared", 1, 20, 35),
        ("Demo Guest B", "6E 214", (now + timedelta(minutes=8)).strftime(TIME_FORMAT), "Festival Hotel", 1, "Shared", 0, 15, 35),
        ("Demo Performer", "UK 821", (now + timedelta(minutes=12)).strftime(TIME_FORMAT), "Festival Hotel", 1, "Individual", 3, 25, 40),
        ("Demo Guest C", "AI 602", (now + timedelta(minutes=65)).strftime(TIME_FORMAT), "City Hotel", 1, "Individual", 0, 20, 30),
    ]
    sample_vehicles = [("Demo Cab 01", 4, 2, 15), ("Demo Cab 02", 4, 4, 20), ("Demo Van 01", 7, 8, 25)]
    with connect() as con:
        con.executemany("""INSERT INTO guests
            (name, flight, arrival, destination, people, preference, equipment,
             clearance_minutes, journey_minutes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", sample_guests)
        con.executemany("""INSERT INTO vehicles
            (name, seats, equipment_capacity, turnaround_minutes) VALUES (?, ?, ?, ?)""", sample_vehicles)
    return True


# -------------------- STREAMLIT INTERFACE --------------------
st.set_page_config(page_title="FLEETWISE", page_icon="🚘", layout="wide")
setup_database()
st.title("FLEETWISE")
st.caption("Event mobility management | Explainable dispatch recommendations")
st.info("Demonstration prototype. Use fictional guest data here; live flight feeds, multi-user controls and production-grade cloud storage are not yet connected.")

if st.sidebar.button("Load fictional demo data"):
    if seed_demo():
        st.sidebar.success("Demo records added.")
    else:
        st.sidebar.warning("The database already contains records. Clear it manually before loading the demo again.")

# Refresh data on every rerun.
guests, vehicles, assignments = table("guests"), table("vehicles"), table("assignments")
waiting_count = int((guests.status == "Waiting").sum()) if not guests.empty else 0
active_bookings = int((assignments.status == "Approved").sum()) if not assignments.empty else 0
fleet_view = fleet_availability(vehicles, assignments)
available_count = int(fleet_view["Status"].str.startswith("Available now").sum()) if not fleet_view.empty else 0
occupied_count = int((fleet_view["Status"] == "On journey / reserved").sum()) if not fleet_view.empty else 0
out_of_service_count = int((fleet_view["Status"] == "Out of service").sum()) if not fleet_view.empty else 0

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Guests", len(guests))
m2.metric("Waiting", waiting_count)
m3.metric("Total cabs", len(vehicles))
m4.metric("Free now", available_count)
m5.metric("Occupied", occupied_count)

tabs = st.tabs(["Overview", "Guests", "Fleet", "Dispatch", "Journeys"])

with tabs[0]:
    st.subheader("Live fleet availability")
    st.caption("Availability is calculated from approved bookings and their estimated return times. It is not GPS-confirmed.")
    if fleet_view.empty:
        st.info("Register vehicles in the Fleet tab to see availability.")
    else:
        st.dataframe(fleet_view, use_container_width=True, hide_index=True)
        st.caption(
            f"{available_count} cab(s) free now · {occupied_count} cab(s) currently reserved · "
            f"{out_of_service_count} cab(s) out of service. "
            "Projected return includes the estimated return journey and turnaround buffer."
        )

    st.divider()
    st.subheader("Waiting guests")
    if guests.empty or waiting_count == 0:
        st.caption("No guests currently waiting.")
    else:
        st.dataframe(
            guests[guests.status == "Waiting"][["name", "flight", "arrival", "destination", "preference"]],
            use_container_width=True, hide_index=True
        )

with tabs[1]:
    st.subheader("Register a guest or travelling party")
    with st.form("guest_form", clear_on_submit=True):
        name = st.text_input("Guest / party name")
        flight = st.text_input("Flight number (optional)")
        col1, col2 = st.columns(2)
        arrival_date = col1.date_input("Flight arrival date", value=date.today())
        arrival_time = col2.time_input("Scheduled arrival time", value=time(10, 0))
        destination = st.text_input("Destination / hotel", "Festival Hotel")
        col1, col2, col3 = st.columns(3)
        people = col1.number_input("Passengers", 1, 100, 1)
        preference = col2.selectbox("Sharing preference", ["Shared", "Individual"])
        equipment = col3.number_input("Equipment units", 0, 100, 0)
        col1, col2 = st.columns(2)
        clearance = col1.number_input("Estimated airport clearance (minutes)", 0, 240, 30)
        journey = col2.number_input("One-way journey estimate (minutes)", 5, 300, 45)
        if st.form_submit_button("Add guest", type="primary"):
            if name.strip() and destination.strip():
                arrival = datetime.combine(arrival_date, arrival_time).strftime(TIME_FORMAT)
                add_guest((name.strip(), flight.strip(), arrival, destination.strip(), int(people),
                           preference, int(equipment), int(clearance), int(journey)))
                st.success("Guest added.")
                st.rerun()
            else:
                st.error("Enter a guest/party name and destination.")
    st.subheader("Guest register")
    guests = table("guests")
    if guests.empty:
        st.caption("No guests registered.")
    else:
        st.dataframe(guests.drop(columns=["id"]), use_container_width=True, hide_index=True)
        waiting_ids = guests[guests.status == "Waiting"].id.tolist()
        if waiting_ids:
            remove_id = st.selectbox("Remove a waiting guest", waiting_ids,
                                     format_func=lambda value: f"Guest #{value}: {guests.loc[guests.id == value, 'name'].iloc[0]}")
            if st.button("Remove selected guest"):
                with connect() as con:
                    con.execute("DELETE FROM guests WHERE id=? AND status='Waiting'", (int(remove_id),))
                st.rerun()

with tabs[2]:
    st.subheader("Register a vehicle")
    with st.form("vehicle_form", clear_on_submit=True):
        vehicle_name = st.text_input("Vehicle name / registration", placeholder="Cab 01")
        col1, col2, col3 = st.columns(3)
        seats = col1.number_input("Passenger seats", 1, 100, 4)
        equipment_capacity = col2.number_input("Equipment capacity (units)", 0, 100, 2)
        turnaround = col3.number_input("Turnaround buffer (minutes)", 0, 180, 15)
        if st.form_submit_button("Add vehicle", type="primary"):
            if vehicle_name.strip():
                try:
                    add_vehicle((vehicle_name.strip(), int(seats), int(equipment_capacity), int(turnaround)))
                    st.success("Vehicle added.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("That vehicle name already exists.")
            else:
                st.error("Enter a vehicle name.")
    st.subheader("Fleet register")
    vehicles = table("vehicles")
    if vehicles.empty:
        st.caption("No vehicles registered.")
    else:
        st.dataframe(vehicles[["name", "seats", "equipment_capacity", "turnaround_minutes", "active", "last_assigned"]],
                     use_container_width=True, hide_index=True)
        selected_vehicle = st.selectbox("Vehicle to change", vehicles.id.tolist(),
                                        format_func=lambda value: vehicles.loc[vehicles.id == value, "name"].iloc[0])
        current_active = int(vehicles.loc[vehicles.id == selected_vehicle, "active"].iloc[0])
        if st.button("Take vehicle out of service" if current_active else "Return vehicle to service"):
            with connect() as con:
                con.execute("UPDATE vehicles SET active=? WHERE id=?", (0 if current_active else 1, int(selected_vehicle)))
            st.rerun()

with tabs[3]:
    st.subheader("Dispatch recommendations")
    st.write("Recommendations are advisory. Review each proposal and approve it before dispatch.")
    st.markdown("**Current cab availability**")
    if fleet_view.empty:
        st.caption("No vehicles registered yet.")
    else:
        st.dataframe(
            fleet_view[["Cab", "Status", "Projected availability", "Time until available", "Seats", "Equipment capacity"]],
            use_container_width=True, hide_index=True
        )
    window = st.slider("Maximum arrival-readiness gap for sharing (minutes)", 5, 90, 20, 5)
    if st.button("Generate / refresh recommendations", type="primary"):
        proposals, message = suggest_allocations(window)
        st.session_state["proposals"] = proposals
        if message:
            st.info(message)
    proposals = st.session_state.get("proposals", [])
    if proposals:
        for index, proposal in enumerate(proposals):
            with st.container(border=True):
                st.markdown(f"**{proposal['Guests']}**")
                st.write(f"Pickup: {proposal['Pickup']} | Destination: {proposal['Destination']}")
                st.write(f"Passengers: {proposal['Passengers']} | Vehicle: {proposal['Vehicle']}")
                st.write(f"Estimated vehicle return: {proposal['Estimated return']}")
                st.caption(proposal["Reason"])
                if proposal["Vehicle"] != "No feasible vehicle":
                    if st.button("Approve this allocation", key=f"approve_{index}"):
                        ok, message = approve(proposal)
                        if ok:
                            st.success(message)
                            st.session_state["proposals"] = []
                        else:
                            st.error(message)
                        st.rerun()
    else:
        st.caption("Generate recommendations after registering guests and vehicles.")

with tabs[4]:
    st.subheader("Journey register")
    assignments = table("assignments")
    if assignments.empty:
        st.caption("No journeys have been approved yet.")
    else:
        vehicle_names = dict(zip(vehicles.id, vehicles.name)) if not vehicles.empty else {}
        for _, booking in assignments.sort_values("pickup_time").iterrows():
            with st.container(border=True):
                saved_name = booking.get("vehicle_name", None)
                cab_label = saved_name if isinstance(saved_name, str) and saved_name else vehicle_names.get(booking.vehicle_id, "Deleted vehicle")
                st.markdown(f"**Journey #{booking.id} · {cab_label}**")
                st.write(f"Pickup: {booking.pickup_time} | Estimated return: {booking.return_at}")
                st.write(f"Destination: {booking.destination} | Status: {booking.status}")
                st.caption(booking.reason)
                if booking.status == "Approved":
                    col1, col2 = st.columns(2)
                    if col1.button("Mark completed", key=f"done_{booking.id}"):
                        complete(int(booking.id), booking.guest_ids)
                        st.rerun()
                    if col2.button("Cancel booking", key=f"cancel_{booking.id}"):
                        cancel(int(booking.id), booking.guest_ids)
                        st.rerun()

st.divider()
st.caption("FLEETWISE · Created by Deepesh Nandakishor Sonawane · Independent Python prototype")

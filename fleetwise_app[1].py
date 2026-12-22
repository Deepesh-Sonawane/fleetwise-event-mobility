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
            reason TEXT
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
            if vehicle_is_free(int(vehicle.id), pickup, return_at):
                selected, selected_return = vehicle, return_at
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
            (guest_ids, vehicle_id, pickup_time, return_at, destination, reason)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (",".join(map(str, ids)), vehicle_id, proposal["Pickup"],
             proposal["Estimated return"], proposal["Destination"], proposal["Reason"]))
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
available_count = 0
if not vehicles.empty:
    for _, vehicle in vehicles[vehicles.active == 1].iterrows():
        future = assignments[(assignments.vehicle_id == vehicle.id) & (assignments.status == "Approved")] if not assignments.empty else pd.DataFrame()
        if future.empty or not any(parse_time(row.return_at) > datetime.now() for _, row in future.iterrows()):
            available_count += 1

m1, m2, m3, m4 = st.columns(4)
m1.metric("Guests", len(guests))
m2.metric("Waiting", waiting_count)
m3.metric("Vehicles", len(vehicles))
m4.metric("Active bookings", active_bookings)

tabs = st.tabs(["Overview", "Guests", "Fleet", "Dispatch", "Journeys"])

with tabs[0]:
    st.subheader("Operations overview")
    left, right = st.columns(2)
    with left:
        st.markdown("**Waiting guests**")
        if guests.empty or waiting_count == 0:
            st.caption("No guests currently waiting.")
        else:
            st.dataframe(guests[guests.status == "Waiting"][["name", "flight", "arrival", "destination", "preference"]],
                         use_container_width=True, hide_index=True)
    with right:
        st.markdown("**Fleet status**")
        if vehicles.empty:
            st.caption("No vehicles registered yet.")
        else:
            display = vehicles[["name", "seats", "equipment_capacity", "active"]].copy()
            display["Status"] = display.active.map({1: "In service", 0: "Out of service"})
            st.dataframe(display.drop(columns="active"), use_container_width=True, hide_index=True)
    st.caption("A vehicle is reserved from its planned pickup until its estimated return and turnaround are complete.")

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
                st.markdown(f"**Journey #{booking.id} · {vehicle_names.get(booking.vehicle_id, 'Vehicle')}**")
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

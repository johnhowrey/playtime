"""Route optimizer for open house tours.

Solves a time-windowed routing problem: given a set of open houses with
scheduled windows, find the visit order that lets you see all (or as many
as possible) while minimizing total driving time.

Uses free OpenStreetMap/Nominatim geocoding and OSRM for drive times.
"""

import itertools
import logging
import math
import time
from datetime import datetime, timedelta

import requests

from .models import OpenHouse

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_TABLE_URL = "http://router.project-osrm.org/table/v1/driving"
OSRM_ROUTE_URL = "http://router.project-osrm.org/route/v1/driving"

# How long you want to spend at each open house (minutes)
VISIT_DURATION_MINUTES = 20


def plan_tour(listings: list[OpenHouse], config: dict) -> tuple[list[dict], float]:
    """Plan an optimized driving tour of open houses.

    Returns:
        Tuple of (schedule, total_drive_minutes) where schedule is a list of
        dicts with keys: stop, listing, arrive_by, drive_minutes, lat, lng
    """
    if not listings:
        return [], 0.0

    # Filter to listings with scheduled open house times
    timed = [l for l in listings if l.open_house_start]
    untimed = [l for l in listings if not l.open_house_start]

    if not timed and not untimed:
        return [], 0.0

    all_listings = timed + untimed

    # Step 1: Geocode all addresses
    logger.info("Geocoding addresses...")
    coords = _geocode_all(all_listings)
    geocoded = [(listing, coord) for listing, coord in zip(all_listings, coords) if coord]

    if not geocoded:
        logger.warning("Could not geocode any addresses. Returning time-sorted list.")
        return _fallback_schedule(timed + untimed), 0.0

    # Step 2: Get drive time matrix using OSRM
    logger.info("Computing drive times...")
    drive_matrix = _get_drive_time_matrix(geocoded)

    # Step 3: Optimize the route
    logger.info("Optimizing route...")
    if len(geocoded) <= 10:
        order = _optimize_exact(geocoded, drive_matrix)
    else:
        order = _optimize_greedy(geocoded, drive_matrix)

    # Step 4: Build the schedule with arrival times
    schedule = _build_schedule(geocoded, order, drive_matrix)

    total_drive = sum(entry["drive_minutes"] for entry in schedule)

    return schedule, total_drive


def _geocode_all(listings: list[OpenHouse]) -> list[tuple[float, float] | None]:
    """Geocode a list of listings using Nominatim."""
    coords = []
    session = requests.Session()
    session.headers["User-Agent"] = "OpenHouseFinder/1.0"

    for listing in listings:
        query = listing.full_address
        try:
            resp = session.get(
                NOMINATIM_URL,
                params={"q": query, "format": "json", "limit": "1"},
                timeout=10,
            )
            data = resp.json()
            if data:
                lat = float(data[0]["lat"])
                lng = float(data[0]["lon"])
                coords.append((lat, lng))
                logger.debug(f"  Geocoded: {query} -> ({lat}, {lng})")
            else:
                logger.debug(f"  No results for: {query}")
                coords.append(None)
        except Exception as e:
            logger.debug(f"  Geocode failed for {query}: {e}")
            coords.append(None)

        # Nominatim rate limit: 1 request per second
        time.sleep(1.1)

    return coords


def _get_drive_time_matrix(
    geocoded: list[tuple[OpenHouse, tuple[float, float]]],
) -> list[list[float]]:
    """Get driving time matrix using OSRM Table service.

    Returns matrix[i][j] = drive time in minutes from i to j.
    """
    n = len(geocoded)

    # Build coordinates string for OSRM (lng,lat format)
    coord_str = ";".join(f"{coord[1]},{coord[0]}" for _, coord in geocoded)
    url = f"{OSRM_TABLE_URL}/{coord_str}"

    try:
        resp = requests.get(
            url,
            params={"annotations": "duration"},
            timeout=30,
        )
        data = resp.json()

        if data.get("code") == "Ok":
            durations = data["durations"]
            # Convert seconds to minutes
            return [[d / 60 if d is not None else 999 for d in row] for row in durations]
    except Exception as e:
        logger.warning(f"OSRM table request failed: {e}")

    # Fallback: estimate drive times from straight-line distance
    logger.info("Using distance-based drive time estimates.")
    return _estimate_drive_matrix(geocoded)


def _estimate_drive_matrix(
    geocoded: list[tuple[OpenHouse, tuple[float, float]]],
) -> list[list[float]]:
    """Estimate drive times from straight-line distances.

    Uses haversine distance * 1.4 (road factor) / avg speed of 30 mph.
    """
    n = len(geocoded)
    matrix = [[0.0] * n for _ in range(n)]

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            dist_km = _haversine(geocoded[i][1], geocoded[j][1])
            # Assume roads add ~40% distance, average 45 km/h in suburbs
            road_km = dist_km * 1.4
            minutes = (road_km / 45) * 60
            matrix[i][j] = max(minutes, 2.0)  # Minimum 2 minutes

    return matrix


def _haversine(coord1: tuple[float, float], coord2: tuple[float, float]) -> float:
    """Calculate haversine distance in km between two (lat, lng) points."""
    lat1, lon1 = math.radians(coord1[0]), math.radians(coord1[1])
    lat2, lon2 = math.radians(coord2[0]), math.radians(coord2[1])

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(math.sqrt(a))

    return 6371 * c


def _optimize_exact(
    geocoded: list[tuple[OpenHouse, tuple[float, float]]],
    drive_matrix: list[list[float]],
) -> list[int]:
    """Find optimal order using brute force (for small sets, <= 10).

    Considers both drive time and open house time windows.
    """
    n = len(geocoded)
    indices = list(range(n))
    best_order = indices
    best_cost = float("inf")

    for perm in itertools.permutations(indices):
        cost = _evaluate_route(list(perm), geocoded, drive_matrix)
        if cost < best_cost:
            best_cost = cost
            best_order = list(perm)

    return best_order


def _optimize_greedy(
    geocoded: list[tuple[OpenHouse, tuple[float, float]]],
    drive_matrix: list[list[float]],
) -> list[int]:
    """Greedy nearest-neighbor with time-window awareness for larger sets.

    Groups listings by open house start time, then optimizes within groups.
    """
    n = len(geocoded)

    # Separate timed and untimed listings
    timed_indices = [i for i in range(n) if geocoded[i][0].open_house_start]
    untimed_indices = [i for i in range(n) if not geocoded[i][0].open_house_start]

    # Sort timed by start time
    timed_indices.sort(key=lambda i: geocoded[i][0].open_house_start)

    # Group timed listings by overlapping windows
    groups = []
    current_group = []
    for idx in timed_indices:
        listing = geocoded[idx][0]
        if not current_group:
            current_group.append(idx)
        else:
            prev_listing = geocoded[current_group[-1]][0]
            # If this listing's window overlaps with the previous group
            if (
                listing.open_house_start
                and prev_listing.open_house_end
                and listing.open_house_start <= prev_listing.open_house_end
            ):
                current_group.append(idx)
            else:
                groups.append(current_group)
                current_group = [idx]
    if current_group:
        groups.append(current_group)

    # Within each group, do nearest-neighbor
    order = []
    for group in groups:
        if len(group) == 1:
            order.extend(group)
        else:
            group_order = _nearest_neighbor(group, drive_matrix, order[-1] if order else None)
            order.extend(group_order)

    # Add untimed listings at the end, nearest-neighbor from last timed
    if untimed_indices:
        last = order[-1] if order else None
        untimed_order = _nearest_neighbor(untimed_indices, drive_matrix, last)
        order.extend(untimed_order)

    return order


def _nearest_neighbor(
    indices: list[int],
    drive_matrix: list[list[float]],
    start_from: int | None = None,
) -> list[int]:
    """Order indices by nearest-neighbor heuristic."""
    if len(indices) <= 1:
        return indices

    remaining = set(indices)
    order = []

    if start_from is not None and start_from not in remaining:
        # Find nearest to start_from
        current = min(remaining, key=lambda j: drive_matrix[start_from][j])
    else:
        current = indices[0]

    order.append(current)
    remaining.remove(current)

    while remaining:
        nearest = min(remaining, key=lambda j: drive_matrix[current][j])
        order.append(nearest)
        remaining.remove(nearest)
        current = nearest

    return order


def _evaluate_route(
    order: list[int],
    geocoded: list[tuple[OpenHouse, tuple[float, float]]],
    drive_matrix: list[list[float]],
) -> float:
    """Evaluate a route's total cost (drive time + lateness penalties)."""
    total_cost = 0.0
    current_time = None

    for k, idx in enumerate(order):
        listing = geocoded[idx][0]

        if k == 0:
            # Start: try to arrive at first open house start
            if listing.open_house_start:
                current_time = listing.open_house_start
            else:
                current_time = datetime.now()
            continue

        prev_idx = order[k - 1]
        drive_time = drive_matrix[prev_idx][idx]
        total_cost += drive_time

        if current_time:
            arrival = current_time + timedelta(minutes=VISIT_DURATION_MINUTES + drive_time)

            # Penalty for arriving after open house ends
            if listing.open_house_end and arrival > listing.open_house_end:
                late_minutes = (arrival - listing.open_house_end).total_seconds() / 60
                total_cost += late_minutes * 10  # Heavy penalty for missing

            # Penalty for arriving before open house starts (wasted wait time)
            if listing.open_house_start and arrival < listing.open_house_start:
                wait_minutes = (listing.open_house_start - arrival).total_seconds() / 60
                total_cost += wait_minutes * 0.5  # Mild penalty for waiting

            current_time = arrival

    return total_cost


def _build_schedule(
    geocoded: list[tuple[OpenHouse, tuple[float, float]]],
    order: list[int],
    drive_matrix: list[list[float]],
) -> list[dict]:
    """Build a human-readable schedule from the optimized order."""
    schedule = []
    current_time = None

    for k, idx in enumerate(order):
        listing, coord = geocoded[idx]

        if k == 0:
            if listing.open_house_start:
                current_time = listing.open_house_start - timedelta(minutes=10)
                arrive_by = current_time.strftime("%I:%M %p")
            else:
                arrive_by = "First stop"
                current_time = datetime.now()

            schedule.append(
                {
                    "stop": 1,
                    "listing": listing,
                    "arrive_by": arrive_by,
                    "drive_minutes": 0,
                    "lat": coord[0],
                    "lng": coord[1],
                }
            )
            current_time = current_time + timedelta(minutes=VISIT_DURATION_MINUTES)
            continue

        prev_idx = order[k - 1]
        drive_time = drive_matrix[prev_idx][idx]
        arrival = current_time + timedelta(minutes=drive_time)

        # If open house hasn't started yet, adjust arrival
        if listing.open_house_start and arrival < listing.open_house_start:
            arrive_by = listing.open_house_start.strftime("%I:%M %p")
            current_time = listing.open_house_start + timedelta(minutes=VISIT_DURATION_MINUTES)
        else:
            arrive_by = arrival.strftime("%I:%M %p")
            current_time = arrival + timedelta(minutes=VISIT_DURATION_MINUTES)

        schedule.append(
            {
                "stop": k + 1,
                "listing": listing,
                "arrive_by": arrive_by,
                "drive_minutes": drive_time,
                "lat": coord[0],
                "lng": coord[1],
            }
        )

    return schedule


def _fallback_schedule(listings: list[OpenHouse]) -> list[dict]:
    """Create a simple time-sorted schedule when geocoding fails."""
    timed = sorted(
        [l for l in listings if l.open_house_start],
        key=lambda l: l.open_house_start,
    )
    untimed = [l for l in listings if not l.open_house_start]

    schedule = []
    for i, listing in enumerate(timed + untimed, 1):
        arrive_by = listing.open_house_start.strftime("%I:%M %p") if listing.open_house_start else "TBD"
        schedule.append(
            {
                "stop": i,
                "listing": listing,
                "arrive_by": arrive_by,
                "drive_minutes": 0,
                "lat": 0,
                "lng": 0,
            }
        )

    return schedule

"""Tests for core open house finder logic."""

import math
from datetime import datetime, timedelta, timezone

from finder.models import OpenHouse
from finder.router import _haversine, _estimate_drive_matrix, _nearest_neighbor, _fallback_schedule


def _make_listing(**kwargs) -> OpenHouse:
    defaults = dict(
        address="123 Main St",
        city="Austin",
        state="TX",
        zip_code="78701",
        price=400000,
        beds=3,
        baths=2.0,
        sqft=1800,
        property_type="House",
        open_house_start=None,
        open_house_end=None,
        listing_url="https://example.com",
        source="Test",
    )
    defaults.update(kwargs)
    return OpenHouse(**defaults)


class TestOpenHouseModel:
    def test_full_address(self):
        listing = _make_listing()
        assert listing.full_address == "123 Main St, Austin, TX 78701"

    def test_price_display(self):
        assert _make_listing(price=450000).price_display == "$450,000"
        assert _make_listing(price=1250000).price_display == "$1.25M"

    def test_beds_baths_display(self):
        assert _make_listing(beds=3, baths=2.0).beds_baths_display == "3bd / 2ba"
        assert _make_listing(beds=4, baths=2.5).beds_baths_display == "4bd / 2.5ba"

    def test_sqft_display(self):
        assert _make_listing(sqft=1800).sqft_display == "1,800 sqft"
        assert _make_listing(sqft=0).sqft_display == "N/A"

    def test_open_house_display(self):
        start = datetime(2025, 3, 15, 13, 0, tzinfo=timezone.utc)
        end = datetime(2025, 3, 15, 16, 0, tzinfo=timezone.utc)
        listing = _make_listing(open_house_start=start, open_house_end=end)
        display = listing.open_house_display
        assert "Sat" in display
        assert "Mar" in display

    def test_open_house_display_no_time(self):
        assert _make_listing().open_house_display == "TBD"


class TestRouter:
    def test_haversine(self):
        # Austin to Dallas: ~290 km
        austin = (30.2672, -97.7431)
        dallas = (32.7767, -96.7970)
        dist = _haversine(austin, dallas)
        assert 270 < dist < 310

    def test_haversine_same_point(self):
        point = (30.2672, -97.7431)
        assert _haversine(point, point) == 0.0

    def test_estimate_drive_matrix(self):
        listings = [
            (_make_listing(address="A"), (30.27, -97.74)),
            (_make_listing(address="B"), (30.30, -97.70)),
        ]
        matrix = _estimate_drive_matrix(listings)
        assert len(matrix) == 2
        assert matrix[0][0] == 0.0  # Same point
        assert matrix[0][1] > 0  # Different points
        assert matrix[1][0] > 0

    def test_nearest_neighbor(self):
        # Simple 3-point case
        matrix = [
            [0, 10, 100],
            [10, 0, 5],
            [100, 5, 0],
        ]
        order = _nearest_neighbor([0, 1, 2], matrix)
        # Starting from 0, nearest is 1, then 2
        assert order == [0, 1, 2]

    def test_fallback_schedule(self):
        now = datetime.now(tz=timezone.utc)
        listings = [
            _make_listing(address="B", open_house_start=now + timedelta(hours=2)),
            _make_listing(address="A", open_house_start=now + timedelta(hours=1)),
            _make_listing(address="C"),
        ]
        schedule = _fallback_schedule(listings)
        assert len(schedule) == 3
        # Timed should be sorted first
        assert schedule[0]["listing"].address == "A"
        assert schedule[1]["listing"].address == "B"
        assert schedule[2]["listing"].address == "C"


class TestDedup:
    def test_dedup(self):
        from open_house_finder import deduplicate

        listings = [
            _make_listing(address="123 Main St", source="Redfin"),
            _make_listing(address="123 Main St", source="Zillow"),
            _make_listing(address="456 Oak Ave", source="Redfin"),
        ]
        result = deduplicate(listings)
        assert len(result) == 2

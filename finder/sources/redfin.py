"""Redfin open house data source."""

import json
import logging
from datetime import datetime, timezone

from ..models import OpenHouse
from .base import BaseSource

logger = logging.getLogger(__name__)

AUTOCOMPLETE_URL = "https://www.redfin.com/stingray/do/location-autocomplete"
SEARCH_URL = "https://www.redfin.com/stingray/api/gis"

PROPERTY_TYPE_MAP = {
    "house": 1,
    "condo": 2,
    "townhouse": 3,
    "multi_family": 4,
}


class RedfinSource(BaseSource):
    """Fetches open house listings from Redfin."""

    name = "Redfin"

    def __init__(self):
        super().__init__()
        self.session.headers.update(
            {
                "Referer": "https://www.redfin.com/",
                "Accept": "*/*",
            }
        )

    def _resolve_location(self, location: str) -> dict | None:
        """Resolve a location string to a Redfin region."""
        try:
            resp = self._get(AUTOCOMPLETE_URL, params={"location": location, "v": "2"})
            # Redfin prefixes responses with {}&&
            text = resp.text
            if text.startswith("{}&&"):
                text = text[4:]
            data = json.loads(text)

            sections = data.get("payload", {}).get("sections", [])
            for section in sections:
                for item in section.get("rows", []):
                    if item.get("type") in ("1", "2", "4", "6"):  # city, zip, neighborhood, county
                        return {
                            "region_id": item.get("id", "").replace("_", ""),
                            "region_type": item.get("type"),
                            "name": item.get("name"),
                        }
        except Exception as e:
            logger.warning(f"[Redfin] Location resolve failed: {e}")
        return None

    def search_open_houses(self, config: dict) -> list[OpenHouse]:
        """Search Redfin for open houses."""
        search = config.get("search", {})
        location = search.get("location", "")
        logger.info(f"[Redfin] Searching open houses near {location}...")

        region = self._resolve_location(location)
        if not region:
            logger.warning("[Redfin] Could not resolve location")
            return []

        params = {
            "al": "1",
            "region_id": region["region_id"],
            "region_type": region["region_type"],
            "open_house": "true",
            "v": "8",
            "num_homes": "100",
        }

        min_price = search.get("min_price", 0)
        max_price = search.get("max_price", 0)
        min_beds = search.get("min_beds", 0)
        min_baths = search.get("min_baths", 0)
        min_sqft = search.get("min_sqft", 0)
        max_sqft = search.get("max_sqft", 0)

        if min_price:
            params["min_price"] = str(min_price)
        if max_price:
            params["max_price"] = str(max_price)
        if min_beds:
            params["num_beds"] = str(min_beds)
        if min_baths:
            params["num_baths"] = str(min_baths)
        if min_sqft:
            params["min_sqft"] = str(min_sqft)
        if max_sqft:
            params["max_sqft"] = str(max_sqft)

        prop_types = search.get("property_types", [])
        if prop_types:
            type_ids = [str(PROPERTY_TYPE_MAP[t]) for t in prop_types if t in PROPERTY_TYPE_MAP]
            if type_ids:
                params["uipt"] = ",".join(type_ids)

        try:
            resp = self._get(SEARCH_URL, params=params)
            text = resp.text
            if text.startswith("{}&&"):
                text = text[4:]
            data = json.loads(text)
        except Exception as e:
            logger.warning(f"[Redfin] Search request failed: {e}")
            return []

        return self._parse_results(data)

    def _parse_results(self, data: dict) -> list[OpenHouse]:
        """Parse Redfin search response into OpenHouse objects."""
        results = []
        homes = data.get("payload", {}).get("homes", [])

        for home in homes:
            try:
                price_info = home.get("price", {})
                price = price_info.get("value", 0) if isinstance(price_info, dict) else int(price_info or 0)

                # Parse open house times
                oh_start = None
                oh_end = None
                open_houses = home.get("openHouses", [])
                if open_houses:
                    oh = open_houses[0]
                    start_ts = oh.get("startDate")
                    end_ts = oh.get("endDate")
                    if start_ts:
                        oh_start = datetime.fromtimestamp(start_ts / 1000, tz=timezone.utc)
                    if end_ts:
                        oh_end = datetime.fromtimestamp(end_ts / 1000, tz=timezone.utc)

                # Determine property type
                prop_type_id = home.get("propertyType", 0)
                prop_type_names = {1: "House", 2: "Condo", 3: "Townhouse", 4: "Multi-Family"}
                prop_type = prop_type_names.get(prop_type_id, "Other")

                url = home.get("url", "")
                if url and not url.startswith("http"):
                    url = f"https://www.redfin.com{url}"

                listing = OpenHouse(
                    address=home.get("streetAddress", {}).get("assembledAddress", "Unknown"),
                    city=home.get("city", ""),
                    state=home.get("state", ""),
                    zip_code=home.get("zip", ""),
                    price=int(price),
                    beds=int(home.get("beds", 0)),
                    baths=float(home.get("baths", 0)),
                    sqft=int(home.get("sqFt", 0) or 0),
                    property_type=prop_type,
                    open_house_start=oh_start,
                    open_house_end=oh_end,
                    listing_url=url,
                    source="Redfin",
                    mls_id=str(home.get("mlsId", {}).get("value", "")),
                    year_built=int(home.get("yearBuilt", 0) or 0),
                )
                results.append(listing)
            except Exception as e:
                logger.debug(f"[Redfin] Error parsing home: {e}")
                continue

        logger.info(f"[Redfin] Found {len(results)} open houses")
        return results

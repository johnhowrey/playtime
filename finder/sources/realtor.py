"""Realtor.com open house data source."""

import json
import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup

from ..models import OpenHouse
from .base import BaseSource

logger = logging.getLogger(__name__)

SEARCH_BASE = "https://www.realtor.com/realestateandhomes-search"

PROPERTY_TYPE_SLUGS = {
    "house": "type-single-family-home",
    "condo": "type-condo",
    "townhouse": "type-townhouse",
    "multi_family": "type-multi-family-home",
}


class RealtorSource(BaseSource):
    """Fetches open house listings from Realtor.com."""

    name = "Realtor.com"

    def __init__(self):
        super().__init__()
        self.session.headers.update(
            {
                "Referer": "https://www.realtor.com/",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }
        )

    def _build_url(self, config: dict) -> str:
        """Build a Realtor.com search URL from config."""
        search = config.get("search", {})
        location = search.get("location", "")

        # Convert "Austin, TX" to "Austin_TX"
        location_slug = location.replace(", ", "_").replace(" ", "-")

        # Build filter segments
        filters = ["open-houses"]

        min_beds = search.get("min_beds", 0)
        if min_beds:
            filters.append(f"beds-{min_beds}")

        min_baths = search.get("min_baths", 0)
        if min_baths:
            filters.append(f"baths-{min_baths}")

        min_price = search.get("min_price", 0)
        max_price = search.get("max_price", 0)
        if min_price and max_price:
            filters.append(f"price-{min_price}-{max_price}")
        elif min_price:
            filters.append(f"price-{min_price}-na")
        elif max_price:
            filters.append(f"price-na-{max_price}")

        min_sqft = search.get("min_sqft", 0)
        max_sqft = search.get("max_sqft", 0)
        if min_sqft and max_sqft:
            filters.append(f"sqft-{min_sqft}-{max_sqft}")
        elif min_sqft:
            filters.append(f"sqft-{min_sqft}-na")

        prop_types = search.get("property_types", [])
        for pt in prop_types:
            if pt in PROPERTY_TYPE_SLUGS:
                filters.append(PROPERTY_TYPE_SLUGS[pt])

        filter_path = "/".join(filters)
        return f"{SEARCH_BASE}/{location_slug}/{filter_path}"

    def search_open_houses(self, config: dict) -> list[OpenHouse]:
        """Search Realtor.com for open houses."""
        search = config.get("search", {})
        location = search.get("location", "")
        logger.info(f"[Realtor.com] Searching open houses near {location}...")

        url = self._build_url(config)
        logger.debug(f"[Realtor.com] URL: {url}")

        try:
            resp = self._get(url)
            return self._parse_html(resp.text)
        except Exception as e:
            logger.warning(f"[Realtor.com] Search failed: {e}")
            return []

    def _parse_html(self, html: str) -> list[OpenHouse]:
        """Parse Realtor.com search results page."""
        results = []
        soup = BeautifulSoup(html, "html.parser")

        # Realtor.com embeds search data in a <script> tag with __NEXT_DATA__ or
        # a script with id="__NEXT_DATA__"
        script_tag = soup.find("script", {"id": "__NEXT_DATA__"})
        if script_tag and script_tag.string:
            try:
                data = json.loads(script_tag.string)
                return self._parse_next_data(data)
            except (json.JSONDecodeError, KeyError) as e:
                logger.debug(f"[Realtor.com] __NEXT_DATA__ parse failed: {e}")

        # Fallback: look for JSON-LD structured data
        for script in soup.find_all("script", {"type": "application/ld+json"}):
            try:
                ld_data = json.loads(script.string)
                if isinstance(ld_data, list):
                    for item in ld_data:
                        listing = self._parse_jsonld_item(item)
                        if listing:
                            results.append(listing)
                elif isinstance(ld_data, dict):
                    listing = self._parse_jsonld_item(ld_data)
                    if listing:
                        results.append(listing)
            except (json.JSONDecodeError, Exception):
                continue

        # Fallback: parse card elements directly
        if not results:
            results = self._parse_cards(soup)

        logger.info(f"[Realtor.com] Found {len(results)} open houses")
        return results

    def _parse_next_data(self, data: dict) -> list[OpenHouse]:
        """Parse __NEXT_DATA__ JSON structure."""
        results = []
        try:
            props = data.get("props", {}).get("pageProps", {})

            # Try different data paths
            search_results = (
                props.get("properties", [])
                or props.get("listings", [])
                or props.get("searchResults", {}).get("home_search", {}).get("results", [])
                or props.get("searchResults", {}).get("results", [])
            )

            for item in search_results:
                try:
                    listing = self._parse_property(item)
                    if listing:
                        results.append(listing)
                except Exception as e:
                    logger.debug(f"[Realtor.com] Error parsing property: {e}")
                    continue
        except Exception as e:
            logger.debug(f"[Realtor.com] Error in _parse_next_data: {e}")

        return results

    def _parse_property(self, item: dict) -> OpenHouse | None:
        """Parse a single property from Realtor.com data."""
        location = item.get("location", {})
        address_data = location.get("address", {})
        description = item.get("description", {})

        address = address_data.get("line", "") or item.get("address", "")
        city = address_data.get("city", "") or item.get("city", "")
        state = address_data.get("state_code", "") or item.get("state", "")
        zip_code = address_data.get("postal_code", "") or item.get("zip", "")

        price = item.get("list_price", 0) or item.get("price", 0) or description.get("list_price", 0)
        beds = description.get("beds", 0) or item.get("beds", 0)
        baths = description.get("baths", 0) or item.get("baths", 0)
        sqft = description.get("sqft", 0) or item.get("sqft", 0)
        prop_type = description.get("type", "") or item.get("prop_type", "")

        # Parse open house times
        oh_start = None
        oh_end = None
        open_houses = item.get("open_houses", [])
        if open_houses:
            oh = open_houses[0]
            start_str = oh.get("start_date")
            end_str = oh.get("end_date")
            if start_str:
                try:
                    oh_start = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                except ValueError:
                    pass
            if end_str:
                try:
                    oh_end = datetime.fromisoformat(end_str.replace("Z", "+00:00"))
                except ValueError:
                    pass

        href = item.get("href", "") or item.get("permalink", "")
        if href and not href.startswith("http"):
            href = f"https://www.realtor.com{href}"

        if not address:
            return None

        return OpenHouse(
            address=address,
            city=city,
            state=state,
            zip_code=str(zip_code),
            price=int(price or 0),
            beds=int(beds or 0),
            baths=float(baths or 0),
            sqft=int(sqft or 0),
            property_type=prop_type.replace("_", " ").title() if prop_type else "Unknown",
            open_house_start=oh_start,
            open_house_end=oh_end,
            listing_url=href,
            source="Realtor.com",
        )

    def _parse_jsonld_item(self, item: dict) -> OpenHouse | None:
        """Parse a JSON-LD item into an OpenHouse."""
        if item.get("@type") not in ("SingleFamilyResidence", "House", "Apartment", "Residence"):
            return None

        address = item.get("address", {})
        return OpenHouse(
            address=address.get("streetAddress", ""),
            city=address.get("addressLocality", ""),
            state=address.get("addressRegion", ""),
            zip_code=address.get("postalCode", ""),
            price=int(item.get("price", 0) or 0),
            beds=int(item.get("numberOfRooms", 0) or 0),
            baths=0.0,
            sqft=0,
            property_type=item.get("@type", "Unknown"),
            open_house_start=None,
            open_house_end=None,
            listing_url=item.get("url", ""),
            source="Realtor.com",
        )

    def _parse_cards(self, soup: BeautifulSoup) -> list[OpenHouse]:
        """Fallback: parse listing cards from HTML."""
        results = []
        cards = soup.select("[data-testid='property-card'], .property-card, .srp-item")

        for card in cards:
            try:
                # Extract address
                addr_el = card.select_one(
                    "[data-testid='card-address'], .card-address, .listing-street-address"
                )
                address = addr_el.get_text(strip=True) if addr_el else ""

                # Extract price
                price_el = card.select_one(
                    "[data-testid='card-price'], .card-price, .listing-price"
                )
                price_text = price_el.get_text(strip=True) if price_el else "0"
                price = int(re.sub(r"[^\d]", "", price_text) or 0)

                # Extract beds/baths
                meta_el = card.select_one(".property-meta, .card-meta")
                beds, baths, sqft = 0, 0.0, 0
                if meta_el:
                    meta_text = meta_el.get_text()
                    bed_match = re.search(r"(\d+)\s*bed", meta_text, re.I)
                    bath_match = re.search(r"([\d.]+)\s*bath", meta_text, re.I)
                    sqft_match = re.search(r"([\d,]+)\s*sqft", meta_text, re.I)
                    if bed_match:
                        beds = int(bed_match.group(1))
                    if bath_match:
                        baths = float(bath_match.group(1))
                    if sqft_match:
                        sqft = int(sqft_match.group(1).replace(",", ""))

                # Extract link
                link_el = card.select_one("a[href*='/realestate']")
                href = link_el["href"] if link_el else ""
                if href and not href.startswith("http"):
                    href = f"https://www.realtor.com{href}"

                if address:
                    results.append(
                        OpenHouse(
                            address=address,
                            city="",
                            state="",
                            zip_code="",
                            price=price,
                            beds=beds,
                            baths=baths,
                            sqft=sqft,
                            property_type="Unknown",
                            open_house_start=None,
                            open_house_end=None,
                            listing_url=href,
                            source="Realtor.com",
                        )
                    )
            except Exception:
                continue

        return results

"""Zillow open house data source."""

import json
import logging
import re
from datetime import datetime
from urllib.parse import quote

from bs4 import BeautifulSoup

from ..models import OpenHouse
from .base import BaseSource

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.zillow.com/homes/for_sale"

PROPERTY_TYPE_MAP = {
    "house": "Houses",
    "condo": "Condos",
    "townhouse": "Townhomes",
    "multi_family": "Multi-family",
}


class ZillowSource(BaseSource):
    """Fetches open house listings from Zillow."""

    name = "Zillow"

    def __init__(self):
        super().__init__()
        self.session.headers.update(
            {
                "Referer": "https://www.zillow.com/",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "sec-ch-ua": '"Chromium";v="120", "Google Chrome";v="120"',
                "sec-ch-ua-mobile": "?0",
                "sec-ch-ua-platform": '"macOS"',
                "sec-fetch-dest": "document",
                "sec-fetch-mode": "navigate",
            }
        )

    def _build_search_url(self, config: dict) -> str:
        """Build Zillow search URL with filters."""
        search = config.get("search", {})
        location = search.get("location", "")
        location_slug = location.replace(", ", "-").replace(" ", "-").replace(",", "-")

        return f"https://www.zillow.com/{quote(location_slug)}/open-houses/"

    def search_open_houses(self, config: dict) -> list[OpenHouse]:
        """Search Zillow for open houses."""
        search = config.get("search", {})
        location = search.get("location", "")
        logger.info(f"[Zillow] Searching open houses near {location}...")

        url = self._build_search_url(config)
        logger.debug(f"[Zillow] URL: {url}")

        try:
            resp = self._get(url)
            return self._parse_results(resp.text, config)
        except Exception as e:
            logger.warning(f"[Zillow] Search failed: {e}")
            return []

    def _parse_results(self, html: str, config: dict) -> list[OpenHouse]:
        """Parse Zillow search results page."""
        results = []
        soup = BeautifulSoup(html, "html.parser")

        # Zillow embeds data in a <script> tag with __NEXT_DATA__ or
        # in a script with preloaded state
        script_tag = soup.find("script", {"id": "__NEXT_DATA__"})
        if script_tag and script_tag.string:
            try:
                data = json.loads(script_tag.string)
                results = self._parse_next_data(data, config)
                if results:
                    return results
            except (json.JSONDecodeError, Exception) as e:
                logger.debug(f"[Zillow] __NEXT_DATA__ parse failed: {e}")

        # Try to find preloaded search results in inline scripts
        for script in soup.find_all("script"):
            if not script.string:
                continue
            text = script.string

            # Look for search results data
            if "searchResults" in text or "listResults" in text:
                try:
                    # Try to extract JSON object
                    match = re.search(
                        r'"listResults"\s*:\s*(\[.*?\])\s*[,}]',
                        text,
                        re.DOTALL,
                    )
                    if match:
                        list_data = json.loads(match.group(1))
                        for item in list_data:
                            listing = self._parse_list_item(item, config)
                            if listing:
                                results.append(listing)
                        if results:
                            break
                except (json.JSONDecodeError, Exception) as e:
                    logger.debug(f"[Zillow] Inline script parse failed: {e}")

        # Fallback: parse HTML cards
        if not results:
            results = self._parse_cards(soup, config)

        # Apply config filters (since Zillow URL filtering is limited)
        results = self._apply_filters(results, config)

        logger.info(f"[Zillow] Found {len(results)} open houses")
        return results

    def _parse_next_data(self, data: dict, config: dict) -> list[OpenHouse]:
        """Parse __NEXT_DATA__ JSON."""
        results = []
        try:
            # Navigate Zillow's nested data structure
            cat1 = (
                data.get("props", {})
                .get("pageProps", {})
                .get("searchPageState", {})
                .get("cat1", {})
            )
            search_results = cat1.get("searchResults", {}).get("listResults", [])

            for item in search_results:
                listing = self._parse_list_item(item, config)
                if listing:
                    results.append(listing)
        except Exception as e:
            logger.debug(f"[Zillow] _parse_next_data error: {e}")

        return results

    def _parse_list_item(self, item: dict, config: dict) -> OpenHouse | None:
        """Parse a single Zillow list result."""
        try:
            address = item.get("address", "") or item.get("streetAddress", "")
            if not address:
                addr_info = item.get("addressInfo", {})
                address = addr_info.get("street", "")

            # Parse city/state/zip from address or separate fields
            city = item.get("addressCity", "") or item.get("city", "")
            state = item.get("addressState", "") or item.get("state", "")
            zip_code = item.get("addressZipcode", "") or item.get("zipcode", "")

            price_raw = item.get("price", "") or item.get("unformattedPrice", 0)
            if isinstance(price_raw, str):
                price = int(re.sub(r"[^\d]", "", price_raw) or 0)
            else:
                price = int(price_raw)

            beds = int(item.get("beds", 0) or 0)
            baths = float(item.get("baths", 0) or 0)
            sqft_raw = item.get("area", 0) or item.get("sqft", 0)
            if isinstance(sqft_raw, str):
                sqft = int(re.sub(r"[^\d]", "", sqft_raw) or 0)
            else:
                sqft = int(sqft_raw or 0)

            # Open house info
            oh_start = None
            oh_end = None
            open_houses = item.get("openHouse", []) or item.get("open_houses", [])
            if open_houses:
                oh = open_houses[0] if isinstance(open_houses, list) else open_houses
                start_str = oh.get("startDate") or oh.get("start")
                end_str = oh.get("endDate") or oh.get("end")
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

            url = item.get("detailUrl", "") or item.get("url", "")
            if url and not url.startswith("http"):
                url = f"https://www.zillow.com{url}"

            prop_type = item.get("homeType", "") or item.get("propertyType", "")

            if not address:
                return None

            return OpenHouse(
                address=address,
                city=city,
                state=state,
                zip_code=str(zip_code),
                price=price,
                beds=beds,
                baths=baths,
                sqft=sqft,
                property_type=prop_type or "Unknown",
                open_house_start=oh_start,
                open_house_end=oh_end,
                listing_url=url,
                source="Zillow",
            )
        except Exception as e:
            logger.debug(f"[Zillow] Error parsing item: {e}")
            return None

    def _parse_cards(self, soup: BeautifulSoup, config: dict) -> list[OpenHouse]:
        """Fallback: parse listing cards from HTML."""
        results = []
        cards = soup.select(
            "article[data-test='property-card'], "
            "[class*='property-card'], "
            "[class*='ListItem'], "
            ".list-card"
        )

        for card in cards:
            try:
                addr_el = card.select_one("address, [data-test='property-card-addr']")
                address = addr_el.get_text(strip=True) if addr_el else ""

                price_el = card.select_one("[data-test='property-card-price'], .list-card-price")
                price_text = price_el.get_text(strip=True) if price_el else "0"
                price = int(re.sub(r"[^\d]", "", price_text) or 0)

                beds, baths, sqft = 0, 0.0, 0
                details_el = card.select_one("[class*='StyledPropertyCardHomeDetail']")
                if details_el:
                    text = details_el.get_text()
                    bed_match = re.search(r"(\d+)\s*bd", text, re.I)
                    bath_match = re.search(r"([\d.]+)\s*ba", text, re.I)
                    sqft_match = re.search(r"([\d,]+)\s*sqft", text, re.I)
                    if bed_match:
                        beds = int(bed_match.group(1))
                    if bath_match:
                        baths = float(bath_match.group(1))
                    if sqft_match:
                        sqft = int(sqft_match.group(1).replace(",", ""))

                link = card.select_one("a[href*='/homedetails/']")
                href = link["href"] if link else ""
                if href and not href.startswith("http"):
                    href = f"https://www.zillow.com{href}"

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
                            source="Zillow",
                        )
                    )
            except Exception:
                continue

        return results

    def _apply_filters(self, results: list[OpenHouse], config: dict) -> list[OpenHouse]:
        """Apply user's search criteria as post-filters."""
        search = config.get("search", {})
        filtered = []

        min_price = search.get("min_price", 0)
        max_price = search.get("max_price", 0)
        min_beds = search.get("min_beds", 0)
        min_baths = search.get("min_baths", 0)
        min_sqft = search.get("min_sqft", 0)
        max_sqft = search.get("max_sqft", 0)

        for r in results:
            if min_price and r.price and r.price < min_price:
                continue
            if max_price and r.price and r.price > max_price:
                continue
            if min_beds and r.beds and r.beds < min_beds:
                continue
            if min_baths and r.baths and r.baths < min_baths:
                continue
            if min_sqft and r.sqft and r.sqft < min_sqft:
                continue
            if max_sqft and r.sqft and r.sqft > max_sqft:
                continue
            filtered.append(r)

        return filtered
